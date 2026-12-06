"""Automod : supprime les infractions évidentes, journalise, prévient le membre.

Au seuil de strikes, ``_escalate`` met le membre en retrait et ouvre un ticket (voir
``utils/moderation/automod_actions.py``). Le rôle de mute peut être contourné par l'autorisation d'un autre
rôle ; ``on_message`` supprime donc aussi les messages d'un membre muté hors de son ticket.
"""
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import discord
from discord.ext import commands, tasks

from utils.moderation import automod_actions, automod_store
from utils.core import settings
from utils.moderation.automod_rules import (
    AutomodConfig, RaidTracker, SpamTracker, Violation, check_message,
)
from utils.core.embed_style import Colors, hermes_embed
from utils.core.health_alerts import send_alert

logger = logging.getLogger(__name__)

_RULE_LABELS = {
    "mot": "mot interdit",
    "mentions": "trop de mentions",
    "invitation": "invitation vers un autre serveur",
    "spam": "messages envoyés en rafale",
}


class AutomodCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._configs: dict[int, AutomodConfig] = {}
        self._spam = SpamTracker()
        self._raid = RaidTracker()
        self._last_dm: dict[int, float] = {}

    async def cog_load(self):
        self.bot.add_view(automod_actions.CaseView(self.bot))
        self._reload_all.start()
        self._remind_cases.start()

    async def cog_unload(self):
        self._reload_all.cancel()
        self._remind_cases.cancel()

    # ── Config ────────────────────────────────────────────────────────────────

    async def get_config(self, guild_id: int) -> AutomodConfig:
        cfg = self._configs.get(guild_id)
        if cfg is None:
            cfg = await self.reload_config(guild_id)
        return cfg

    async def reload_config(self, guild_id: int) -> AutomodConfig:
        cfg = await automod_store.load_config(guild_id)
        self._configs[guild_id] = cfg
        return cfg

    @tasks.loop(minutes=5)
    async def _reload_all(self):
        for guild in self.bot.guilds:
            try:
                await self.reload_config(guild.id)
            except Exception:
                logger.exception("Rechargement de la config automod impossible (guild %s)", guild.id)

    @_reload_all.before_loop
    async def _before_reload(self):
        await self.bot.wait_until_ready()

    # ── Rappels et anti-raid ──────────────────────────────────────────────────

    @tasks.loop(minutes=10)
    async def _remind_cases(self):
        for guild in self.bot.guilds:
            try:
                cfg = await self.get_config(guild.id)
                if cfg.enabled:
                    await self._process_reminders(guild, cfg)
            except Exception:
                logger.exception("Rappels automod impossibles (guild %s)", guild.id)

    @_remind_cases.before_loop
    async def _before_remind(self):
        await self.bot.wait_until_ready()

    async def _process_reminders(self, guild: discord.Guild, cfg: AutomodConfig) -> None:
        """Un rappel par cas sans décision ; ticket supprimé ou membre parti : le cas se ferme."""
        for case in await automod_store.cases_due_reminder(cfg.reminder_hours):
            if case["guild_id"] != guild.id:
                continue
            channel = guild.get_channel(case["ticket_channel_id"]) if case["ticket_channel_id"] else None
            member = await automod_actions.find_member(guild, case["user_id"])
            if channel is None:
                # Ticket fermé sans décision : le mute ne doit pas rester sans cas ni voie de sortie.
                if member is not None:
                    await automod_actions.release_mute(guild, member, cfg,
                                                       case["locked_channel_ids"] or ())
                await automod_store.close_case(case["id"], "automod", "closed")
                continue
            if member is None:
                await automod_store.close_case(case["id"], "automod", "closed")
                await send_alert(guild, f"Cas automod fermé : le membre est parti du serveur ({channel.mention}).")
                continue
            await send_alert(
                guild,
                f"⏰ Cas automod sans décision depuis plus de {cfg.reminder_hours} h : "
                f"{member.mention} — {channel.mention}",
            )
            await automod_store.touch_reminder(case["id"])

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        cfg = await self.get_config(member.guild.id)
        age_days = (datetime.now(timezone.utc) - member.created_at).total_seconds() / 86400
        if self._raid.record(age_days, cfg):
            await send_alert(
                member.guild,
                f"🚨 Afflux de comptes neufs : {cfg.raid_threshold} comptes de moins de "
                f"{cfg.raid_account_age_days} jours en {cfg.raid_window_seconds} s.",
            )

    # ── Détection ─────────────────────────────────────────────────────────────

    def _is_exempt(self, member: discord.Member, channel, cfg: AutomodConfig) -> bool:
        if member.guild_permissions.administrator:
            return True
        if getattr(channel, "id", None) in cfg.exempt_channel_ids:
            return True
        exempt_roles = set(cfg.exempt_role_ids)
        exempt_roles.update(r.id for r in settings.get_roles(member.guild, "staff_roles"))
        return any(r.id in exempt_roles for r in member.roles)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None or message.author.bot:
            return
        cfg = await self.get_config(message.guild.id)
        if not cfg.enabled:
            return
        member = message.author

        # Filet de sécurité : un membre muté ne parle que dans son ticket (jamais un admin ni le staff).
        if (cfg.mute_role_id and any(r.id == cfg.mute_role_id for r in member.roles)
                and not self._is_exempt(member, None, cfg)):
            case = await automod_store.get_open_case(message.guild.id, member.id)
            if case is None or case["ticket_channel_id"] != message.channel.id:
                await self._delete(message)
                return

        if self._is_exempt(member, message.channel, cfg):
            return

        mentions = len(message.mentions) + len(message.role_mentions)
        violation = check_message(cfg, message.content or "", mentions)
        spam = self._spam.hit(member.id, cfg)
        if violation is None and spam:
            violation = Violation("spam", f"{cfg.spam_threshold} messages en {cfg.spam_window_seconds} s")
        if violation is not None:
            await self._handle_violation(message, cfg, violation)

    @staticmethod
    async def _delete(message: discord.Message) -> None:
        try:
            await message.delete()
        except discord.NotFound:
            pass  # déjà supprimé
        except (discord.Forbidden, discord.HTTPException) as exc:
            # Sans ce journal, un bot privé de « Gérer les messages » laisse passer les infractions en silence.
            logger.warning("Automod : suppression impossible dans le salon %s (%s)",
                           getattr(message.channel, "id", "?"), exc)

    async def _handle_violation(self, message: discord.Message, cfg: AutomodConfig,
                                violation: Violation) -> None:
        guild, member = message.guild, message.author
        await self._delete(message)
        await automod_store.log_infraction(
            guild.id, member.id, violation.rule, violation.detail, message.channel.id,
        )
        strikes = await automod_store.count_strikes(guild.id, member.id, cfg.strike_window_days)

        label = _RULE_LABELS.get(violation.rule, violation.rule)
        if self._dm_due(member.id):
            try:
                await member.send(embed=hermes_embed(
                    title="Message supprimé",
                    description=(f"Ton message a été supprimé : {label}.\n"
                                 f"**Infraction {strikes}/{cfg.strike_threshold}** sur {cfg.strike_window_days} jours."),
                    color=Colors.ORANGE,
                ))
            except (discord.Forbidden, discord.HTTPException):
                pass  # DM fermés : la suppression et l'escalade se font quand même

        await self._log(guild, cfg, member, violation, strikes)
        if strikes >= cfg.strike_threshold:
            await self._escalate(member, cfg)

    def _dm_due(self, user_id: int) -> bool:
        """Un seul DM par membre toutes les 30 s : une rafale ne le noie pas sous les messages."""
        now = time.monotonic()
        if now - self._last_dm.get(user_id, -1e9) < 30:
            return False
        self._last_dm[user_id] = now
        return True

    async def _log(self, guild, cfg: AutomodConfig, member, violation: Violation, strikes: int) -> None:
        channel = guild.get_channel(cfg.log_channel_id) if cfg.log_channel_id else None
        if channel is None:
            return
        try:
            await channel.send(embed=hermes_embed(
                title="Automod",
                description=(f"{member.mention} — {_RULE_LABELS.get(violation.rule, violation.rule)}\n"
                             f"{violation.detail}\nInfraction {strikes}/{cfg.strike_threshold}"),
                color=Colors.ORANGE,
            ))
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Journal automod : envoi impossible dans %s", cfg.log_channel_id)

    async def _escalate(self, member: discord.Member, cfg: AutomodConfig) -> None:
        """Seuil de strikes atteint : mute + ticket de dossier (un seul cas à la fois)."""
        await automod_actions.open_case_for_member(self.bot, member.guild, member, cfg)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
        """Un membre muté qui rejoint un vocal voit son micro coupé côté serveur."""
        if after.channel is None or before.channel is not None:
            return
        cfg = await self.get_config(member.guild.id)
        if cfg.mute_role_id and any(r.id == cfg.mute_role_id for r in member.roles):
            try:
                await member.edit(mute=True)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                logger.warning("Micro serveur impossible pour %s", member.id)


async def setup(bot):
    await bot.add_cog(AutomodCog(bot))
