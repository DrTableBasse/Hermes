"""Alertes live : un salon Discord est prévenu quand une chaîne Twitch passe en direct ou qu'une chaîne YouTube
publie une vidéo (ou un live).

Twitch : API officielle (clés saisies sur le site : ``utils.live_keys``). Fiches de streamers réglées sur le site
(droit ``streamers.manage``) : salon, rôle, message dédié, pause. YouTube : flux
RSS public de la chaîne, sans clé (un @pseudo demande une clé YouTube, facultative) ; le premier passage note l'existant sans l'annoncer. Chaque diffusion ou vidéo n'est
annoncée qu'une fois (``live_announced``, réservée avant l'envoi et rendue si l'envoi échoue). Seul le rôle choisi pour
la source peut être mentionné.
"""
from __future__ import annotations

import html
import asyncio
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import aiohttp
import asyncpg
import discord

from utils import live_keys
from utils.database import db_manager

logger = logging.getLogger(__name__)

PLATFORMS = ("twitch", "youtube")
TWITCH_COLOR, YOUTUBE_COLOR = 0x9146FF, 0xFF0000
MAX_BODY = 1_000_000
RECENT = timedelta(hours=24)  # une vidéo plus ancienne n'est jamais annoncée
_TWITCH_LOGIN = re.compile(r"^[a-z0-9_]{3,25}$")
_YT_ID = re.compile(r"^UC[\w-]{22}$")
_YT_HANDLE = re.compile(r"^@?([\w.\-]{3,30})$")
_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
MAX_MESSAGE = 1000
DEFAULT_MESSAGES = {
    "twitch": "🔴 **{streamer}** est en live sur Twitch !",
    "youtube": "📺 **{streamer}** a publié une vidéo ou un live sur YouTube.",
}


class PlatformDown(Exception):
    """La plateforme n'a pas répondu (panne, jeton refusé) : rien ne permet de dire que la chaîne n'existe pas."""


# ── Saisie ───────────────────────────────────────────────────────────────────

def parse_twitch(raw: str) -> str | None:
    """Login Twitch d'un login ou d'une adresse twitch.tv ; ``None`` si illisible."""
    value = raw.strip().lower().rstrip("/")
    match = re.match(r"^(?:https?://)?(?:www\.)?twitch\.tv/([a-z0-9_]+)$", value)
    value = match.group(1) if match else value
    return value if _TWITCH_LOGIN.match(value) else None


def parse_youtube(raw: str) -> tuple[str, str] | None:
    """``("id", UC…)`` ou ``("handle", nom)`` d'un identifiant, d'un @pseudo ou d'une adresse youtube.com."""
    value = raw.strip().rstrip("/")
    match = re.match(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/(channel/[\w-]+|@[\w.\-]+)$", value)
    value = match.group(1) if match else value
    if value.startswith("channel/"):
        value = value[len("channel/"):]
    if _YT_ID.match(value):
        return "id", value
    handle = _YT_HANDLE.match(value) if value.startswith("@") else None
    return ("handle", handle.group(1)) if handle else None


# ── Réseau ───────────────────────────────────────────────────────────────────

async def _request(method: str, url: str, **kwargs) -> tuple[int, str]:
    """Requête courte, corps plafonné ; ne lève pas pour une panne réseau (statut 0)."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.request(method, url, **kwargs) as response:
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):  # read(n) ne rend que ce qui est arrivé
                    body += chunk
                    if len(body) > MAX_BODY:  # un octet de trop au plus un bloc : le lecteur de flux le refuse
                        break
                return response.status, body.decode("utf-8", "replace")
    except (aiohttp.ClientError, TimeoutError) as e:
        logger.warning("Alertes live : %s %s impossible : %s", method, url.split("?")[0], e)
        return 0, ""


_token = {"value": None, "expires": 0.0}


async def twitch_configured() -> bool:
    return await live_keys.twitch() is not None


def forget_token() -> None:
    _token.update(value=None, expires=0.0)


async def _twitch_token(credentials: tuple[str, str], force: bool = False) -> str | None:
    if not force and _token["value"] and time.time() < _token["expires"] - 60:
        return _token["value"]
    status, body = await _request("POST", "https://id.twitch.tv/oauth2/token", data={
        "client_id": credentials[0], "client_secret": credentials[1], "grant_type": "client_credentials"})
    if status != 200:
        logger.warning("Twitch : jeton refusé (HTTP %s)", status)
        return None
    data = json.loads(body)
    _token.update(value=data["access_token"], expires=time.time() + int(data.get("expires_in", 3600)))
    return _token["value"]


async def twitch_get(path: str, params: list[tuple[str, str]]) -> dict | None:
    credentials = await live_keys.twitch()
    if credentials is None:
        return None
    for attempt in (0, 1):
        token = await _twitch_token(credentials, force=attempt == 1)
        if token is None:
            return None
        status, body = await _request("GET", f"https://api.twitch.tv/helix/{path}", params=params, headers={
            "Authorization": f"Bearer {token}", "Client-Id": credentials[0]})
        if status == 401 and attempt == 0:
            continue  # jeton expiré : un seul renouvellement
        return json.loads(body) if status == 200 else None
    return None


async def twitch_user(login: str) -> dict | None:
    """Compte Twitch ; ``None`` s'il n'existe pas ; ``PlatformDown`` si Twitch n'a pas répondu."""
    data = await twitch_get("users", [("login", login)])
    if data is None:
        raise PlatformDown
    users = data.get("data") or []
    return users[0] if users else None


def _https(url: str | None) -> str | None:
    return url if (url or "").startswith("https://") else None


async def search_twitch(raw: str) -> dict:
    """``{"status": "ok" | "no_keys" | "unreachable", "results": [...]}``, le pseudo exact en tête."""
    if not await twitch_configured():
        return {"status": "no_keys", "results": []}
    query = re.sub(r"^(?:https?://)?(?:www\.)?twitch\.tv/", "", raw.strip().lower()).rstrip("/")
    if len(query) < 2:
        return {"status": "ok", "results": []}
    data = await twitch_get("search/channels", [("query", query), ("first", "8")])
    if data is None:
        return {"status": "unreachable", "results": []}
    results = [{"login": c["broadcaster_login"], "name": c["display_name"],
                "avatar": _https(c.get("thumbnail_url")), "live": bool(c.get("is_live"))}
               for c in data.get("data") or []]
    results.sort(key=lambda r: r["login"] != query)  # tri stable : l'ordre de Twitch est gardé ensuite
    return {"status": "ok", "results": results}


_avatars: dict[str, tuple[float, str | None]] = {}  # login → (échéance, adresse du logo)
_AVATAR_TTL = 3600
_AVATAR_WAIT = 0.8  # web-api lit la liste avec un délai court : les logos ne la retardent jamais


async def twitch_avatars(logins: list[str]) -> dict[str, str | None]:
    """Logos des chaînes suivies, gardés 1 h ; Twitch muet ou sans clés : aucun logo, jamais d'erreur."""
    now = time.time()
    missing = [x for x in dict.fromkeys(logins) if _avatars.get(x, (0, None))[0] <= now]
    for start in range(0, len(missing), 100):
        batch = missing[start:start + 100]
        try:
            data = await asyncio.wait_for(twitch_get("users", [("login", x) for x in batch]), _AVATAR_WAIT)
        except TimeoutError:
            data = None
        if data is None:
            break
        found = {u["login"].lower(): _https(u.get("profile_image_url")) for u in data.get("data") or []}
        _avatars.update({x: (now + _AVATAR_TTL, found.get(x)) for x in batch})
    return {x: _avatars.get(x, (0, None))[1] for x in logins}


async def youtube_resolve(kind: str, value: str) -> tuple[str, str] | None:
    """``(identifiant UC…, nom)`` d'une chaîne YouTube ; ``None`` si elle n'existe pas (404, ou aucune chaîne pour ce
    @pseudo) ; ``PlatformDown`` pour toute autre réponse (panne, quota, refus) : jamais prise pour une chaîne absente."""
    if kind == "id":
        status, body = await _request("GET", "https://www.youtube.com/feeds/videos.xml", params={"channel_id": value})
        if status in (400, 404):
            return None
        if status != 200:
            raise PlatformDown
        title = re.search(r"<title>(.*?)</title>", body)
        return value, (html.unescape(title.group(1)) if title else value)
    key = await live_keys.youtube()
    if not key:  # YouTube ne sert pas la page d'une chaîne à un serveur : un @pseudo ne se résout qu'avec une clé
        return None
    status, body = await _request("GET", "https://www.googleapis.com/youtube/v3/channels",
                                  params={"part": "snippet", "forHandle": f"@{value}"}, headers={"X-Goog-Api-Key": key})
    if status != 200:
        raise PlatformDown
    items = json.loads(body).get("items")
    return (items[0]["id"], items[0]["snippet"]["title"]) if items else None


# ── Lecture des flux ─────────────────────────────────────────────────────────

def parse_youtube_feed(xml_text: str) -> list[dict] | None:
    """Vidéos d'un flux de chaîne (plus récente d'abord) : ``id``, ``title``, ``published``, ``author``.

    ``None`` si le flux est illisible (panne, page d'erreur) : jamais confondu avec une chaîne sans vidéo."""
    if len(xml_text) > MAX_BODY:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    author = root.findtext("a:author/a:name", default="", namespaces=_NS)
    items = []
    for entry in root.findall("a:entry", _NS):
        video_id = entry.findtext("yt:videoId", default="", namespaces=_NS)
        published = entry.findtext("a:published", default="", namespaces=_NS)
        try:
            when = datetime.fromisoformat(published.replace("Z", "+00:00"))
        except ValueError:
            continue
        if video_id:
            items.append({"id": video_id, "title": entry.findtext("a:title", default="", namespaces=_NS),
                          "published": when, "author": author})
    return sorted(items, key=lambda i: i["published"], reverse=True)


def render_message(template: str | None, platform: str, *, streamer: str, title: str = "", game: str = "",
                   url: str = "") -> str:
    """Message d'annonce : modèle de la fiche (ou celui par défaut) avec ses variables remplacées.

    Remplacement littéral (jamais ``str.format``) : une accolade inconnue reste telle quelle. Les textes venus de la
    plateforme sont échappés (un pseudo ``a_b_c`` ne passe pas en italique) ; le lien est entre chevrons pour que
    Discord n'ajoute pas un second aperçu sous celui de l'embed."""
    text = (template or "").strip() or DEFAULT_MESSAGES[platform]
    values = {"{streamer}": discord.utils.escape_markdown(streamer), "{titre}": discord.utils.escape_markdown(title),
              "{jeu}": discord.utils.escape_markdown(game), "{lien}": f"<{url}>" if url else ""}
    pattern = re.compile("|".join(re.escape(k) for k in values))
    return pattern.sub(lambda m: values[m.group(0)], text)


def twitch_url(stream: dict) -> str:
    return f"https://twitch.tv/{stream['user_login']}"


def youtube_url(video: dict) -> str:
    return f"https://www.youtube.com/watch?v={video['id']}"


def twitch_embed(stream: dict, display_name: str) -> discord.Embed:
    embed = discord.Embed(title=stream.get("title") or "En direct", url=twitch_url(stream), color=TWITCH_COLOR)
    embed.set_author(name=display_name)
    if stream.get("game_name"):
        embed.add_field(name="Jeu", value=stream["game_name"])
    embed.add_field(name="Spectateurs", value=str(stream.get("viewer_count", 0)))
    thumbnail = (stream.get("thumbnail_url") or "").replace("{width}", "1280").replace("{height}", "720")
    if thumbnail.startswith("https://"):
        embed.set_image(url=f"{thumbnail}?t={int(time.time() // 300)}")  # l'aperçu se rafraîchit toutes les 5 min
    return embed


def youtube_embed(video: dict, display_name: str) -> discord.Embed:
    embed = discord.Embed(title=video["title"][:256], url=youtube_url(video), color=YOUTUBE_COLOR)
    embed.set_author(name=display_name)
    embed.set_image(url=f"https://i.ytimg.com/vi/{video['id']}/hqdefault.jpg")
    return embed


# ── Base ─────────────────────────────────────────────────────────────────────

async def sources(platform: str | None = None) -> list:
    if platform:
        return await db_manager.fetch("SELECT * FROM live_sources WHERE platform = $1 ORDER BY id", platform)
    return await db_manager.fetch("SELECT * FROM live_sources ORDER BY id")


async def add_source(guild_id, platform, external_id, display_name, channel_id, role_id, user_id, message=None):
    return await db_manager.fetchval(
        "INSERT INTO live_sources (guild_id, platform, external_id, display_name, discord_channel_id, ping_role_id, "
        "created_by, message) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT DO NOTHING RETURNING id",
        guild_id, platform, external_id, display_name, channel_id, role_id, user_id, message)


async def update_source(source_id, channel_id, role_id, message, enabled, user_id) -> str:
    """``ok``, ``not_found`` ou ``duplicate`` (le salon suit déjà cette chaîne)."""
    try:
        done = await db_manager.fetchval(
            "UPDATE live_sources SET discord_channel_id = $2, ping_role_id = $3, message = $4, enabled = $5, "
            "updated_by = $6, updated_at = now() WHERE id = $1 RETURNING TRUE",
            source_id, channel_id, role_id, message, enabled, user_id)
    except asyncpg.UniqueViolationError:
        return "duplicate"
    return "ok" if done else "not_found"


async def remove_source(source_id: int) -> bool:
    return await db_manager.fetchval("DELETE FROM live_sources WHERE id = $1 RETURNING TRUE", source_id) is True


async def claim(source_id: int, item_id: str) -> bool:
    return await db_manager.fetchval(
        "INSERT INTO live_announced (source_id, item_id) VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING TRUE",
        source_id, item_id) is True


async def release(source_id: int, item_id: str) -> None:
    await db_manager.execute("DELETE FROM live_announced WHERE source_id = $1 AND item_id = $2", source_id, item_id)


async def mark_seeded(source_id: int) -> None:
    await db_manager.execute("UPDATE live_sources SET seeded = TRUE WHERE id = $1", source_id)


async def purge_old() -> None:
    await db_manager.execute("DELETE FROM live_announced WHERE announced_at < now() - INTERVAL '90 days'")


# ── Réglage depuis le site ───────────────────────────────────────────────────

def _target_refusal(guild, channel_id: int, role_id: int | None) -> str | None:
    """Motif de refus du salon ou du rôle d'une fiche ; ``None`` s'ils conviennent."""
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return "bad_channel"
    rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.send_messages and rights.embed_links):
        return "bad_channel"
    role = guild.get_role(role_id) if role_id else None
    if role_id and (role is None or role.is_default() or role.permissions.administrator):
        return "bad_role"
    return None


def clean_message(message: str | None) -> str | None:
    """Message tel qu'il est gardé : ``None`` pour le message par défaut."""
    return (message or "").strip() or None


async def add_alert(guild, platform: str, raw: str, channel_id: int, role_id: int | None, user_id: int,
                    message: str | None = None) -> dict:
    """``{"status": "ok", "id", "name"}`` ou le motif du refus."""
    message = clean_message(message)
    if message and len(message) > MAX_MESSAGE:
        return {"status": "bad_message"}
    refusal = _target_refusal(guild, channel_id, role_id)
    if refusal:
        return {"status": refusal}
    try:
        if platform == "twitch":
            if not await twitch_configured():
                return {"status": "no_keys"}
            login = parse_twitch(raw)
            user = await twitch_user(login) if login else None
            if user is None:
                return {"status": "not_found"}
            external_id, name = user["login"].lower(), user["display_name"]
        elif platform == "youtube":
            parsed = parse_youtube(raw)
            if parsed and parsed[0] == "handle" and await live_keys.youtube() is None:
                return {"status": "handle_needs_key"}
            found = await youtube_resolve(*parsed) if parsed else None
            if found is None:
                return {"status": "not_found"}
            external_id, name = found
        else:
            return {"status": "not_found"}
    except PlatformDown:
        return {"status": "unreachable"}
    source_id = await add_source(guild.id, platform, external_id, name, channel_id, role_id, user_id, message)
    if source_id is None:
        return {"status": "duplicate"}
    return {"status": "ok", "id": source_id, "name": name}


async def update_alert(guild, source_id: int, channel_id: int, role_id: int | None, message: str | None,
                       enabled: bool, user_id: int) -> dict:
    """Modifie une fiche (corps complet : salon, rôle, message, pause). La chaîne suivie ne change pas."""
    message = clean_message(message)
    if message and len(message) > MAX_MESSAGE:
        return {"status": "bad_message"}
    refusal = _target_refusal(guild, channel_id, role_id)
    if refusal:
        return {"status": refusal}
    return {"status": await update_source(source_id, channel_id, role_id, message, enabled, user_id)}


async def listing() -> list[dict]:
    """Fiches en place ; les identifiants Discord en texte (trop grands pour un nombre JavaScript)."""
    rows = await sources()
    avatars = await twitch_avatars([r["external_id"] for r in rows if r["platform"] == "twitch"])
    return [{"id": r["id"], "platform": r["platform"], "name": r["display_name"],
             "avatar": avatars.get(r["external_id"]) if r["platform"] == "twitch" else None,
             "channel_id": str(r["discord_channel_id"]),
             "role_id": str(r["ping_role_id"]) if r["ping_role_id"] else None,
             "message": r["message"], "enabled": r["enabled"]} for r in rows]


# ── Passages ─────────────────────────────────────────────────────────────────

def announcement_content(role, text: str) -> str:
    return (f"{role.mention} {text}" if role else text)[:2000]


async def _send(guild, source, embed: discord.Embed, item_id: str, text: str) -> None:
    """Annonce une seule fois : réservée avant l'envoi, rendue si Discord refuse (nouvel essai au passage suivant)."""
    if not await claim(source["id"], item_id):
        return
    channel = guild.get_channel(source["discord_channel_id"])
    if channel is None:
        await release(source["id"], item_id)
        logger.warning("Alerte live %s : salon %s introuvable", source["id"], source["discord_channel_id"])
        return
    role = guild.get_role(source["ping_role_id"]) if source["ping_role_id"] else None
    try:
        await channel.send(content=announcement_content(role, text), embed=embed,
                           allowed_mentions=discord.AllowedMentions(roles=[role] if role else False, users=False,
                                                                    everyone=False))
    except discord.HTTPException as e:
        await release(source["id"], item_id)
        logger.warning("Alerte live %s non envoyée : %s", source["id"], e)


async def check_twitch(guild) -> None:
    rows = [r for r in await sources("twitch") if r["enabled"]]  # une fiche en pause n'est pas annoncée
    if not rows or not await twitch_configured():
        return
    by_login = {r["external_id"]: [] for r in rows}
    for r in rows:
        by_login[r["external_id"]].append(r)
    logins = list(by_login)
    for start in range(0, len(logins), 100):
        data = await twitch_get("streams", [("user_login", login) for login in logins[start:start + 100]])
        if data is None:
            continue  # panne ou jeton refusé : on réessaie au passage suivant
        for stream in data.get("data", []):
            if stream.get("type") != "live":
                continue
            for source in by_login.get(stream["user_login"].lower(), []):
                text = render_message(source["message"], "twitch", streamer=source["display_name"],
                                      title=stream.get("title") or "", game=stream.get("game_name") or "",
                                      url=twitch_url(stream))
                await _send(guild, source, twitch_embed(stream, source["display_name"]), stream["id"], text)


async def check_youtube(guild, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    feeds: dict[str, list[dict] | None] = {}
    for source in [r for r in await sources("youtube") if r["enabled"]]:  # une fiche en pause n'est pas annoncée
        channel_id = source["external_id"]
        if channel_id not in feeds:
            status, body = await _request("GET", "https://www.youtube.com/feeds/videos.xml",
                                          params={"channel_id": channel_id})
            feeds[channel_id] = parse_youtube_feed(body) if status == 200 else None
            if status == 200 and feeds[channel_id] is None:
                logger.warning("YouTube : flux illisible pour %s (début : %r)", channel_id, body[:80])
        videos = feeds[channel_id]
        if videos is None:
            continue
        if not source["seeded"]:  # premier passage : l'existant est noté, jamais annoncé
            if not videos:
                continue  # flux vide : rien à noter, on attend un flux qui contient les vidéos existantes
            for video in videos:
                await claim(source["id"], video["id"])
            await mark_seeded(source["id"])
            continue
        for video in reversed(videos):  # de la plus ancienne à la plus récente
            if now - video["published"] <= RECENT:
                text = render_message(source["message"], "youtube", streamer=source["display_name"],
                                      title=video["title"], url=youtube_url(video))
                await _send(guild, source, youtube_embed(video, source["display_name"]), video["id"], text)
