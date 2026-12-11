"""« Envoyer un essai » : le message réel, avec des valeurs d'exemple, dans le salon d'essai du staff.

Garanties : même code de rendu que le message réel ; aucune mention ne peut partir ; préfixe « Essai » ; aucun
composant actif (les boutons et menus sont grisés, sous un ``custom_id`` que rien n'écoute) ; aucune écriture.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord

from utils import (ads, birthdays, community_events_views, live_alerts, moderation_report, settings, suggestions,
                   suggestions_views, test_channel)
from utils.database import db_manager
from utils.ticket_types import load_types

logger = logging.getLogger(__name__)

NONE = discord.AllowedMentions.none()
PREFIX = "🧪 **Essai**"
SAMPLE_AMOUNT = 100


class Refusal(Exception):
    """Pourquoi l'essai ne part pas, en clair."""


async def _destination(guild) -> discord.TextChannel:
    """Le salon d'essai, seulement s'il est utilisable et réservé au staff. Jamais créé d'ici."""
    await settings.load()
    value = await db_manager.fetchval("SELECT value FROM bot_settings WHERE key = $1", test_channel.KEY)
    channel = guild.get_channel(int(value)) if value and str(value).isdigit() else None
    if not isinstance(channel, discord.TextChannel):
        raise Refusal("Le « Salon d'essai (staff) » n'est pas réglé (page Réglages de l'administration).")
    have = channel.permissions_for(guild.me)
    if not all(getattr(have, p) for p in test_channel.SEND_PERMS):
        raise Refusal(f"Hermes ne peut pas écrire dans #{channel.name} : « Vérifier » le salon d'essai.")
    problems, _ = test_channel.visibility(guild, channel)
    if problems:
        raise Refusal(problems[0])
    return channel


async def status(guild) -> dict:
    try:
        channel = await _destination(guild)
    except Refusal as e:
        return {"ready": False, "reason": str(e), "channel": None}
    return {"ready": True, "reason": None, "channel": channel.name}


def _inert(*items: discord.ui.Item) -> discord.ui.View:
    """Les vrais composants, mais morts : grisés, renommés ``essai:…``, et la vue arrêtée n'est jamais écoutée."""
    view = discord.ui.View(timeout=None)
    for number, item in enumerate(items):
        item = getattr(item, "item", item)  # un DynamicItem enveloppe le bouton
        item.disabled, item.custom_id = True, f"essai:{number}"
        view.add_item(item)
    view.stop()
    return view


# ── Une fonction par message : (contenu, embed, vue) ─────────────────────────

async def _welcome(guild, member, _):
    from cogs.system.welcome import welcome_embed
    return "", welcome_embed(member), None


async def _goodbye(guild, member, _):
    from cogs.system.welcome import goodbye_embed
    return "", goodbye_embed(member), None


async def _birthday(guild, member, _):
    return birthdays.announcement_text(member.mention, SAMPLE_AMOUNT), None, None


async def _tenure(guild, member, _):
    from cogs.system.tenure import congratulation_text
    return congratulation_text(member.display_name, 2), None, None


async def _event(guild, member, _):
    start = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=1)
    event = {"id": 0, "title": "Soirée d'exemple", "description": "Description d'exemple.", "starts_at": start,
             "ends_at": start + timedelta(hours=2), "game_name": "Jeu d'exemple", "organizer_id": member.id,
             "status": "scheduled", "capacity": 8, "report": None}
    buttons = [community_events_views.SignupButton(0, answer) for answer in community_events_views.LABELS]
    return "", community_events_views.render(event, []), _inert(*buttons)


async def _ad(guild, member, _):
    sample = {"id": 0, "user_id": member.id, "body": "Texte de la publicité d'exemple.",
              "link": "https://example.com"}
    return "", ads.render(sample), None


async def _suggestion(guild, member, _):
    row = {"id": 0, "content": "Idée d'exemple : un salon pour les recettes.", "status": "open",
           "staff_note": None}
    embed = suggestions.render(row, 3, 1, member.display_name)
    return "", embed, _inert(suggestions_views.VoteButton(0, 1), suggestions_views.VoteButton(0, -1))


async def _ticket_panel(guild, member, _):
    from cogs.system.ticket_panel import TicketTypeSelect, panel_embed
    panel = await db_manager.fetchrow(
        "SELECT title, description, color, footer FROM ticket_panels WHERE guild_id = $1 ORDER BY id LIMIT 1",
        guild.id)
    if panel is None:
        raise Refusal("Aucun panneau de tickets n'est défini : /ticket panneau sur Discord.")
    types = await load_types(guild.id)
    view = _inert(TicketTypeSelect(types)) if types else None
    return "", panel_embed(panel), view


async def _mod_report(guild, member, _):
    end = datetime.now(timezone.utc).date()
    stats = moderation_report.ReportStats(
        week_start=end - timedelta(days=7), week_end=end, infractions={"spam": 3, "mot": 1},
        top_members=[(member.id, 4)], cases={"open": 1}, sanctions={"warn": 2}, appeals={"open": 1},
        checks={"approved": 1})
    return "", moderation_report.build_embed(stats), None


async def _stream(guild, member, source_id: int):
    source = await db_manager.fetchrow("SELECT * FROM live_sources WHERE id = $1 AND guild_id = $2",
                                       source_id, guild.id)
    if source is None:
        raise Refusal("Cette fiche n'existe plus.")
    name = source["display_name"]
    if source["platform"] == "twitch":
        stream = {"user_login": source["external_id"], "title": "Titre d'exemple", "game_name": "Jeu d'exemple",
                  "viewer_count": 42, "thumbnail_url": ""}
        embed, url, title, game = (live_alerts.twitch_embed(stream, name), live_alerts.twitch_url(stream),
                                   stream["title"], stream["game_name"])
    else:
        video = {"id": "exemple", "title": "Titre d'exemple"}
        embed, url, title, game = live_alerts.youtube_embed(video, name), live_alerts.youtube_url(video), video[
            "title"], ""
    text = live_alerts.render_message(source["message"], source["platform"], streamer=name, title=title,
                                      game=game, url=url)
    role = guild.get_role(source["ping_role_id"]) if source["ping_role_id"] else None
    return live_alerts.announcement_content(role, text), embed, None, name


TARGETS = {"welcome": _welcome, "goodbye": _goodbye, "birthday": _birthday, "tenure": _tenure, "event": _event,
           "ad": _ad, "suggestion": _suggestion, "ticket_panel": _ticket_panel, "mod_report": _mod_report}


async def send(guild, target: str, actor_id: int) -> dict | None:
    """``{"status": "ok"|"refused"|"failed", "message": …}`` ; ``None`` pour une cible inconnue."""
    kind, _, number = target.partition(":")
    if kind == "stream" and number.isdigit() and int(number) < 2**31:  # identifiant SERIAL
        build, argument = _stream, int(number)
    elif target in TARGETS:
        build, argument = TARGETS[target], None
    else:
        return None
    try:
        channel = await _destination(guild)
        # Valeurs d'exemple : la personne qui a cliqué, ou Hermes si elle n'est pas sur le serveur.
        content, embed, view, *named = await build(guild, guild.get_member(actor_id) or guild.me, argument)
        extra = {"view": view} if view is not None else {}
        await channel.send(f"{PREFIX}\n{content}".strip()[:2000], embed=embed, allowed_mentions=NONE, **extra)
    except Refusal as e:
        return {"status": "refused", "message": str(e)}
    except discord.HTTPException as e:
        logger.warning("Essai « %s » refusé par Discord : %s", target, e)
        return {"status": "failed", "message": "Discord a refusé l'envoi : « Vérifier » le salon d'essai."}
    result = {"status": "ok", "message": f"Essai envoyé dans #{channel.name}."}
    if named:
        result["name"] = named[0]  # nom du streamer, pour le journal : la fiche peut disparaître
    return result
