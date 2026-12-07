"""
Système de tickets Discord-only.
Flux : panneau (liste déroulante + formulaire, cogs/system/ticket_panel.py) ou site → salon privé créé → bouton Fermer → transcript envoyé
Contrôle staff : /ticket close | /ticket add | /ticket remove | /ticket list
"""

import io
import json
import logging
import discord
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime
from typing import Optional, Sequence

from utils import ads
from utils import automod_actions
from utils import ticket_chat
from utils import ticket_close
from utils.ticket_close import TICKET_TRANSCRIPT_ID, slug as _slug
from utils import settings
from utils.command_manager import command_enabled
from utils.decorators import administration_only
from utils.database import db_manager

logger = logging.getLogger(__name__)

# ── Configuration pré-câblée ──────────────────────────────────────────────────

# Catégorie des tickets : réglage ``ticket_category`` ; cette valeur historique
# s'applique tant que le réglage est vide.
DEFAULT_TICKET_CATEGORY_ID = 777139814599491584

# ─────────────────────────────────────────────────────────────────────────────


# ── Vue de contrôle (persistante – survit au restart) ─────────────────────────

class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Fermer le ticket", style=discord.ButtonStyle.danger,
        emoji="🔒", custom_id="ticket_ctrl_close",
    )
    async def btn_close(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog: Tickets = interaction.client.get_cog("Tickets")
        await cog.close_ticket(interaction)

    @discord.ui.button(
        label="Ajouter un membre", style=discord.ButtonStyle.primary,
        emoji="➕", custom_id="ticket_ctrl_add",
    )
    async def btn_add(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Sélectionnez le membre à ajouter :",
            view=AddMemberView(interaction.channel),
            ephemeral=True,
        )


class AddMemberView(discord.ui.View):
    def __init__(self, channel: discord.TextChannel):
        super().__init__(timeout=60)
        self.channel = channel

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Choisir un membre…")
    async def sel(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        member = select.values[0]
        await self.channel.set_permissions(
            member, read_messages=True, send_messages=True, attach_files=True
        )
        await self.channel.send(
            embed=discord.Embed(
                description=f"➕ {member.mention} ajouté par {interaction.user.mention}.",
                color=discord.Color.green(),
            )
        )
        await interaction.response.edit_message(content=f"✅ {member.mention} ajouté.", view=None)


class CloseConfirmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=30)
        self.confirmed = False

    @discord.ui.button(label="Confirmer", style=discord.ButtonStyle.danger, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        self.stop()
        await interaction.response.defer()

    @discord.ui.button(label="Annuler", style=discord.ButtonStyle.secondary, emoji="❌")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.send_message("❌ Fermeture annulée.", ephemeral=True)

    async def on_timeout(self):
        self.stop()


# ── Cog ───────────────────────────────────────────────────────────────────────

class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_view(TicketControlView())
        self._cleanup_closed_tickets.start()

    async def create_ticket_channel(
        self,
        guild: discord.Guild,
        member: discord.Member,
        subject: str,
        description: str,
        *,
        extra_embeds: Sequence[discord.Embed] = (),
        view: Optional[discord.ui.View] = None,
        prefix: str = "ticket",
        type_id: Optional[int] = None,
        answers: Optional[Sequence[tuple[str, str]]] = None,
        extra_roles: Sequence[discord.Role] = (),
        on_created=None,
    ) -> Optional[tuple[discord.TextChannel, int]]:
        """Crée le salon et la ligne ``tickets`` d'un membre, sans interaction.

        Le membre garde l'écriture dans son salon (surcharge de membre : elle l'emporte sur un
        rôle de mute). Renvoie ``(salon, numéro)``, ou ``None`` si la catégorie est introuvable
        ou si Discord refuse la création.
        """
        category = guild.get_channel(settings.get_int('ticket_category', DEFAULT_TICKET_CATEGORY_ID))
        if not category:
            return None

        ticket_num = (
            await db_manager.fetchval("SELECT COUNT(*) FROM tickets WHERE guild_id = $1", guild.id) or 0
        ) + 1

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            guild.me: discord.PermissionOverwrite(
                read_messages=True, send_messages=True,
                manage_channels=True, manage_messages=True,
            ),
        }
        # Un `discord.User` a quitté le serveur : ticket pour le staff seul.
        if not isinstance(member, discord.User):
            overwrites[member] = discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True)
        for role in guild.roles:
            if role.permissions.administrator or role.permissions.manage_channels or role in extra_roles:
                overwrites[role] = discord.PermissionOverwrite(
                    read_messages=True, send_messages=True
                )

        try:
            channel = await category.create_text_channel(
                name=f"{prefix}-{_slug(member.display_name)}",
                overwrites=overwrites,
                topic=f"Ticket de {member} | {subject[:80]}",
            )
        except discord.Forbidden:
            return None

        await db_manager.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id, ticket_number, subject, type_id, answers) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)",
            guild.id, channel.id, member.id, ticket_num, subject[:200], type_id,
            json.dumps([list(a) for a in answers], ensure_ascii=False) if answers is not None else None,
        )
        ticket_chat.invalidate_cache()
        if on_created is not None:  # rattacher le salon avant tout envoi qui pourrait échouer
            try:
                await on_created(channel)
            except Exception:  # sans rattachement, le ticket resterait orphelin : on le retire
                try:
                    await channel.delete(reason="Ticket non rattaché à sa demande")
                    await db_manager.execute("DELETE FROM tickets WHERE channel_id = $1", channel.id)
                except Exception as e:
                    logger.warning("Ticket orphelin %s non retiré : %s", channel.id, e)
                ticket_chat.invalidate_cache()
                raise

        welcome = discord.Embed(
            title=f"🎫 Ticket #{ticket_num:04d} — {subject}",
            color=0x5865F2,
            timestamp=discord.utils.utcnow(),
        )
        welcome.add_field(name="👤 Ouvert par", value=member.mention, inline=True)
        if answers is None:
            welcome.add_field(name="📋 Sujet", value=subject, inline=True)
            welcome.add_field(name="📝 Description", value=description, inline=False)
        else:
            for label, value in answers:
                if value:  # une réponse facultative laissée vide n'est pas affichée
                    welcome.add_field(name=label[:256], value=value[:1024], inline=False)
        welcome.set_thumbnail(url=member.display_avatar.url)
        welcome.set_footer(text=f"Ticket #{ticket_num:04d} • Le staff vous répondra dès que possible")
        # Seul le membre est notifié : le texte saisi (réponses) ne peut mentionner personne d'autre.
        await channel.send(content=member.mention, embeds=[welcome, *extra_embeds],
                           view=view if view is not None else TicketControlView(),
                           allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False))

        trans_ch = guild.get_channel(TICKET_TRANSCRIPT_ID)
        if trans_ch:
            log_e = discord.Embed(
                title="🎫 Nouveau ticket ouvert",
                color=discord.Color.green(),
                timestamp=discord.utils.utcnow(),
            )
            log_e.add_field(name="Utilisateur", value=f"{member.mention} (`{member.id}`)")
            log_e.add_field(name="Salon", value=channel.mention)
            log_e.add_field(name="Sujet", value=subject)
            log_e.add_field(name="Description", value=description[:500], inline=False)
            try:
                await trans_ch.send(embed=log_e)
            except discord.HTTPException as e:  # le ticket existe : le journal ne doit pas le faire échouer
                logger.warning("Ouverture du ticket %s non journalisée : %s", ticket_num, e)

        return channel, ticket_num

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await ticket_chat.on_ticket_message(message)

    # ── Fermeture ─────────────────────────────────────────────────────────────

    async def close_ticket(self, interaction: discord.Interaction):
        ticket = await db_manager.fetchrow(
            "SELECT id, user_id, subject, ticket_number FROM tickets "
            "WHERE channel_id = $1 AND status = 'open'",
            interaction.channel.id,
        )
        if not ticket:
            return await interaction.response.send_message(
                "❌ Ce salon n'est pas un ticket actif.", ephemeral=True
            )

        # Seuls le créateur du ticket et le staff (manage_channels) peuvent fermer
        is_owner = interaction.user.id == ticket["user_id"]
        is_staff = (interaction.channel.permissions_for(interaction.user).manage_channels
                    or automod_actions.is_staff(interaction.user))
        if not is_owner and not is_staff:
            return await interaction.response.send_message(
                "❌ Seul le créateur du ticket ou un membre du staff peut fermer ce ticket.",
                ephemeral=True,
            )

        # Fermer sans décision laisserait la publicité payée sans issue.
        if await ads.pending_in(interaction.channel.id):
            return await interaction.response.send_message(
                "❌ La publicité de ce ticket attend la décision du staff : « Publier » ou « Refuser » d'abord.",
                ephemeral=True,
            )

        view = CloseConfirmView()
        await interaction.response.send_message(
            "⚠️ Confirmer la fermeture de ce ticket ?", view=view, ephemeral=True
        )
        await view.wait()
        if not view.confirmed:
            return

        result = await ticket_close.close(
            interaction.guild, interaction.channel.id,
            closed_by=interaction.user.mention, footer=f"Fermé par {interaction.user}")
        if result != "closed":
            await interaction.followup.send(
                "❌ La publicité de ce ticket attend la décision du staff." if result == "ad_pending"
                else "❌ Ce ticket est déjà fermé ou en cours de fermeture.", ephemeral=True)

    # ── Tâche de suppression différée (48h après fermeture) ───────────────────

    @tasks.loop(minutes=10)
    async def _cleanup_closed_tickets(self):
        try:
            rows = await db_manager.fetch(
                "SELECT guild_id, channel_id FROM tickets "
                "WHERE status = 'closed' AND closed_at IS NOT NULL "
                "AND closed_at + interval '48 hours' <= NOW() AND channel_deleted_at IS NULL"
            )
            for row in rows:
                try:
                    guild = self.bot.get_guild(row["guild_id"])
                    if not guild:
                        continue
                    channel = guild.get_channel(row["channel_id"])
                    if channel:
                        try:
                            await channel.delete(reason="Ticket fermé depuis 48h")
                        except discord.NotFound:
                            pass
                        except discord.Forbidden:
                            # On retentera au prochain passage une fois la permission corrigée
                            logger.warning(
                                "_cleanup_closed_tickets: permission refusée pour supprimer channel_id=%s",
                                row["channel_id"],
                            )
                            continue
                    # channel_id est conservé pour l'historique : on marque le salon supprimé
                    await db_manager.execute(
                        "UPDATE tickets SET channel_deleted_at = NOW() WHERE channel_id = $1",
                        row["channel_id"],
                    )
                except Exception:
                    logger.error(
                        "_cleanup_closed_tickets: échec traitement channel_id=%s",
                        row["channel_id"], exc_info=True,
                    )
        except Exception:
            # Sans ce catch-all, discord.ext.tasks arrête définitivement la boucle
            # au premier incident (ex: hoquet DB) et plus aucun salon n'est nettoyé.
            logger.error("_cleanup_closed_tickets: itération échouée", exc_info=True)

    @_cleanup_closed_tickets.before_loop
    async def _before_cleanup(self):
        await self.bot.wait_until_ready()

    # ── Slash commands de gestion ─────────────────────────────────────────────

    ticket_group = app_commands.Group(name="ticket", description="Gestion des tickets (staff)")

    @ticket_group.command(name="panneau", description="Publier ou mettre à jour le panneau d'ouverture de tickets")
    @app_commands.describe(salon="Salon du panneau (par défaut : celui déjà utilisé)")
    @command_enabled()
    @administration_only()
    async def ticket_panneau(self, interaction: discord.Interaction, salon: Optional[discord.TextChannel] = None):
        from cogs.system import ticket_panel
        await interaction.response.defer(ephemeral=True)
        try:
            message = await ticket_panel.publish_panel(self.bot, interaction.guild, salon)
        except discord.HTTPException as exc:
            logger.warning("Panneau de tickets non publié : %s", exc)
            return await interaction.followup.send("❌ Publication impossible (droits manquants dans ce salon ?).", ephemeral=True)
        if message is None:
            return await interaction.followup.send(
                "❌ Aucun panneau configuré ou aucun salon connu : indique un salon.", ephemeral=True)
        await interaction.followup.send(f"✅ Panneau à jour : {message.jump_url}", ephemeral=True)

    @ticket_group.command(name="close", description="Fermer le ticket dans ce salon")
    async def ticket_close(self, interaction: discord.Interaction):
        await self.close_ticket(interaction)

    @ticket_group.command(name="add", description="Ajouter un membre à ce ticket")
    @app_commands.describe(member="Le membre à ajouter")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def ticket_add(self, interaction: discord.Interaction, member: discord.Member):
        if not await db_manager.fetchrow(
            "SELECT id FROM tickets WHERE channel_id = $1 AND status = 'open'",
            interaction.channel.id,
        ):
            return await interaction.response.send_message(
                "❌ Ce salon n'est pas un ticket actif.", ephemeral=True
            )
        await interaction.channel.set_permissions(
            member, read_messages=True, send_messages=True, attach_files=True
        )
        await interaction.response.send_message(
            embed=discord.Embed(
                description=f"➕ {member.mention} ajouté par {interaction.user.mention}.",
                color=discord.Color.green(),
            )
        )

    @ticket_group.command(name="remove", description="Retirer un membre de ce ticket")
    @app_commands.describe(member="Le membre à retirer")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def ticket_remove(self, interaction: discord.Interaction, member: discord.Member):
        if not await db_manager.fetchrow(
            "SELECT id FROM tickets WHERE channel_id = $1 AND status = 'open'",
            interaction.channel.id,
        ):
            return await interaction.response.send_message(
                "❌ Ce salon n'est pas un ticket actif.", ephemeral=True
            )
        await interaction.channel.set_permissions(member, overwrite=None)
        await interaction.response.send_message(
            embed=discord.Embed(
                description=f"➖ {member.mention} retiré par {interaction.user.mention}.",
                color=discord.Color.red(),
            )
        )

    @ticket_group.command(name="list", description="Lister les tickets ouverts")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def ticket_list(self, interaction: discord.Interaction):
        tickets = await db_manager.fetch(
            "SELECT channel_id, user_id, subject, created_at FROM tickets "
            "WHERE guild_id = $1 AND status = 'open' ORDER BY created_at DESC",
            interaction.guild.id,
        )
        if not tickets:
            return await interaction.response.send_message("✅ Aucun ticket ouvert.", ephemeral=True)

        embed = discord.Embed(
            title=f"🎫 Tickets ouverts ({len(tickets)})",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow(),
        )
        for t in tickets[:25]:
            ch = interaction.guild.get_channel(t["channel_id"])
            member = interaction.guild.get_member(t["user_id"])
            embed.add_field(
                name=ch.name if ch else str(t["channel_id"]),
                value=f"👤 {member.mention if member else t['user_id']}\n📋 {t['subject']}\n📅 {str(t['created_at'])[:10]}",
                inline=True,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
