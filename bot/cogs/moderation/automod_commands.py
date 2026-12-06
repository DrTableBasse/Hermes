"""Commandes /automod : mêmes réglages que la page d'administration du site."""
import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.moderation import automod_actions, automod_audit, automod_store
from utils.access.command_manager import command_enabled
from utils.core.decorators import administration_only
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

DETECTIONS = {
    "mot": "words_enabled",
    "spam": "spam_enabled",
    "mentions": "mentions_enabled",
    "invitations": "invites_enabled",
    "raid": "raid_enabled",
}
# champ -> (colonne, minimum, maximum)
_BOUNDS = {
    "strikes": ("strike_threshold", 1, 50),
    "window_days": ("strike_window_days", 1, 90),
    "spam_messages": ("spam_threshold", 2, 50),
    "spam_seconds": ("spam_window_seconds", 1, 30),
    "mentions": ("max_mentions", 1, 50),
}
_MAX_WORDS = 200
_MAX_GAPS_SHOWN = 20


class ConfirmFixView(discord.ui.View):
    def __init__(self, guild: discord.Guild, role: discord.Role, gaps, author_id: int,
                 excluded_category_ids=()):
        super().__init__(timeout=60)
        self.guild, self.role, self.gaps, self.author_id = guild, role, gaps, author_id
        self.excluded = excluded_category_ids

    @discord.ui.button(label="Corriger les salons", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("Réservé à l'auteur de la commande.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        fixed = await automod_audit.apply_mute_overwrites(self.guild, self.role, self.gaps)
        remaining = await automod_audit.run_audit(self.guild, self.role.id, self.excluded)
        self.stop()
        await interaction.followup.send(
            f"{len(fixed)} salon(s) corrigé(s). Restant à signaler : {len(remaining)}.", ephemeral=True,
        )


class AutomodCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ── Logique (testable sans interaction) ───────────────────────────────────

    async def _save(self, guild_id: int, **fields) -> None:
        await automod_store.save_config(guild_id, **fields)
        cog = self.bot.get_cog("AutomodCog")
        if cog is not None:
            await cog.reload_config(guild_id)

    async def apply_detection(self, guild_id: int, name: str, enabled: bool) -> None:
        if name not in DETECTIONS:
            raise ValueError(f"Détection inconnue : {name}")
        await self._save(guild_id, **{DETECTIONS[name]: enabled})

    async def _reload(self, guild_id: int) -> None:
        cog = self.bot.get_cog("AutomodCog")
        if cog is not None:
            await cog.reload_config(guild_id)

    async def apply_word(self, guild_id: int, word: str, *, add: bool) -> bool:
        cfg = await automod_store.load_config(guild_id)
        word = word.strip()
        known = next((w for w in cfg.blocked_words if w.casefold() == word.casefold()), None)
        if add:
            if known is not None or not word:
                return False
            if len(cfg.blocked_words) >= _MAX_WORDS:
                raise ValueError(f"Maximum {_MAX_WORDS} mots bloqués.")
            await automod_store.array_add(guild_id, "blocked_words", word[:64])
        else:
            if known is None:
                return False
            await automod_store.array_remove(guild_id, "blocked_words", known)
        await self._reload(guild_id)
        return True

    async def apply_exemption(self, guild_id: int, kind: str, target_id: int, *, add: bool) -> None:
        column = {"salon": "exempt_channel_ids", "role": "exempt_role_ids"}.get(kind)
        if column is None:
            raise ValueError(f"Type d'exemption inconnu : {kind}")
        op = automod_store.array_add if add else automod_store.array_remove
        await op(guild_id, column, target_id)
        await self._reload(guild_id)

    async def apply_thresholds(self, guild_id: int, **given: Optional[int]) -> dict:
        changes = {}
        for key, value in given.items():
            if value is None:
                continue
            column, low, high = _BOUNDS[key]
            if not low <= value <= high:
                raise ValueError(f"{key} doit être entre {low} et {high}.")
            changes[column] = value
        if changes:
            await self._save(guild_id, **changes)
        return changes

    # ── Commandes ─────────────────────────────────────────────────────────────

    automod = app_commands.Group(name="automod", description="Réglages de l'automod (staff)")

    @automod.command(name="statut", description="État et réglages de l'automod")
    @command_enabled()
    @administration_only()
    async def statut(self, interaction: discord.Interaction):
        cfg = await automod_store.load_config(interaction.guild.id)
        on = lambda b: "✅" if b else "❌"  # noqa: E731
        embed = hermes_embed(title="Automod", color=Colors.BLUE, description="\n".join([
            f"Global : {on(cfg.enabled)}",
            f"Mots {on(cfg.words_enabled)} · Spam {on(cfg.spam_enabled)} ({cfg.spam_threshold} msg / "
            f"{cfg.spam_window_seconds} s) · Mentions {on(cfg.mentions_enabled)} (> {cfg.max_mentions}) · "
            f"Invitations {on(cfg.invites_enabled)} · Raid {on(cfg.raid_enabled)}",
            f"Mute au {cfg.strike_threshold}ᵉ strike sur {cfg.strike_window_days} j — rôle "
            f"{f'<@&{cfg.mute_role_id}>' if cfg.mute_role_id else 'aucun'}",
            f"Mots bloqués : {len(cfg.blocked_words)} · Salons exemptés : {len(cfg.exempt_channel_ids)} · "
            f"Rôles exemptés : {len(cfg.exempt_role_ids)}",
        ]))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @automod.command(name="detection", description="Activer ou désactiver une détection")
    @app_commands.choices(nom=[app_commands.Choice(name=n, value=n) for n in DETECTIONS])
    @command_enabled()
    @administration_only()
    async def detection(self, interaction: discord.Interaction, nom: app_commands.Choice[str], actif: bool):
        await self.apply_detection(interaction.guild.id, nom.value, actif)
        await interaction.response.send_message(
            f"Détection **{nom.value}** : {'activée' if actif else 'désactivée'}.", ephemeral=True)

    @automod.command(name="seuils", description="Régler les seuils (seules les valeurs données changent)")
    @command_enabled()
    @administration_only()
    async def seuils(self, interaction: discord.Interaction, strikes: Optional[int] = None,
                     fenetre_jours: Optional[int] = None, spam_messages: Optional[int] = None,
                     spam_secondes: Optional[int] = None, mentions: Optional[int] = None):
        try:
            changes = await self.apply_thresholds(
                interaction.guild.id, strikes=strikes, window_days=fenetre_jours,
                spam_messages=spam_messages, spam_seconds=spam_secondes, mentions=mentions,
            )
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        await interaction.response.send_message(
            f"{len(changes)} réglage(s) mis à jour." if changes else "Rien à changer.", ephemeral=True)

    @automod.command(name="mot-ajouter", description="Ajouter un mot bloqué")
    @command_enabled()
    @administration_only()
    async def mot_ajouter(self, interaction: discord.Interaction, mot: str):
        try:
            done = await self.apply_word(interaction.guild.id, mot, add=True)
        except ValueError as e:
            return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
        await interaction.response.send_message("Mot ajouté." if done else "Déjà présent.", ephemeral=True)

    @automod.command(name="mot-retirer", description="Retirer un mot bloqué")
    @command_enabled()
    @administration_only()
    async def mot_retirer(self, interaction: discord.Interaction, mot: str):
        done = await self.apply_word(interaction.guild.id, mot, add=False)
        await interaction.response.send_message("Mot retiré." if done else "Mot introuvable.", ephemeral=True)

    @automod.command(name="mots", description="Lister les mots bloqués")
    @command_enabled()
    @administration_only()
    async def mots(self, interaction: discord.Interaction):
        cfg = await automod_store.load_config(interaction.guild.id)
        text = ", ".join(f"`{w}`" for w in cfg.blocked_words) or "Aucun mot bloqué."
        await interaction.response.send_message(text[:1900], ephemeral=True)

    @automod.command(name="exemption", description="Exempter (ou non) un salon ou un rôle")
    @command_enabled()
    @administration_only()
    async def exemption(self, interaction: discord.Interaction, ajouter: bool,
                        salon: Optional[discord.TextChannel] = None, role: Optional[discord.Role] = None):
        if (salon is None) == (role is None):
            return await interaction.response.send_message("Indique un salon OU un rôle.", ephemeral=True)
        kind, target = ("salon", salon) if salon is not None else ("role", role)
        await self.apply_exemption(interaction.guild.id, kind, target.id, add=ajouter)
        await interaction.response.send_message("Exemption mise à jour.", ephemeral=True)

    @automod.command(name="role-mute", description="Choisir le rôle de mute de l'automod")
    @command_enabled()
    @administration_only()
    async def role_mute(self, interaction: discord.Interaction, role: discord.Role):
        await self._save(interaction.guild.id, mute_role_id=role.id)
        await interaction.response.send_message(f"Rôle de mute : {role.mention}", ephemeral=True)

    @automod.command(name="audit", description="Vérifier (et corriger) les permissions du rôle de mute")
    @command_enabled()
    @administration_only()
    async def audit(self, interaction: discord.Interaction, corriger: bool = False):
        await interaction.response.defer(ephemeral=True)
        cfg = await automod_store.load_config(interaction.guild.id)
        role = interaction.guild.get_role(cfg.mute_role_id) if cfg.mute_role_id else None
        if role is None:
            return await interaction.followup.send("❌ Rôle de mute introuvable.", ephemeral=True)
        gaps = await automod_audit.run_audit(interaction.guild, role.id, cfg.audit_excluded_category_ids)
        lines = [f"<#{g.channel_id}> — manque : {', '.join(g.missing) or '—'}"
                 + (f" — autorisé par {len(g.overridden_by)} rôle(s)" if g.overridden_by else "")
                 for g in gaps[:_MAX_GAPS_SHOWN]]
        embed = hermes_embed(
            title=f"Audit du rôle {role.name}",
            description="\n".join(lines) or "✅ Aucun salon à signaler.",
            color=Colors.ORANGE if gaps else Colors.GREEN,
            footer_extra=f"{len(gaps)} salon(s) à signaler" if gaps else None,
        )
        view = None
        if corriger and any(g.missing for g in gaps):
            view = ConfirmFixView(interaction.guild, role, gaps, interaction.user.id, cfg.audit_excluded_category_ids)
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @automod.command(name="cas-liste", description="Cas automod ouverts")
    @command_enabled()
    @administration_only()
    async def cas_liste(self, interaction: discord.Interaction):
        cases = await automod_store.list_cases(interaction.guild.id, only_open=True)
        text = "\n".join(f"#{c['id']} — <@{c['user_id']}> — <#{c['ticket_channel_id']}>" for c in cases)
        await interaction.response.send_message(text or "Aucun cas ouvert.", ephemeral=True)

    @automod.command(name="cas-lever", description="Lever le mute d'un cas")
    @command_enabled()
    @administration_only()
    async def cas_lever(self, interaction: discord.Interaction, numero: int):
        ok = await automod_actions.lift_case(
            self.bot, interaction.guild, numero, interaction.user.display_name)
        await interaction.response.send_message("Mute levé." if ok else "Cas introuvable ou déjà décidé.",
                                                ephemeral=True)


async def setup(bot):
    await bot.add_cog(AutomodCommands(bot))
