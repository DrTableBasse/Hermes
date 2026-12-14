"""« Vérifier » : un réglage fait-il ce qu'on attend de lui ? Rien n'est envoyé ni écrit.

Cibles : ``setting:<clé>``, ``keys:twitch``, ``keys:youtube`` et les salons ou rôles réglés hors du registre
(``EXTRA``). Les droits demandés par salon viennent de ce que fait le code ; un nouveau réglage s'ajoute ici
(un test le vérifie). La valeur est relue en base : jamais ``settings.configured_channel``, qui créerait un salon.
"""
from __future__ import annotations

import json
import re

import discord

from utils import live_alerts, live_keys, public_http, settings, test_channel
from utils.automod_rules import AutomodConfig
from utils.database import db_manager
from utils.permission_catalog import FAMILIES
from utils.role_ref import role_ref
from utils.settings_registry import SETTINGS
from utils.shop import POWERS

TEXT = ("view_channel", "send_messages")
EMBED = TEXT + ("embed_links",)
THREADS = EMBED + ("read_message_history", "create_public_threads", "send_messages_in_threads", "manage_threads")

# Une surcharge ne peut porter que des droits qu'Hermes a lui-même : on exige ceux que le code y pose.
TICKETS = EMBED + ("attach_files", "read_message_history", "manage_messages", "manage_channels", "manage_roles")
FORUMS = TICKETS + ("send_messages_in_threads", "create_public_threads", "manage_threads", "add_reactions")
VOICE = ("view_channel", "connect", "speak", "send_messages", "manage_channels", "manage_roles")

# Réglage -> (genre de salon, droits d'Hermes, conséquence quand rien n'est réglé).
CHANNELS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "welcome_channel": ("text", EMBED, "les arrivées et les départs ne sont pas annoncés"),
    "bot_start_channel": ("text", EMBED, "le message de démarrage n'est pas envoyé"),
    "achievements_channel": ("text", TEXT, "les paliers d'ancienneté ne sont pas fêtés"),
    "confession_channel": ("text", EMBED, "/confess refuse"),
    "anime_news_channel": ("text", EMBED, "les actualités anime ne sont pas publiées"),
    "reaction_role_channel": ("text", EMBED + ("add_reactions", "read_message_history"),
                              "le message des rôles à réaction n'est pas posé"),
    "gallery_channel": ("text", ("view_channel", "read_message_history"), "la galerie ne reçoit rien"),
    "birthday_channel": ("text", TEXT + ("read_message_history",), "les anniversaires ne sont pas annoncés"),
    "suggestion_channel": ("text", THREADS, "/suggerer refuse"),
    "game_forums_category": ("category", FORUMS, "les forums de jeux sont créés hors catégorie"),
    "ticket_category": ("category", TICKETS, "aucun ticket ne peut s'ouvrir"),
    "log_channel": ("text", EMBED, "le journal général n'est pas écrit"),
    "voice_log_channel": ("text", EMBED, "le journal général prend le relais"),
    "message_log_channel": ("text", EMBED + ("attach_files",), "les messages modifiés ou supprimés ne sont pas notés"),
    "admin_log_channel": ("text", EMBED, "le journal général prend le relais"),
    "alert_channel": ("text", EMBED + ("attach_files",), "le journal d'administration reçoit les alertes"),
    "mod_report_channel": ("text", EMBED, "le rapport part dans le journal de l'automod"),
    "bump_channel": ("text", ("view_channel", "read_message_history"), "les bumps ne sont pas comptés"),
    "bump_log_channel": ("text", EMBED, "les bumps ne sont pas journalisés"),
    test_channel.KEY: ("text", test_channel.SEND_PERMS, "aucun message d'essai ne peut partir"),
}
_GAME_KEY = re.compile(r"[a-z0-9_-]{1,64}")
ROLES = ("admin_role", "mod_role")  # Hermes ne les donne pas : seule leur existence compte
URLS = ("invite_url", "anime_thumbnail_url", "anime_author_avatar_url")
SPECIAL = ("ticket_panel_channel", "birthday_role", "staff_roles")
EXTRA = ("events:announce", "events:category", "ads:channel", "voice:category",
         "automod:log", "automod:mute", "tickets:panel")

LABELS = dict(pair for _, perms in FAMILIES for pair in perms)
# Dans un salon ou une catégorie, Discord nomme ces droits autrement que sur le serveur.
LABELS.update(view_channel="Voir le salon", manage_roles="Gérer les permissions", manage_channels="Gérer le salon")

_INVITE = re.compile(r"^https?://(?:www\.)?(?:discord\.gg|discord(?:app)?\.com/invite)/[A-Za-z0-9-]+/?$")


def result(problems=(), notes=()) -> dict:
    return {"status": "problems" if problems else "ok", "problems": list(problems), "notes": list(notes)}


def unreachable() -> dict:
    return {"status": "unreachable", "problems": [], "notes": []}


# ── Salons et rôles ──────────────────────────────────────────────────────────

def channel_problems(guild, channel_id, kind: str, perms) -> list[str]:
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        return ["Introuvable sur Discord (supprimé ?) : choisis-en un autre."]
    expected = discord.CategoryChannel if kind == "category" else discord.TextChannel
    if not isinstance(channel, expected):
        return [f"« {channel.name} » n'est pas {'une catégorie' if kind == 'category' else 'un salon textuel'}."]
    have = channel.permissions_for(guild.me)
    # Sans « Voir le salon », Discord refuse tout le reste : un seul problème à corriger.
    wanted = ("view_channel",) if not have.view_channel else perms
    missing = [LABELS.get(p, p) for p in wanted if not getattr(have, p)]
    if not missing:
        return []
    where = f"« {channel.name} »" if kind == "category" else f"#{channel.name}"
    return [f"Il manque à Hermes dans {where} : {', '.join(missing)}. "
            "Ajoute ces droits au rôle d'Hermes dans les permissions du salon."]


def given_role_problems(guild, role: discord.Role) -> list[str]:
    """Pourquoi Hermes ne peut pas (ou ne doit pas) donner ce rôle."""
    problems = []
    if not guild.me.guild_permissions.manage_roles:
        problems.append("Hermes n'a pas « Gérer les rôles » sur le serveur.")
    if role.is_default():
        return problems + ["@everyone ne se donne pas : choisis un autre rôle."]
    if role.managed:
        problems.append("Ce rôle est géré par Discord ou une intégration : personne ne peut le donner.")
    if role >= guild.me.top_role:
        problems.append("Ce rôle n'est pas sous celui d'Hermes : remonte le rôle d'Hermes dans la liste.")
    if any(getattr(role.permissions, p, False) for p in POWERS):
        problems.append("Ce rôle donne des pouvoirs de modération ou d'administration : Hermes ne le donnera pas.")
    return problems


async def _stored(key: str) -> str | None:
    return await db_manager.fetchval("SELECT value FROM bot_settings WHERE key = $1", key)


async def _panel_channel(guild) -> int | None:
    return await db_manager.fetchval(
        "SELECT channel_id FROM ticket_panels WHERE guild_id = $1 ORDER BY id LIMIT 1", guild.id)


async def _channel_setting(guild, key: str) -> dict:
    kind, perms, consequence = CHANNELS[key]
    value = await _stored(key) or SETTINGS[key].default
    if key == "ticket_category" and not value:
        from cogs.system.ticket_manager import DEFAULT_TICKET_CATEGORY_ID
        value = str(DEFAULT_TICKET_CATEGORY_ID)
    if not value or not str(value).isdigit():
        return result([f"Rien n'est réglé : {consequence}."])
    problems = channel_problems(guild, value, kind, perms)
    notes: list[str] = []
    channel = guild.get_channel(int(value))
    if key == test_channel.KEY and channel is not None:
        seen, notes = test_channel.visibility(guild, channel)
        problems += seen
    return result(problems, notes)


async def _panel_setting(guild) -> dict:
    value = await _stored("ticket_panel_channel")
    if not value:
        return result(["Rien n'est réglé : le site n'a pas de lien vers le panneau."])
    if not value.isdigit() or guild.get_channel(int(value)) is None:
        return result(["Introuvable sur Discord (supprimé ?) : choisis-en un autre."])
    real = await _panel_channel(guild)
    if real is None:
        return result(["Le panneau n'a jamais été publié : le lien du site mène à un salon sans panneau "
                       "(/ticket panneau sur Discord)."])
    if real != int(value):
        channel = guild.get_channel(real)
        return result([f"Le panneau est en réalité dans #{channel.name if channel else real} : "
                       "ce réglage ne sert qu'au lien du site, fais-le pointer sur ce salon."])
    return result()


async def _role_setting(guild, key: str) -> dict:
    ref = role_ref(await _stored(key), SETTINGS[key].default)
    if ref is None:
        return result(["Rien n'est réglé : aucun rôle n'a ces droits."])
    kind, target = ref
    role = guild.get_role(target) if kind == "id" else discord.utils.get(guild.roles, name=target)
    if role is None:
        return result(["Ce rôle n'existe pas sur le serveur : choisis-en un autre."])
    return result(notes=[f"Rôle @{role.name} trouvé."])


async def _birthday_role(guild) -> dict:
    value = await _stored("birthday_role")
    role = guild.get_role(int(value)) if value and value.isdigit() else None
    if role is None:
        if not guild.me.guild_permissions.manage_roles:
            return result(["Aucun rôle utilisable, et Hermes n'a pas « Gérer les rôles » pour en créer un."])
        return result(notes=["Aucun rôle réglé ou rôle disparu : Hermes en créera un au prochain anniversaire."])
    return result(given_role_problems(guild, role))


async def _staff_roles(guild) -> dict:
    ids = [p.strip() for p in (await _stored("staff_roles") or "").split(",") if p.strip()]
    if not ids:
        return result(["Aucun rôle du staff n'est réglé."])
    missing = [i for i in ids if not i.isdigit() or guild.get_role(int(i)) is None]
    return result([f"Rôle introuvable sur Discord : {i}." for i in missing])


# ── Adresses ─────────────────────────────────────────────────────────────────

async def _invite(bot, guild, url: str) -> dict:
    if not _INVITE.match(url):
        return result(["Ce n'est pas une adresse d'invitation Discord (https://discord.gg/…)."])
    try:
        invite = await bot.fetch_invite(url.replace("://www.", "://"))  # discord.py ignore le « www. »
    except discord.NotFound:
        return result(["Discord ne reconnaît pas ce lien (expiré ou supprimé) : crée une invitation sans expiration."])
    except discord.HTTPException:
        return unreachable()
    if invite.guild is None or invite.guild.id != guild.id:
        return result(["Ce lien mène à un autre serveur."])
    if invite.expires_at is not None:
        return result([f"Ce lien expire le {invite.expires_at:%d/%m/%Y} : crée une invitation sans expiration."])
    return result()


async def _image(url: str) -> dict:
    try:
        status, kind = await public_http.content_type(url)
    except public_http.Refused:
        return result(["Cette adresse est interne au réseau : elle n'est pas contactée."])
    except public_http.Unreachable:
        return result(["L'adresse ne répond pas."])
    if status != 200:
        return result([f"L'adresse répond par une erreur ({status})."])
    if not kind.lower().startswith("image/"):
        return result(["L'adresse ne renvoie pas une image."])
    return result()


async def _url_setting(bot, guild, key: str) -> dict:
    url = await _stored(key)
    if not url:
        return result(["Rien n'est réglé."])
    return await _invite(bot, guild, url) if key == "invite_url" else await _image(url)


# ── Hors registre ────────────────────────────────────────────────────────────

async def _extra(guild, target: str) -> dict:
    if target in ("events:announce", "events:category"):
        column = "announce_channel_id" if target.endswith("announce") else "category_id"
        value = await db_manager.fetchval(f"SELECT {column} FROM community_event_config")
        if not value:
            return result(["Rien n'est réglé : aucun événement ne peut être créé."])
        if column == "category_id":
            return result(channel_problems(guild, value, "category", VOICE))
        return result(channel_problems(guild, value, "text", THREADS))
    if target == "ads:channel":
        value = await db_manager.fetchval("SELECT channel_id FROM ad_config")
        if not value:
            return result(["Rien n'est réglé : les publicités sont fermées."])
        return result(channel_problems(guild, value, "text", EMBED + ("read_message_history",)))
    if target == "voice:category":
        value = await db_manager.fetchval("SELECT category_id FROM voice_room_config")
        if not value:
            return result(["Rien n'est réglé : aucun salon vocal ne se loue."])
        # « Déplacer des membres » : le bouton « Expulser » du locataire.
        return result(channel_problems(guild, value, "category", VOICE + ("embed_links", "move_members")))
    if target == "tickets:panel":
        value = await _panel_channel(guild)
        if not value:
            return result(["Le panneau n'a jamais été publié : /ticket panneau sur Discord."])
        return result(channel_problems(guild, value, "text", EMBED + ("read_message_history",)))
    row = await db_manager.fetchrow("SELECT * FROM automod_config WHERE guild_id = $1", guild.id)
    config = AutomodConfig.from_row(row)
    if target == "automod:log":
        if not config.log_channel_id:
            return result(["Rien n'est réglé : ni journal automod, ni signalement des nouveaux comptes."])
        return result(channel_problems(guild, config.log_channel_id, "text", EMBED))
    role = guild.get_role(config.mute_role_id or 0)
    if role is None:
        return result(["Le rôle mute est introuvable : au seuil, personne n'est rendu muet."])
    problems = given_role_problems(guild, role)
    if not guild.me.guild_permissions.mute_members:
        problems.append("Hermes n'a pas « Rendre muet des membres » : au seuil, le micro n'est pas coupé.")
    notes = ["Les salons où ce rôle reste sans effet se listent avec « Auditer les salons »."]
    if row is None or not row["mute_role_id"]:
        notes.append(f"Aucun rôle choisi : Hermes utilise le rôle mute par défaut, @{role.name}.")
    return result(problems, notes)


# ── Clés des plateformes ─────────────────────────────────────────────────────

async def _twitch_keys() -> dict:
    credentials = await live_keys.twitch()
    if credentials is None:
        return result(["Aucune clé Twitch enregistrée (ou illisible) : saisis-la de nouveau."])
    status, _ = await live_alerts._request("POST", "https://id.twitch.tv/oauth2/token", data={
        "client_id": credentials[0], "client_secret": credentials[1], "grant_type": "client_credentials"})
    verdict = live_keys._verdict(status)
    if verdict == "unreachable":
        return unreachable()
    return result() if verdict == "ok" else result(
        ["Twitch refuse ces clés : régénère le secret sur dev.twitch.tv et saisis-le de nouveau."])


def youtube_problem(body: str) -> str:
    """Ce que Google reproche à la clé, d'après sa réponse (jamais recopiée : elle peut citer l'adresse)."""
    try:
        reasons = json.dumps(json.loads(body))
    except ValueError:
        reasons = body
    if "API_KEY_IP_ADDRESS_BLOCKED" in reasons or "ipRefererBlocked" in reasons:
        return ("La clé est limitée à une autre adresse que celle du serveur : mets à jour la restriction "
                "dans Google Cloud (la box a peut-être changé d'adresse).")
    if "quotaExceeded" in reasons:
        return "La clé est bonne mais son quota du jour est épuisé : réessaie demain."
    if "SERVICE_DISABLED" in reasons or "accessNotConfigured" in reasons:
        return "L'API « YouTube Data v3 » n'est pas activée pour cette clé dans Google Cloud."
    return "YouTube refuse cette clé : vérifie-la dans Google Cloud et saisis-la de nouveau."


async def _youtube_key() -> dict:
    key = await live_keys.youtube()
    if key is None:
        return result(["Aucune clé YouTube enregistrée (ou illisible). Elle est facultative."])
    status, body = await live_alerts._request(
        "GET", "https://www.googleapis.com/youtube/v3/channels",
        params={"part": "id", "forHandle": "@youtube"}, headers={"X-Goog-Api-Key": key})
    verdict = live_keys._verdict(status)
    if verdict == "unreachable":
        return unreachable()
    return result() if verdict == "ok" else result([youtube_problem(body)])


# ── Fiche de streamer ────────────────────────────────────────────────────────

def _role_problems(guild, source) -> list[str]:
    if not source["ping_role_id"]:
        return []
    role = guild.get_role(source["ping_role_id"])
    if role is None:
        return ["Le rôle à mentionner n'existe plus : l'annonce partirait sans mention."]
    if role.is_default() or role.permissions.administrator:
        return ["Ce rôle ne peut pas être mentionné par une alerte : choisis-en un autre."]
    channel = guild.get_channel(source["discord_channel_id"])
    if not role.mentionable and not (channel and channel.permissions_for(guild.me).mention_everyone):
        return [f"@{role.name} n'est pas mentionnable : son nom s'affichera sans faire sonner personne. "
                "Active « Permettre à tout le monde de mentionner ce rôle »."]
    return []


async def _channel_exists(source) -> bool | None:
    """La chaîne existe-t-elle ? ``None`` : pas de clé ; ``PlatformDown`` : la plateforme ne répond pas."""
    if source["platform"] == "twitch":
        if await live_keys.twitch() is None:
            return None
        return await live_alerts.twitch_user(source["external_id"]) is not None
    # Le même flux, lu de la même façon que le passage qui annonce : une page à la place du flux n'annonce rien.
    status, body = await live_alerts._request("GET", "https://www.youtube.com/feeds/videos.xml",
                                              params={"channel_id": source["external_id"]})
    if status in (400, 404):
        return False
    # « <feed » : une page bien formée se lirait comme un flux sans vidéo.
    if status != 200 or "<feed" not in body or live_alerts.parse_youtube_feed(body) is None:
        raise live_alerts.PlatformDown
    return True


async def _stream(guild, source_id: int) -> dict:
    source = await db_manager.fetchrow("SELECT * FROM live_sources WHERE id = $1 AND guild_id = $2",
                                       source_id, guild.id)
    if source is None:
        return result(["Cette fiche n'existe plus."])
    problems = channel_problems(guild, source["discord_channel_id"], "text", EMBED) + _role_problems(guild, source)
    notes = [] if source["enabled"] else ["Fiche en pause : aucune annonce tant qu'elle l'est."]
    try:
        found = await _channel_exists(source)
    except live_alerts.PlatformDown:
        # Twitch muet, ou clés refusées ? Les deux lèvent la même chose.
        if source["platform"] == "twitch" and (await _twitch_keys())["status"] == "problems":
            return result(problems + ["Twitch refuse les clés enregistrées : aucune alerte Twitch ne part."], notes)
        if not problems:
            return unreachable()
        notes.append("La plateforme ne répond pas : la chaîne n'a pas été vérifiée.")
    else:
        if found is None:
            problems.append("Aucune clé Twitch enregistrée : aucune alerte Twitch ne part.")
        elif not found:
            problems.append("Chaîne introuvable sur la plateforme (renommée ou supprimée ?).")
    return result(problems, notes)


# ── Jeux ─────────────────────────────────────────────────────────────────────

async def _game(guild, key: str) -> dict:
    from cogs.fun.game_manager import _unsafe_role_reason, find_lfg_thread

    game = await db_manager.fetchrow(
        "SELECT name, discord_role_id, forum_channel_id, provisioned, archived, active FROM site_games "
        "WHERE key = $1", key)
    if game is None:
        return result(["Ce jeu n'existe plus."])
    if not game["active"] or game["archived"]:
        return result(notes=["Jeu désactivé : ni commande ni ping."])
    if not game["provisioned"]:
        return result(["Le rôle, le forum et la commande ne sont pas encore créés."])
    problems, notes = [], []
    role = guild.get_role(game["discord_role_id"] or 0)
    if role is None:
        problems.append("Rôle introuvable : le ping refuserait de partir.")
    elif reason := _unsafe_role_reason(guild, role):
        problems.append(f"Le rôle @{role.name} ne convient pas : {reason}.")
    forum = next((f for f in guild.forums if f.id == game["forum_channel_id"]), None)
    if forum is None:
        problems.append("Forum introuvable : la commande du jeu ne marche nulle part.")
    else:
        have = forum.permissions_for(guild.me)
        if not (have.view_channel and have.send_messages_in_threads and have.embed_links):
            problems.append(f"Il me manque des droits dans #{forum.name} (voir, écrire dans les fils, liens).")
        if role is not None and not role.mentionable and not have.mention_everyone:
            problems.append(f"Le ping de @{role.name} ne notifierait personne : rôle non mentionnable et je n'ai "
                            "pas « Mentionner @everyone ».")
        try:
            thread = await find_lfg_thread(forum)
        except discord.HTTPException:
            notes.append(f"Les sujets de #{forum.name} sont illisibles : « Recherche Joueurs » non vérifié.")
        else:
            if thread is None:
                problems.append(f"Aucun sujet « Recherche Joueurs » dans #{forum.name} : la commande du jeu ne "
                                "marche nulle part.")
            elif thread.locked:
                problems.append(f"Le sujet « Recherche Joueurs » de #{forum.name} est verrouillé.")
            elif thread.archived:
                notes.append("Le sujet « Recherche Joueurs » est archivé : il se rouvre dès qu'on y écrit.")
    return result(problems, notes)


# ── Entrée ───────────────────────────────────────────────────────────────────

async def run(bot, guild, target: str) -> dict | None:
    """Résultat du contrôle, ``None`` pour une cible inconnue."""
    if target == "keys:twitch":
        return await _twitch_keys()
    if target == "keys:youtube":
        return await _youtube_key()
    if target in EXTRA:
        return await _extra(guild, target)
    kind, _, key = target.partition(":")
    if kind == "stream" and key.isdigit() and int(key) < 2**31:  # identifiant SERIAL
        return await _stream(guild, int(key))
    if kind == "game" and _GAME_KEY.fullmatch(key):
        return await _game(guild, key)
    if kind != "setting":
        return None
    # Le cache sert à ``staff_roles`` / ``admin_role`` (salon d'essai) : relu, un réglage tout juste changé compte.
    await settings.load()
    if key in CHANNELS:
        return await _channel_setting(guild, key)
    if key == "ticket_panel_channel":
        return await _panel_setting(guild)
    if key in ROLES:
        return await _role_setting(guild, key)
    if key == "birthday_role":
        return await _birthday_role(guild)
    if key == "staff_roles":
        return await _staff_roles(guild)
    if key in URLS:
        return await _url_setting(bot, guild, key)
    return None
