"""Publicités payantes en pièces. Seules `ad_submit` et `ad_reject` (SQL) déplacent des pièces."""
import logging
import re

import discord

from utils import shop
from utils.automod_rules import AutomodConfig, check_message, invite_codes
from utils.database import db_manager
from utils.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

PRICE = 500
EXPIRY_DAYS = 7  # sans décision du staff : remboursé
NONE = discord.AllowedMentions.none()
# Dans un embed, `[texte](url)` masque l'adresse : aucune URL dans le texte, le lien a son champ.
_HIDDEN = re.compile(r"://|\]\(|www\.", re.IGNORECASE)


def _valid(text: str, link: str | None) -> bool:
    if not 10 <= len(text) <= 500 or _HIDDEN.search(text) or invite_codes(f"{text} {link or ''}"):
        return False
    return link is None or (link.startswith("https://") and len(link) <= 200
                            and not any(c.isspace() or c in "[]()<>" for c in link))


def render(ad, title: str = "📣  Publicité") -> discord.Embed:
    link = f"\n\n{ad['link']}" if ad["link"] else ""
    return hermes_embed(title=title, description=f"{ad['body']}{link}\n\nProposée par <@{ad['user_id']}>",
                        color=Colors.GOLD, footer_extra=f"Publicité n° {ad['id']}")


async def config():
    return await db_manager.fetchrow("SELECT channel_id, review_channel_id FROM ad_config")


async def set_channels(channel_id: int, review_channel_id: int) -> None:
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
        await review.send(embed=render(ad, "📣  Publicité à valider"), allowed_mentions=NONE,
                          view=view(ad["id"]) if view else None)
    except Exception as e:
        logger.warning("Publicité %s non transmise au staff : %s", ad["id"], e)
        await reject(ad["id"])
        return {"status": "failed"}
    return {"status": "sent", "balance": row["new_balance"]}


async def approve(guild, ad_id: int, actor: int) -> str:
    """published, unavailable (déjà traitée ou la sienne), failed (reste en attente)."""
    # Réservée avant l'envoi : deux clics ne publient pas deux fois.
    ad = await db_manager.fetchrow(
        "UPDATE ad_requests SET status = 'publishing', decided_by = $2, decided_at = NOW() "
        "WHERE id = $1 AND status = 'pending' AND user_id <> $2 RETURNING id, user_id, body, link", ad_id, actor)
    if ad is None:
        return "unavailable"
    try:
        settings = await config()
        message = await guild.get_channel(settings["channel_id"]).send(embed=render(ad), allowed_mentions=NONE)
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


async def expire_old() -> None:
    # Arrêt pendant un envoi : la demande revient au staff (qui voit le salon), sinon les pièces seraient perdues.
    await db_manager.execute(
        "UPDATE ad_requests SET status = 'pending', decided_by = NULL, decided_at = NULL "
        "WHERE status = 'publishing' AND decided_at <= NOW() - INTERVAL '10 minutes'")
    rows = await db_manager.fetch(
        "SELECT id FROM ad_requests WHERE status = 'pending' AND created_at <= NOW() - make_interval(days => $1)",
        EXPIRY_DAYS)
    for row in rows:
        try:
            await reject(row["id"])
        except Exception as e:
            logger.error("Publicité %s non remboursée : %s", row["id"], e)
