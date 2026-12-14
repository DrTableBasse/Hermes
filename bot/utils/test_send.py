"""« Envoyer un essai » : le message réel, avec des valeurs d'exemple, dans le salon d'essai du staff.

Garanties : même code de rendu que le message réel ; aucune mention ne peut partir ; préfixe « Essai » ; aucun
composant actif (les boutons et menus sont grisés, sous un ``custom_id`` que rien n'écoute) ; aucune écriture.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord

from utils import (ads, alert_format, birthdays, community_events_views, live_alerts, moderation_report, settings,
                   suggestions, suggestions_views, test_channel)
from utils import logging as logs
from utils.database import db_manager
from utils.startup_message import startup_embed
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


def _avatar(member) -> str:
    return member.display_avatar.url


async def _startup(guild, member, _):
    return "", startup_embed(_avatar(guild.me)), None


async def _confession(guild, member, _):
    from cogs.fun.confess import confession_embed
    return "", confession_embed("Confession d'exemple : je mange mes céréales sans lait."), None


async def _anime(guild, member, _):
    from cogs.utilities.anime import news_embed
    return "", news_embed("Un anime d'exemple annonce sa saison 2", "https://example.com", "1 janvier 2026", None,
                          discord.Color.blurple(), settings.get("anime_thumbnail_url"),
                          settings.get("anime_author_avatar_url")), None


async def _reaction_roles(guild, member, _):
    from cogs.system.reaction_roles import _build_embed
    return "", _build_embed([("🎲", "Jeu d'exemple", None)]), None


async def _bump_reminder(guild, member, _):
    from cogs.system.bump_reminder import reminder_embed
    return "", reminder_embed(), None


async def _bump_log(guild, member, _):
    from cogs.system.bump_tracker import bump_log_embed
    bumps = settings.get_int("bump_channel")
    return "", bump_log_embed(member.mention, f"<#{bumps}>" if bumps else "—", datetime.now(timezone.utc), 12,
                              "12 bumps au total", 5, None, "Message d'exemple"), None


async def _general_log(guild, member, _):
    return "", logs.command_embed(member, "exemple", "#salon-d-exemple"), None


async def _admin_log(guild, member, _):
    return "", logs.admin_action_embed("warn", member, member, "Raison d'exemple"), None


async def _voice_log(guild, member, _):
    return "", logs.voice_embed("voice_join", member.id, "a rejoint un salon d'exemple"), None


async def _message_log(guild, member, _):
    from cogs.moderation.message_logs import deleted_embed
    return "", deleted_embed(member.mention, settings.get_int("test_channel") or 0, _avatar(member), 0,
                             "Message d'exemple supprimé."), None


async def _health_alert(guild, member, _):
    embed = alert_format.build_embed("Alerte d'essai", "Exemple d'alerte de santé : aucune action à faire.",
                                     alert_format.KIND_STYLE["bot_recovered"][0], [("Service", "bot")],
                                     datetime.now(timezone.utc))
    return "", discord.Embed.from_dict(embed), None


async def _game(guild, member, key: str):
    from cogs.fun.game_manager import Game, _COLUMNS, lfg_embed
    row = await db_manager.fetchrow(f"SELECT {_COLUMNS} FROM site_games WHERE key = $1", key)
    if row is None:
        raise Refusal("Ce jeu n'existe plus.")
    if row["archived"] or not row["provisioned"]:
        raise Refusal("Ce jeu est désactivé ou pas encore créé : le vrai ping n'existe pas.")
    game = Game.from_row(row)
    role = guild.get_role(game.role_id or 0)
    if role is None:
        raise Refusal("Le rôle de ce jeu est introuvable : le vrai ping ne partirait pas.")
    return role.mention, lfg_embed(game, member.mention), None, row["name"]


TARGETS = {"welcome": _welcome, "goodbye": _goodbye, "birthday": _birthday, "tenure": _tenure, "event": _event,
           "ad": _ad, "suggestion": _suggestion, "ticket_panel": _ticket_panel, "mod_report": _mod_report,
           "startup": _startup, "confession": _confession, "anime": _anime, "reaction_roles": _reaction_roles,
           "bump_reminder": _bump_reminder, "bump_log": _bump_log, "general_log": _general_log,
           "admin_log": _admin_log, "voice_log": _voice_log, "message_log": _message_log,
           "health_alert": _health_alert}

# Chaque réglage de salon ou de catégorie a ses essais, ou la raison de ne pas en avoir (un test le vérifie).
SETTING_TESTS = {
    "welcome_channel": ("welcome", "goodbye"), "birthday_channel": ("birthday",), "achievements_channel": ("tenure",),
    "suggestion_channel": ("suggestion",), "mod_report_channel": ("mod_report",), "bot_start_channel": ("startup",),
    "confession_channel": ("confession",), "anime_news_channel": ("anime",),
    "reaction_role_channel": ("reaction_roles",), "bump_log_channel": ("bump_log",), "bump_channel": ("bump_reminder",),
    "log_channel": ("general_log",), "admin_log_channel": ("admin_log",), "voice_log_channel": ("voice_log",),
    "message_log_channel": ("message_log",), "alert_channel": ("health_alert",),
}
NOTHING_TO_SEND = {
    "test_channel": "C'est le salon qui reçoit les essais.",
    "gallery_channel": "Hermes y lit les images, il n'y publie rien.",
    "game_forums_category": "Hermes y crée des forums : un essai en créerait de vrais.",
    "ticket_category": "Hermes y crée des salons : le panneau de tickets a son essai.",
}


async def send(guild, target: str, actor_id: int) -> dict | None:
    """``{"status": "ok"|"refused"|"failed", "message": …}`` ; ``None`` pour une cible inconnue."""
    kind, _, number = target.partition(":")
    if kind == "stream" and number.isdigit() and int(number) < 2**31:  # identifiant SERIAL
        build, argument = _stream, int(number)
    elif kind == "game" and number:
        build, argument = _game, number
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
