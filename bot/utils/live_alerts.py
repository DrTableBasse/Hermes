"""Alertes live : un salon Discord est prévenu quand une chaîne Twitch passe en direct ou qu'une chaîne YouTube
publie une vidéo (ou un live).

Twitch : API officielle (clés saisies sur le site : ``utils.live_keys``). Alertes ajoutées et retirées sur le site. YouTube : flux
RSS public de la chaîne, sans clé (un @pseudo demande une clé YouTube, facultative) ; le premier passage note l'existant sans l'annoncer. Chaque diffusion ou vidéo n'est
annoncée qu'une fois (``live_announced``, réservée avant l'envoi et rendue si l'envoi échoue). Seul le rôle choisi pour
la source peut être mentionné.
"""
from __future__ import annotations

import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import aiohttp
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
    data = await twitch_get("users", [("login", login)])
    users = (data or {}).get("data") or []
    return users[0] if users else None


async def youtube_resolve(kind: str, value: str) -> tuple[str, str] | None:
    """``(identifiant UC…, nom)`` d'une chaîne YouTube ; ``None`` si elle n'existe pas."""
    if kind == "id":
        status, body = await _request("GET", "https://www.youtube.com/feeds/videos.xml", params={"channel_id": value})
        if status != 200:
            return None
        title = re.search(r"<title>(.*?)</title>", body)
        return value, (title.group(1) if title else value)
    key = await live_keys.youtube()
    if not key:  # YouTube ne sert pas la page d'une chaîne à un serveur : un @pseudo ne se résout qu'avec une clé
        return None
    status, body = await _request("GET", "https://www.googleapis.com/youtube/v3/channels",
                                  params={"part": "snippet", "forHandle": f"@{value}"}, headers={"X-Goog-Api-Key": key})
    items = json.loads(body).get("items") if status == 200 else None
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


def twitch_embed(stream: dict, display_name: str) -> discord.Embed:
    login = stream["user_login"]
    embed = discord.Embed(title=stream.get("title") or "En direct", url=f"https://twitch.tv/{login}",
                          color=TWITCH_COLOR, description=f"🔴 **{display_name}** est en live sur Twitch !")
    if stream.get("game_name"):
        embed.add_field(name="Jeu", value=stream["game_name"])
    embed.add_field(name="Spectateurs", value=str(stream.get("viewer_count", 0)))
    thumbnail = (stream.get("thumbnail_url") or "").replace("{width}", "1280").replace("{height}", "720")
    if thumbnail.startswith("https://"):
        embed.set_image(url=f"{thumbnail}?t={int(time.time() // 300)}")  # l'aperçu se rafraîchit toutes les 5 min
    return embed


def youtube_embed(video: dict, display_name: str) -> discord.Embed:
    embed = discord.Embed(title=video["title"][:256], url=f"https://www.youtube.com/watch?v={video['id']}",
                          color=YOUTUBE_COLOR, description=f"📺 **{display_name}** a publié une vidéo ou un live sur YouTube.")
    embed.set_image(url=f"https://i.ytimg.com/vi/{video['id']}/hqdefault.jpg")
    return embed


# ── Base ─────────────────────────────────────────────────────────────────────

async def sources(platform: str | None = None) -> list:
    if platform:
        return await db_manager.fetch("SELECT * FROM live_sources WHERE platform = $1 ORDER BY id", platform)
    return await db_manager.fetch("SELECT * FROM live_sources ORDER BY id")


async def add_source(guild_id, platform, external_id, display_name, channel_id, role_id, user_id):
    return await db_manager.fetchval(
        "INSERT INTO live_sources (guild_id, platform, external_id, display_name, discord_channel_id, ping_role_id, "
        "created_by) VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING RETURNING id",
        guild_id, platform, external_id, display_name, channel_id, role_id, user_id)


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

async def add_alert(guild, platform: str, raw: str, channel_id: int, role_id: int | None, user_id: int) -> dict:
    """``{"status": "ok", "id", "name"}`` ou le motif du refus."""
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return {"status": "bad_channel"}
    rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.send_messages and rights.embed_links):
        return {"status": "bad_channel"}
    role = guild.get_role(role_id) if role_id else None
    if role_id and (role is None or role.is_default() or role.permissions.administrator):
        return {"status": "bad_role"}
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
    source_id = await add_source(guild.id, platform, external_id, name, channel_id, role_id, user_id)
    if source_id is None:
        return {"status": "duplicate"}
    return {"status": "ok", "id": source_id, "name": name}


async def listing() -> list[dict]:
    """Alertes en place ; les identifiants Discord en texte (trop grands pour un nombre JavaScript)."""
    return [{"id": r["id"], "platform": r["platform"], "name": r["display_name"],
             "channel_id": str(r["discord_channel_id"]),
             "role_id": str(r["ping_role_id"]) if r["ping_role_id"] else None} for r in await sources()]


# ── Passages ─────────────────────────────────────────────────────────────────

async def _send(guild, source, embed: discord.Embed, item_id: str) -> None:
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
        await channel.send(content=role.mention if role else None, embed=embed,
                           allowed_mentions=discord.AllowedMentions(roles=[role] if role else False, users=False,
                                                                    everyone=False))
    except discord.HTTPException as e:
        await release(source["id"], item_id)
        logger.warning("Alerte live %s non envoyée : %s", source["id"], e)


async def check_twitch(guild) -> None:
    rows = await sources("twitch")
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
                await _send(guild, source, twitch_embed(stream, source["display_name"]), stream["id"])


async def check_youtube(guild, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    feeds: dict[str, list[dict] | None] = {}
    for source in await sources("youtube"):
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
                await _send(guild, source, youtube_embed(video, source["display_name"]), video["id"])
