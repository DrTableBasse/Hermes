"""Publicités payantes en pièces. Seules `ad_submit` et `ad_reject` (SQL) déplacent des pièces."""
import logging
import re

import discord

from utils import automod_actions, settings as guild_settings, shop
from utils.automod_rules import AutomodConfig, check_message, invite_codes
from utils.database import db_manager
from utils.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

PRICE = 500
REVIEW_TITLE, TITLE = "📣  Publicité à valider", "📣  Publicité"
NONE = discord.AllowedMentions.none()
# Dans un embed, `[texte](url)` masque l'adresse : aucune URL dans le texte, le lien a son champ.
_HIDDEN = re.compile(r"://|\]\(|www\.", re.IGNORECASE)
# Un nom de domaine écrit sans « https:// » (« exemple.com », « site.fr/page ») : la fin doit être un
# suffixe courant, pour ne pas prendre « fin.Il » pour une adresse.
_DOMAIN = re.compile(
    r"(?<![\w@.-])[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9-]+)*\."
    r"(?:com|fr|net|org|io|gg|co|me|tv|xyz|info|app|dev|ly|be|ch|de|eu|uk|us|ca|ru|gl|link|club|online|site|shop)"
    r"(?![\w-])", re.IGNORECASE)


def has_link(text: str) -> bool:
    """Une URL, un nom de domaine, une adresse masquée ou une invitation Discord dans ``text``."""
    return bool(_HIDDEN.search(text) or _DOMAIN.search(text) or invite_codes(text))


async def has_blocked_word(guild_id: int, text: str) -> bool:
    """Un mot bloqué de l'automod (il ne voit ni les commandes ni les messages du bot)."""
    rules = AutomodConfig.from_row(await db_manager.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", guild_id))
    return bool(check_message(rules, text, 0))


def _valid(text: str, link: str | None) -> bool:
    if not 10 <= len(text) <= 500 or _HIDDEN.search(text) or invite_codes(f"{text} {link or ''}"):
        return False
    return link is None or (link.startswith("https://") and len(link) <= 200
                            and not any(c.isspace() or c in "[]()<>" for c in link))


async def refusal(guild, text: str, link: str | None) -> str | None:
    """Refus avant tout débit (`invalid`, `blocked`, `closed`), `None` si la demande peut être déposée."""
    if not _valid(text, link):
        return "invalid"
    # Les mots bloqués de l'automod valent aussi ici : il ne voit pas les commandes ni les messages du bot.
    if await has_blocked_word(guild.id, f"{text} {link or ''}"):
        return "blocked"
    settings = await config()
    if not settings or not settings["channel_id"] or guild.get_channel(settings["channel_id"]) is None:
        return "closed"
    return None


def render(ad, title: str = TITLE) -> discord.Embed:
    link = f"\n\n{ad['link']}" if ad["link"] else ""
    return hermes_embed(title=title, description=f"{ad['body']}{link}\n\nProposée par <@{ad['user_id']}>",
                        color=Colors.GOLD, footer_extra=f"Publicité n° {ad['id']}")


async def config():
    return await db_manager.fetchrow("SELECT channel_id FROM ad_config")


def channel_problem(guild, channel_id: int) -> str | None:
    """Pourquoi ce salon ne convient pas, `None` s'il convient."""
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return "Salon textuel introuvable."
    rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.send_messages and rights.embed_links and rights.read_message_history):
        return f"Il me manque des droits dans #{channel.name} (voir, écrire, intégrer des liens, lire l'historique)."
    return None


async def configure(guild, channel_id: int | None) -> str | None:
    """Vérifie puis enregistre le salon de publication ; vide : publicités fermées. Retourne le refus éventuel."""
    if channel_id is not None:
        problem = channel_problem(guild, channel_id)
        if problem:
            return problem
    await db_manager.execute(
        "INSERT INTO ad_config (channel_id) VALUES ($1) ON CONFLICT (id) DO UPDATE SET channel_id = EXCLUDED.channel_id",
        channel_id)
    return None


async def submit(bot, guild, member, text: str, link: str | None, view=None) -> dict:
    """Statuts : sent (avec `channel`, le ticket), delayed (débitée, ticket retenté), invalid, blocked,
    closed, pending, cooldown, funds.

    `view(ad_id)` construit les boutons du staff."""
    text, link = text.strip(), (link or "").strip() or None
    refused = await refusal(guild, text, link)
    if refused:
        return {"status": refused}
    await shop.mark_infinite(member)
    row = await db_manager.fetchrow("SELECT * FROM ad_submit($1, $2, $3, $4)", member.id, text, link, PRICE)
    if row["status"] != "ok":
        return {"status": row["status"]}
    ad = {"id": row["ad_id"], "user_id": member.id, "body": text, "link": link}
    try:
        channel = await _open_ticket(bot, guild, member, ad)
        await _send_review(channel, ad, view)
    except Exception as e:
        # Pas de remboursement : seul un refus du staff en rend. `resend_lost_reviews` réessaiera.
        logger.warning("Publicité %s sans ticket, nouvel essai à venir : %s", ad["id"], e)
        return {"status": "delayed", "balance": row["new_balance"]}
    return {"status": "sent", "balance": row["new_balance"], "channel": channel}


async def _open_ticket(bot, guild, member, ad):
    """Le ticket privé de la demande. Mémorisé aussitôt : un envoi raté ensuite le réutilise."""
    tickets = bot.get_cog("Tickets")
    if tickets is None:
        raise RuntimeError("cog Tickets absent")
    description = ad["body"] + (f"\n{ad['link']}" if ad["link"] else "")

    async def attach(channel):
        await db_manager.execute("UPDATE ad_requests SET review_channel_id = $2 WHERE id = $1", ad["id"], channel.id)

    # Les rôles qui peuvent trancher (`is_staff`) doivent voir le ticket.
    created = await tickets.create_ticket_channel(
        guild, member, "Publicité", description, prefix="publicite",
        extra_roles=guild_settings.get_roles(guild, "staff_roles"), on_created=attach)
    if created is None:
        raise RuntimeError("salon du ticket non créé")
    return created[0]


async def pending_in(channel_id: int) -> bool:
    """Une publicité attend-elle encore la décision du staff dans ce ticket ?"""
    return bool(await db_manager.fetchval(
        "SELECT 1 FROM ad_requests WHERE review_channel_id = $1 AND status IN ('pending', 'publishing')",
        channel_id))


async def _send_review(channel, ad, view) -> None:
    message = await channel.send(embed=render(ad, REVIEW_TITLE), allowed_mentions=NONE,
                                 view=view(ad["id"]) if view else None)
    try:
        await db_manager.execute(
            "UPDATE ad_requests SET review_channel_id = $2, review_message_id = $3 WHERE id = $1",
            ad["id"], channel.id, message.id)
    except Exception as e:  # le message est parti : au pire il sera renvoyé
        logger.warning("Message de validation %s non mémorisé : %s", ad["id"], e)


async def _ticket_channel(guild, channel_id):
    """Le salon du ticket s'il existe encore et reste ouvert, sinon `None`."""
    if not channel_id:
        return None
    status = await db_manager.fetchval("SELECT status FROM tickets WHERE channel_id = $1", channel_id)
    if status != "open":
        return None
    try:
        return guild.get_channel(channel_id) or await guild.fetch_channel(channel_id)
    except discord.NotFound:
        return None


async def resend_lost_reviews(bot, guild, view) -> None:
    """Sans expiration, une demande sans boutons resterait bloquée : on rouvre ce qui manque."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, body, link, review_channel_id, review_message_id FROM ad_requests "
        "WHERE status = 'pending' AND created_at <= NOW() - INTERVAL '2 minutes'")
    for ad in rows:
        try:
            channel = await _ticket_channel(guild, ad["review_channel_id"])
            if channel is not None and ad["review_message_id"]:
                try:
                    await channel.fetch_message(ad["review_message_id"])
                    continue
                except discord.NotFound:
                    pass
            if channel is None:
                # Parti du serveur : le ticket s'ouvre quand même, pour que le staff tranche.
                member = (await automod_actions.find_member(guild, ad["user_id"])
                          or await bot.fetch_user(ad["user_id"]))
                channel = await _open_ticket(bot, guild, member, ad)
            await _send_review(channel, ad, view)
        except Exception as e:  # passager : prochain passage
            logger.warning("Publicité %s non renvoyée au staff : %s", ad["id"], e)


async def _already_published(guild, channel, ad_id: int, since=None):
    """La publication n° `ad_id` déjà présente dans le salon depuis la demande. Lève si illisible."""
    async for message in channel.history(limit=500, after=since, oldest_first=False):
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
        "WHERE id = $1 AND status = 'pending' AND user_id <> $2 RETURNING id, user_id, body, link, created_at",
        ad_id, actor)
    if ad is None:
        return "unavailable"
    try:
        channel = guild.get_channel((await config())["channel_id"])
        # Un envoi déjà reçu par Discord mais signalé en échec (ou coupé par un arrêt) : on ne republie pas.
        message = await _already_published(guild, channel, ad_id, ad["created_at"])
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


async def refuse(guild, ad_id: int, actor: int) -> str:
    """Refus du staff : rejected (remboursée), published (déjà en ligne), unavailable, failed."""
    # Réservée comme une publication : « Publier » ne peut pas passer pendant la lecture de l'historique.
    ad = await db_manager.fetchrow(
        "UPDATE ad_requests SET status = 'publishing', decided_by = $2, decided_at = NOW() "
        "WHERE id = $1 AND status = 'pending' RETURNING created_at", ad_id, actor)
    if ad is None:
        return "unavailable"
    release = "UPDATE ad_requests SET status = 'pending', decided_by = NULL, decided_at = NULL WHERE id = $1"
    settings = await config()
    channel = guild.get_channel(settings["channel_id"]) if settings and settings["channel_id"] else None
    if channel is not None:
        try:
            message = await _already_published(guild, channel, ad_id, ad["created_at"])
        except Exception as e:
            logger.warning("Publicité %s : salon de publication illisible : %s", ad_id, e)
            await db_manager.execute(release, ad_id)
            return "failed"
        if message is not None:  # envoi reçu par Discord mais signalé en échec : pas de remboursement
            await db_manager.execute(
                "UPDATE ad_requests SET status = 'published', decided_by = $2, decided_at = NOW(), "
                "message_id = $3 WHERE id = $1", ad_id, actor, message.id)
            return "published"
    await db_manager.execute(release, ad_id)  # `ad_reject` n'agit que sur une demande en attente
    return "rejected" if await reject(ad_id, actor) else "unavailable"


async def author(ad_id: int):
    return await db_manager.fetchval("SELECT user_id FROM ad_requests WHERE id = $1", ad_id)


async def recover_stuck() -> None:
    # Arrêt pendant un envoi : la demande revient au staff, sinon elle resterait bloquée.
    await db_manager.execute(
        "UPDATE ad_requests SET status = 'pending', decided_by = NULL, decided_at = NULL "
        "WHERE status = 'publishing' AND decided_at <= NOW() - INTERVAL '10 minutes'")
