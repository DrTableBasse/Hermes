"""
Système de tickets Discord-only.
Flux : /newticket [sujet] → salon privé créé → bouton Fermer → transcript envoyé
Contrôle staff : /ticket close | /ticket add | /ticket remove | /ticket list
"""

import io
import html
import json
import asyncio
import logging
import unicodedata
import re
import discord
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime
from typing import Optional, Sequence

from utils import settings
from utils.command_manager import command_enabled
from utils.decorators import administration_only
from utils.database import db_manager
from utils.transcript import message_block

logger = logging.getLogger(__name__)

# ── Configuration pré-câblée ──────────────────────────────────────────────────

# Catégorie des tickets : réglage ``ticket_category`` ; cette valeur historique
# s'applique tant que le réglage est vide.
DEFAULT_TICKET_CATEGORY_ID = 777139814599491584
TICKET_TRANSCRIPT_ID  = 777140940053151774

# ─────────────────────────────────────────────────────────────────────────────


def _slug(text: str, max_len: int = 20) -> str:
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:max_len] or "ticket"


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


# ── Modal formulaire ──────────────────────────────────────────────────────────

class NewTicketModal(discord.ui.Modal, title="🎫 Ouvrir un ticket"):
    sujet = discord.ui.TextInput(
        label="Sujet",
        placeholder="Ex : Problème avec mon rang, Demande de partenariat…",
        max_length=100,
        required=True,
    )
    description = discord.ui.TextInput(
        label="Description",
        placeholder="Décrivez votre demande en détail…",
        style=discord.TextStyle.paragraph,
        max_length=1000,
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog: Tickets = interaction.client.get_cog("Tickets")
        await cog._create_ticket(interaction, self.sujet.value, self.description.value)


# ── Cog ───────────────────────────────────────────────────────────────────────

class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_view(TicketControlView())
        self._cleanup_closed_tickets.start()

    # ── /newticket ────────────────────────────────────────────────────────────

    @app_commands.command(name="newticket", description="Ouvrir un ticket de support")
    async def newticket(self, interaction: discord.Interaction):
        existing = await db_manager.fetchrow(
            "SELECT channel_id FROM tickets WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
            interaction.guild.id, interaction.user.id,
        )
        if existing:
            ch = interaction.guild.get_channel(existing["channel_id"])
            if ch:
                return await interaction.response.send_message(
                    f"❌ Vous avez déjà un ticket ouvert : {ch.mention}", ephemeral=True
                )
        await interaction.response.send_modal(NewTicketModal())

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
            member: discord.PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True
            ),
            guild.me: discord.PermissionOverwrite(
                read_messages=True, send_messages=True,
                manage_channels=True, manage_messages=True,
            ),
        }
        for role in guild.roles:
            if role.permissions.administrator or role.permissions.manage_channels:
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
            await trans_ch.send(embed=log_e)

        return channel, ticket_num

    async def _create_ticket(self, interaction: discord.Interaction, sujet: str, description: str):
        result = await self.create_ticket_channel(interaction.guild, interaction.user, sujet, description)
        if result is None:
            return await interaction.followup.send(
                "❌ Catégorie de tickets introuvable ou création refusée. Contactez un administrateur.",
                ephemeral=True,
            )
        channel, _ = result
        await interaction.followup.send(f"✅ Votre ticket a été créé : {channel.mention}", ephemeral=True)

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
        is_staff = interaction.channel.permissions_for(interaction.user).manage_channels
        if not is_owner and not is_staff:
            return await interaction.response.send_message(
                "❌ Seul le créateur du ticket ou un membre du staff peut fermer ce ticket.",
                ephemeral=True,
            )

        view = CloseConfirmView()
        await interaction.response.send_message(
            "⚠️ Confirmer la fermeture de ce ticket ?", view=view, ephemeral=True
        )
        await view.wait()
        if not view.confirmed:
            return

        transcript_bytes = await self._html_transcript(interaction.channel, ticket["ticket_number"])
        filename = f"ticket-{ticket['ticket_number']:04d}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.html"

        user = interaction.guild.get_member(ticket["user_id"])

        trans_ch = interaction.guild.get_channel(TICKET_TRANSCRIPT_ID)
        if trans_ch:
            t_embed = discord.Embed(
                title=f"📄 Transcript — {ticket['subject']}",
                color=discord.Color.blue(),
                timestamp=discord.utils.utcnow(),
            )
            t_embed.add_field(name="Salon", value=interaction.channel.name)
            t_embed.add_field(name="Ouvert par", value=user.mention if user else f"`{ticket['user_id']}`")
            t_embed.add_field(name="Fermé par", value=interaction.user.mention)
            t_embed.set_footer(text=f"Ticket #{ticket['ticket_number']:04d}")
            await trans_ch.send(
                embed=t_embed,
                file=discord.File(io.BytesIO(transcript_bytes), filename=filename),
            )

        await db_manager.execute(
            "UPDATE tickets SET status = 'closed', closed_at = NOW(), transcript_html = $2 WHERE id = $1",
            ticket["id"], transcript_bytes.decode("utf-8"),
        )

        # Renommer le salon : ticket-pseudo✅
        try:
            display = user.display_name if user else str(ticket["user_id"])
            await interaction.channel.edit(name=f"ticket-{_slug(display)}✅")
        except (discord.Forbidden, discord.HTTPException):
            pass

        close_e = discord.Embed(
            title="🔒 Ticket fermé",
            description=(
                "Ce ticket a été fermé et le transcript a été sauvegardé.\n"
                "**Ce salon sera supprimé automatiquement dans 48h.**"
            ),
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        close_e.set_footer(text=f"Fermé par {interaction.user}")
        await interaction.channel.send(embed=close_e)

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

    # ── HTML transcript ───────────────────────────────────────────────────────

    async def _html_transcript(self, channel: discord.TextChannel, ticket_num: int) -> bytes:
        messages_html = ""
        async for msg in channel.history(limit=500, oldest_first=True):
            messages_html += message_block(
                author=str(msg.author),
                display_name=msg.author.display_name,
                is_bot=msg.author.bot,
                timestamp=msg.created_at.strftime("%d/%m/%Y %H:%M:%S"),
                content=msg.content or "",
                embeds=[(e.title, e.description, [(f.name, f.value) for f in e.fields])
                        for e in msg.embeds],
                attachments=[(a.url, a.filename) for a in msg.attachments],
            )
        doc = (
            f'<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8">'
            f'<title>Ticket #{ticket_num:04d}</title>'
            f'<style>*{{box-sizing:border-box;margin:0;padding:0}}'
            f'body{{background:#36393f;color:#dcddde;font-family:Arial,sans-serif;line-height:1.4}}'
            f'.hd{{background:#2f3136;padding:20px;border-bottom:2px solid #202225}}'
            f'.hd h1{{color:#fff}}.hd p{{color:#8e9297;font-size:.85em;margin-top:4px}}'
            f'.mg{{display:flex;align-items:flex-start;padding:8px 16px}}.mg:hover{{background:#32353b}}'
            f'.av{{width:40px;height:40px;border-radius:50%;background:#5865f2;margin-right:14px;'
            f'flex-shrink:0;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700}}'
            f'.mc{{flex:1;min-width:0}}.mh{{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}}'
            f'.un{{font-weight:700;color:#fff}}.bt{{background:#5865f2;color:#fff;font-size:.6em;padding:1px 5px;border-radius:3px}}'
            f'.ts{{color:#72767d;font-size:.72em}}.mt{{margin-top:3px;white-space:pre-wrap;word-break:break-word}}'
            f'.emb{{border-left:4px solid #5865f2;background:#2f3136;border-radius:0 4px 4px 0;'
            f'padding:10px 14px;margin-top:6px;max-width:520px}}'
            f'.att{{margin-top:4px;font-size:.85em}}.att a{{color:#00b0f4}}'
            f'.ft{{background:#2f3136;padding:14px;text-align:center;color:#72767d;font-size:.78em;'
            f'border-top:1px solid #202225}}</style></head>'
            f'<body><div class="hd">'
            f'<h1>🎫 Transcript — Ticket #{ticket_num:04d} ({html.escape(channel.name)})</h1>'
            f'<p>Généré le {datetime.now().strftime("%d/%m/%Y à %H:%M:%S")} • {html.escape(channel.guild.name)}</p></div>'
            f'{messages_html}<div class="ft">Hermes — Système de tickets</div></body></html>'
        )
        return doc.encode("utf-8")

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
