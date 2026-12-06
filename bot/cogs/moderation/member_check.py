"""Vérification des nouveaux : signale les comptes suspects au staff, qui approuve ou exclut."""
import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands

from utils.moderation import automod_actions, automod_store
from utils.moderation import member_check_rules as rules
from utils.moderation import member_check_store as store
from utils.moderation.member_check_actions import decide_check
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

NO_PING = discord.AllowedMentions.none()


class CheckView(discord.ui.View):
    """Boutons du message d'alerte (persistants), réservés au staff."""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def _guard(self, interaction: discord.Interaction):
        if not automod_actions.is_staff(interaction.user):
            await interaction.response.send_message("Réservé au staff.", ephemeral=True)
            return None
        row = await store.get_by_message(interaction.message.id)
        if row is None or row["status"] != "pending":
            await interaction.response.send_message("Ce compte est déjà traité.", ephemeral=True)
            return None
        return row

    @discord.ui.button(label="Approuver", style=discord.ButtonStyle.success, custom_id="check:approve")
    async def btn_approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, kick=False)

    @discord.ui.button(label="Exclure", style=discord.ButtonStyle.danger, custom_id="check:kick")
    async def btn_kick(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, kick=True)

    async def _decide(self, interaction: discord.Interaction, *, kick: bool):
        row = await self._guard(interaction)
        if row is None:
            return
        outcome = await decide_check(interaction.guild, row, kick=kick, by=interaction.user.display_name)
        text = {"approved": "Compte approuvé.", "kicked": "Membre exclu.",
                "left": "Le membre est déjà parti.", "failed": "Exclusion impossible.",
                "already": "Déjà tranché."}[outcome]
        await interaction.response.send_message(text, ephemeral=outcome in ("left", "failed", "already"))


class MemberCheckCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(CheckView(self.bot))

    def _channel(self, guild, cfg):
        return guild.get_channel(cfg.log_channel_id) if cfg.log_channel_id else None

    async def assess_member(self, member: discord.Member, now: datetime) -> None:
        cfg = await automod_store.load_config(member.guild.id)
        if not cfg.enabled:
            return
        reasons = rules.assess(member.created_at, now, default_avatar=member.avatar is None,
                               is_bot=member.bot, max_age_days=cfg.raid_account_age_days)
        if not reasons or await store.was_approved(member.guild.id, member.id):
            return
        channel = self._channel(member.guild, cfg)
        if channel is None:
            logger.warning("Vérification des nouveaux : aucun salon de journal automod réglé")
            return
        embed = hermes_embed(
            title="Compte à vérifier",
            description=f"{member.mention} ({member.display_name}) vient d'arriver.\n"
                        + "\n".join(f"• {r}" for r in reasons),
            color=Colors.ORANGE,
            thumbnail_url=member.display_avatar.url,
        )
        message = await channel.send(embed=embed, view=CheckView(self.bot), allowed_mentions=NO_PING)
        await store.create_check(member.guild.id, member.id, reasons, message.id)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        try:
            await self.assess_member(member, datetime.now(timezone.utc))
        except Exception:
            logger.exception("Vérification des nouveaux impossible pour %s", member.id)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if member.bot:
            return
        try:
            await store.mark_left(member.guild.id, member.id)
        except Exception:
            logger.exception("Départ non enregistré pour %s", member.id)


async def setup(bot):
    await bot.add_cog(MemberCheckCog(bot))
