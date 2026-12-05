"""Publicités payantes en pièces. Seules `ad_submit` et `ad_reject` (SQL) déplacent des pièces."""
import logging
import re

import discord

from utils import settings, shop
from utils.automod_rules import AutomodConfig, check_message, invite_codes
from utils.database import db_manager
from utils.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

PRICE = 500
REVIEW_TITLE, TITLE = "📣  Publicité à valider", "📣  Publicité"
NONE = discord.AllowedMentions.none()
# Dans un embed, `[texte](url)` masque l'adresse : aucune URL dans le texte, le lien a son champ.
_HIDDEN = re.compile(r"://|\]\(|www\.", re.IGNORECASE)


def _valid(text: str, link: str | None) -> bool:
    if not 10 <= len(text) <= 500 or _HIDDEN.search(text) or invite_codes(f"{text} {link or ''}"):
        return False
    return link is None or (link.startswith("https://") and len(link) <= 200
                            and not any(c.isspace() or c in "[]()<>" for c in link))


def render(ad, title: str = TITLE) -> discord.Embed:
    link = f"\n\n{ad['link']}" if ad["link"] else ""
    return hermes_embed(title=title, description=f"{ad['body']}{link}\n\nProposée par <@{ad['user_id']}>",
                        color=Colors.GOLD, footer_extra=f"Publicité n° {ad['id']}")


async def config():
    return await db_manager.fetchrow("SELECT channel_id, review_channel_id FROM ad_config")


def _exposed(guild, channel) -> list[str]:
    """Rôles et membres hors staff qui voient `channel` : les demandes en attente y seraient lisibles."""
    staff = {r.id for r in settings.get_roles(guild, "staff_roles")}
    # Rôle géré : celui d'un bot ou d'une intégration, pas un groupe de membres (sauf les boosters).
    found = [r.name for r in guild.roles
             if r.id not in staff and not r.permissions.administrator
             and not (r.managed and not r.is_premium_subscriber())
             and channel.permissions_for(r).view_channel]
    for target, overwrite in channel.overwrites.items():
        if (isinstance(target, discord.Member) and overwrite.view_channel and not target.bot
                and not target.guild_permissions.administrator and not any(r.id in staff for r in target.roles)):
            found.append(target.display_name)
    return found


def channel_problem(guild, channel_id: int | None, review: bool) -> str | None:
    """Pourquoi ce salon ne convient pas, `None` s'il convient."""
    channel = guild.get_channel(channel_id) if channel_id else None
    if not isinstance(channel, discord.TextChannel):
        return "Salon textuel introuvable."
    rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.send_messages and rights.embed_links and rights.read_message_history):
        return f"Il me manque des droits dans #{channel.name} (voir, écrire, intégrer des liens, lire l'historique)."
    if review:
        exposed = _exposed(guild, channel)
        if exposed:
            return (f"Le salon de validation doit être réservé au staff : #{channel.name} est visible par "
                    f"{', '.join(exposed[:5])}.")
    return None


async def configure(guild, channel_id: int | None, review_channel_id: int | None) -> str | None:
    """Vérifie puis enregistre ; un salon vide ferme les publicités. Retourne le refus éventuel."""
    for value, review in ((channel_id, False), (review_channel_id, True)):
        if value is not None:
            problem = channel_problem(guild, value, review)
            if problem:
                return problem
    await set_channels(channel_id, review_channel_id)
    return None


async def set_channels(channel_id: int | None, review_channel_id: int | None) -> None:
    await db_manager.execute(
        "INSERT INTO ad_config (channel_id, review_channel_id) VALUES ($1, $2) "
        "ON CONFLICT (id) DO UPDATE SET channel_id = EXCLUDED.channel_id, "
        "review_channel_id = EXCLUDED.review_channel_id", channel_id, review_channel_id)


async def submit(guild, member, text: str, link: str | None, view=None) -> dict:
    """Statuts : sent, invalid, blocked, closed, pending, cooldown, funds, failed (remboursé).

    `view(ad_id)` construit les boutons du staff."""
    text, link = text.strip(), (link or "").strip() or None
    if not _valid(text, link):
        return {"status": "invalid"}
    # Les mots bloqués de l'automod valent aussi ici : il ne voit pas les commandes ni les messages du bot.
    rules = AutomodConfig.from_row(await db_manager.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", guild.id))
    if check_message(rules, f"{text} {link or ''}", 0):
        return {"status": "blocked"}
    settings = await config()
    review = guild.get_channel(settings["review_channel_id"]) if settings else None
    if review is None or guild.get_channel(settings["channel_id"]) is None:
        return {"status": "closed"}
    await shop.mark_infinite(member)
    row = await db_manager.fetchrow("SELECT * FROM ad_submit($1, $2, $3, $4)", member.id, text, link, PRICE)
    if row["status"] != "ok":
        return {"status": row["status"]}
    ad = {"id": row["ad_id"], "user_id": member.id, "body": text, "link": link}
    try:
        await review.send(embed=render(ad, REVIEW_TITLE), allowed_mentions=NONE,
                          view=view(ad["id"]) if view else None)
    except Exception as e:
        logger.warning("Publicité %s non transmise au staff : %s", ad["id"], e)
        await reject(ad["id"])
        return {"status": "failed"}
    return {"status": "sent", "balance": row["new_balance"]}


async def _already_published(guild, channel, ad_id: int):
    """La publication n° `ad_id` déjà présente parmi les derniers messages du salon. Lève si illisible."""
    async for message in channel.history(limit=100):
        if message.author.id != guild.me.id or not message.embeds:
            continue
        embed = message.embeds[0]
        footer = (embed.footer.text or "").split("  ·  ")[0]
        if embed.title == TITLE and footer == f"Publicité n° {ad_id}":
            return message
    return None


async def approve(guild, ad_id: int, actor: int) -> str:
    """published, unavailable (déjà traitée ou la sienne), failed (reste en attente)."""
    # Réservée avant l'envoi : deux clics ne publient pas deux fois.
    ad = await db_manager.fetchrow(
        "UPDATE ad_requests SET status = 'publishing', decided_by = $2, decided_at = NOW() "
        "WHERE id = $1 AND status = 'pending' AND user_id <> $2 RETURNING id, user_id, body, link", ad_id, actor)
    if ad is None:
        return "unavailable"
    try:
        channel = guild.get_channel((await config())["channel_id"])
        # Un envoi déjà reçu par Discord mais signalé en échec (ou coupé par un arrêt) : on ne republie pas.
        message = await _already_published(guild, channel, ad_id)
        if message is None:
            message = await channel.send(embed=render(ad), allowed_mentions=NONE)
    except Exception as e:
        logger.warning("Publicité %s non publiée : %s", ad_id, e)
        await db_manager.execute(
            "UPDATE ad_requests SET status = 'pending', decided_by = NULL, decided_at = NULL WHERE id = $1", ad_id)
        return "failed"
    await db_manager.execute(
        "UPDATE ad_requests SET status = 'published', message_id = $2 WHERE id = $1", ad_id, message.id)
    return "published"


async def reject(ad_id: int, actor: int | None = None) -> bool:
    row = await db_manager.fetchrow("SELECT ad_reject($1, $2) AS done", ad_id, actor)
    return bool(row and row["done"])


async def author(ad_id: int):
    return await db_manager.fetchval("SELECT user_id FROM ad_requests WHERE id = $1", ad_id)


async def recover_stuck() -> None:
    # Arrêt pendant un envoi : la demande revient au staff, sinon elle resterait bloquée.
    await db_manager.execute(
        "UPDATE ad_requests SET status = 'pending', decided_by = NULL, decided_at = NULL "
        "WHERE status = 'publishing' AND decided_at <= NOW() - INTERVAL '10 minutes'")
