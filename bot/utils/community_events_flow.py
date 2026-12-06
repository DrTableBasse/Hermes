"""Cycle de vie des événements côté Discord.

La base porte tout l'état : chaque passage repart d'elle, un redémarrage ne perd rien. Les
écritures d'un événement passent toutes par ``lock`` (boucle, boutons, site, écouteurs).
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import discord

from utils import ads, community_events as ce, community_events_views as views, settings
from utils.embed_style import voice_time
from utils.voice_room_perms import base_overwrites
from utils.voice_rooms import _channel as find_channel, is_muted, mute_role_id

logger = logging.getLogger(__name__)

lock = asyncio.Lock()
_stale: set[int] = set()  # annonces à remettre à jour après une panne passagère
NONE = discord.AllowedMentions.none()
CategoryType = discord.CategoryChannel
NOT_CONFIGURED = ("Les événements ne sont pas réglés : choisis le salon d'annonce et la catégorie "
                  "« Événements » sur le site (/admin/evenements).")


def _now():
    return discord.utils.utcnow()


async def _destination(guild, channel_id):
    """Salon ou fil, même absent du cache (fil archivé)."""
    return guild.get_channel_or_thread(channel_id) or await guild.fetch_channel(channel_id)


async def _dm(guild, user_id: int, text: str) -> None:
    """MP refusé ou membre parti : pas de réessai."""
    member = guild.get_member(user_id)
    if member is None:
        return
    try:
        await member.send(text, allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.info("MP d'événement non remis à %s : %s", user_id, e)


async def refresh(guild, event_id: int, now=None) -> None:
    """Met l'annonce à jour ; une annonce supprimée à la main n'empêche rien (pas de republication)."""
    event = await ce.get(event_id)
    if event is None or not event["message_id"]:
        return
    try:
        channel = await _destination(guild, event["channel_id"])
        await channel.get_partial_message(event["message_id"]).edit(
            embed=views.render(event, await ce.signups(event_id)),
            view=views.signup_view(event, now or _now()), allowed_mentions=NONE)
        _stale.discard(event_id)
    except (discord.NotFound, discord.Forbidden) as e:  # annonce supprimée : inutile d'insister
        _stale.discard(event_id)
        logger.warning("Annonce de l'événement %s introuvable ou interdite : %s", event_id, e)
    except discord.HTTPException as e:
        _stale.add(event_id)
        logger.warning("Annonce de l'événement %s non mise à jour : %s", event_id, e)


# ── Création, modification, annulation, inscription ──────────────────────────

async def _settings(guild):
    config = await ce.config()
    announce = guild.get_channel(config["announce_channel_id"] or 0)
    category = guild.get_channel(config["category_id"] or 0)
    return config, announce, category if isinstance(category, CategoryType) else None


def _invalid(message: str) -> dict:
    return {"status": "invalid", "error": message}


CREATION_BURST = 5  # créations par membre sur 24 h, événements annulés compris


def _refused(status: str, message: str) -> dict:
    return {"status": status, "error": message}


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'s' if n > 1 else ''}"


async def _content_problem(guild, title: str, description: str) -> str | None:
    """Titre et description d'un membre : ni lien ni invitation, ni mot bloqué de l'automod."""
    text = f"{title}\n{description}"
    if ads.has_link(text):
        return "Pas de lien ni d'invitation Discord dans le titre ou la description."
    if await ads.has_blocked_word(guild.id, text):
        return "Le titre ou la description contient un mot interdit."
    return None


async def _quota_problem(config: dict, organizer_id: int, starts_at, before=None, exclude_id=None) -> str | None:
    """Limites d'un membre, selon le jour de DÉBUT (Paris). ``before`` : ancien début d'un événement déplacé,
    une limite n'est revérifiée que si le jour ou la semaine change. À appeler sous ``lock``."""
    if not config["member_creation"] or not config["day_max"] or not config["member_weekly_max"] \
            or not config["member_day_max"]:
        return "Les membres ne peuvent pas créer d'événement pour l'instant : demande au staff."
    if before is None and await ce.count_created_since(
            organizer_id, datetime.now(timezone.utc) - timedelta(hours=24)) >= CREATION_BURST:
        # Créer puis annuler ne rend pas le quota : les annulés comptent pour ce plafond sur 24 h.
        return f"Tu as déjà créé {_plural(CREATION_BURST, 'événement')} en 24 h (annulés compris) : réessaie plus tard."
    if before is None or ce.week_bounds(before) != ce.week_bounds(starts_at):
        n = await ce.count_between(*ce.week_bounds(starts_at), organizer_id, exclude_id)
        if n >= config["member_weekly_max"]:
            return f"Tu as déjà {_plural(config['member_weekly_max'], 'événement')} cette semaine."
    if before is None or ce.day_bounds(before) != ce.day_bounds(starts_at):
        day = ce.day_bounds(starts_at)
        if await ce.count_between(*day, organizer_id, exclude_id) >= config["member_day_max"]:
            limit = config["member_day_max"]
            return "Tu as déjà un événement ce jour-là." if limit == 1 else \
                f"Tu as déjà {limit} événements ce jour-là."
        if await ce.count_between(*day, None, exclude_id) >= config["day_max"]:
            return f"Ce jour-là compte déjà {_plural(config['day_max'], 'événement')}."
    return None


def _takes_threads(channel) -> bool:
    """Un salon de conférence ou un vocal n'accepte pas de fil : les mentions partent alors dans le salon."""
    return not isinstance(channel, (discord.StageChannel, discord.VoiceChannel))


ANNOUNCE_CATEGORY_ID = 793879453016784946  # catégorie des animations
ANNOUNCE_CHANNEL_NAME = "annonces-animations"


def announce_overwrites(guild, category, event_roles, mute_role) -> dict:
    """Droits du salon d'annonces : tout le monde lit et répond dans les fils sans pouvoir écrire dans le salon ni
    créer de fil ; les animateurs écrivent et créent des fils ; le bot gère les fils ; le rôle mute ne répond pas."""
    result = {t: discord.PermissionOverwrite.from_pair(*ow.pair()) for t, ow in
              (category.overwrites.items() if category is not None else [])}

    def put(target, **perms):
        result.setdefault(target, discord.PermissionOverwrite()).update(**perms)

    put(guild.default_role, view_channel=True, read_message_history=True, add_reactions=True,
        send_messages=False, create_public_threads=False, create_private_threads=False,
        send_messages_in_threads=True)
    for role in event_roles:
        put(role, send_messages=True, create_public_threads=True, send_messages_in_threads=True, embed_links=True)
    put(guild.me, view_channel=True, read_message_history=True, send_messages=True, embed_links=True,
        create_public_threads=True, send_messages_in_threads=True, manage_threads=True, manage_messages=True)
    if mute_role is not None:
        put(mute_role, send_messages=False, send_messages_in_threads=False, create_public_threads=False,
            add_reactions=False)
    return result


async def create_announce_channel(guild, category_id: int = ANNOUNCE_CATEGORY_ID) -> dict:
    """Crée le salon d'annonces des animations dans la catégorie et le règle comme salon d'annonce."""
    category = guild.get_channel(category_id)
    if not isinstance(category, CategoryType):
        return _invalid("Catégorie introuvable sur le serveur.")
    roles = [r for rid in await ce.events_role_ids() if (r := guild.get_role(rid)) is not None]
    admin = settings.get_role(guild, "admin_role")
    if admin is not None and admin not in roles:
        roles.append(admin)
    mute = guild.get_role(await mute_role_id(guild.id) or 0)
    try:
        channel = await guild.create_text_channel(
            ANNOUNCE_CHANNEL_NAME, category=category, reason="Salon d'annonces des animations (Hermes)",
            overwrites=announce_overwrites(guild, category, roles, mute),
            topic="Annonces des animations. Réponds dans le fil de l'annonce.")
    except discord.HTTPException as e:
        logger.warning("Salon d'annonces non créé : %s", e)
        return {"status": "failed", "error": "Discord a refusé de créer le salon (droits du bot ?)."}
    await ce.set_announce_channel(channel.id)
    return {"status": "ok", "id": str(channel.id), "name": channel.name}


async def _open_thread(guild, event_id: int, message, title: str) -> None:
    """Fil de l'annonce ; celui créé juste avant un arrêt est repris (même identifiant que le message)."""
    try:
        thread = await message.create_thread(name=title[:100], auto_archive_duration=10080)
    except discord.HTTPException as e:
        try:
            thread = await _destination(guild, message.id)
        except discord.HTTPException:
            logger.warning("Fil de l'événement %s non créé : %s", event_id, e)
            return
    await ce.set_thread(event_id, thread.id)


async def _find_announce(guild, channel, event_id: int):
    """Annonce déjà envoyée mais jamais notée (arrêt entre l'envoi et l'écriture)."""
    pattern = re.compile(rf"Événement n° {event_id}(?!\d)")
    try:
        async for message in channel.history(limit=100):
            if message.author.id == guild.me.id and any(
                    pattern.search(embed.footer.text or "") for embed in message.embeds):
                return message
    except Exception as e:
        logger.warning("Historique du salon d'annonce illisible : %s", e)
    return None


async def _repair_announce(guild, event, now) -> None:
    """Un arrêt pendant la création ne laisse pas un événement sans annonce ni sans fil."""
    if now >= event["starts_at"] or (event["message_id"] and event["thread_id"]):
        return
    _, announce, _ = await _settings(guild)
    channel = guild.get_channel(event["channel_id"] or 0) or announce
    if channel is None:
        return
    if event["message_id"] and not _takes_threads(channel):
        return  # annonce en place, pas de fil possible : rien à rétablir (pas de retentative chaque minute)
    try:
        if event["message_id"]:
            message = channel.get_partial_message(event["message_id"])
        else:
            message = await _find_announce(guild, channel, event["id"])
            if message is None:
                message = await channel.send(
                    embed=views.render(event, await ce.signups(event["id"])),
                    view=views.signup_view(event, now), allowed_mentions=NONE)
            await ce.set_message(event["id"], channel.id, message.id)
            event.update(channel_id=channel.id, message_id=message.id)
        if _takes_threads(channel):
            await _open_thread(guild, event["id"], message, event["title"])
    except discord.HTTPException as e:
        logger.warning("Annonce de l'événement %s non rétablie : %s", event["id"], e)


async def _sweep_orphans(guild) -> None:
    """Salons d'événements clos restés sur Discord (salon jamais noté et suppression ratée)."""
    _, _, category = await _settings(guild)
    if category is None:
        return
    for channel in list(guild.voice_channels):
        match = re.search(r"· n°(\d+)$", channel.name)
        if channel.category_id != category.id or not match:
            continue
        event = await ce.get(int(match[1]))
        if event is None or event["status"] == "scheduled":
            continue
        try:
            await channel.delete(reason="Salon d'un événement clos")
        except discord.HTTPException as e:
            logger.warning("Salon orphelin %s non supprimé : %s", channel.id, e)


async def _member(guild, user_id: int):
    """Membre du cache, sinon relu chez Discord : la liste peut être incomplète juste après un démarrage."""
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.HTTPException:
        return None


async def create(guild, actor_id: int, *, title: str, description: str, game_key: str | None,
                 starts_at, minutes: int, capacity: int | None, now=None) -> dict:
    """Le staff crée sans limite ; un membre est soumis au contenu filtré et aux quotas (sous le verrou)."""
    now = now or _now()
    config, announce, category = await _settings(guild)
    if announce is None or category is None:
        return {"status": "not_configured", "error": NOT_CONFIGURED}
    member = await _member(guild, actor_id)
    if member is None or member.bot:
        return _refused("forbidden", "Rejoins d'abord le serveur Discord pour créer un événement.")
    staff = await ce.has_events_right(member)
    if not staff:
        if await is_muted(member):
            return _refused("forbidden", "Tu es muté : tu ne peux pas créer d'événement.")
    problem = ce.validate(title=title, description=description, starts_at=starts_at, minutes=minutes,
                          capacity=capacity, now=now, max_minutes=config["max_minutes"])
    if problem:
        return _invalid(problem)
    if game_key and await ce.game_name(game_key) is None:
        return _invalid("Jeu inconnu.")
    if not staff and (problem := await _content_problem(guild, title, description)):
        return _invalid(problem)
    async with lock:
        if not staff and (problem := await _quota_problem(config, actor_id, starts_at)):
            return _refused("quota", problem)
        event_id = await ce.create(guild.id, title.strip(), description.strip(), game_key or None,
                                   starts_at, starts_at + timedelta(minutes=minutes), capacity, actor_id)
        event = await ce.get(event_id)
        try:
            message = await announce.send(embed=views.render(event, []),
                                          view=views.signup_view(event, now), allowed_mentions=NONE)
        except Exception as e:  # réseau compris : jamais d'événement sans annonce
            logger.warning("Annonce impossible : %s", e)
            await ce.delete(event_id)
            return {"status": "failed", "error": "Je ne peux pas écrire dans le salon d'annonce : "
                                                 "rien n'a été créé."}
        await ce.set_message(event_id, announce.id, message.id)
        if _takes_threads(announce):
            await _open_thread(guild, event_id, message, title.strip())
    return {"status": "ok", "id": event_id}


async def _may_edit(guild, actor_id: int | None, event) -> tuple[bool, dict | None]:
    """(soumis aux limites, refus). ``actor_id`` None : appel interne de confiance. Sinon organisateur ou staff."""
    if actor_id is None:
        return False, None
    member = await _member(guild, actor_id)
    if member is None:
        return False, _refused("forbidden", "Rejoins d'abord le serveur Discord.")
    if await ce.has_events_right(member):
        return False, None
    if event["organizer_id"] != actor_id:
        return False, _refused("forbidden", "Seuls l'organisateur et le staff peuvent changer cet événement.")
    if await is_muted(member):
        return False, _refused("forbidden", "Tu es muté : tu ne peux pas changer cet événement.")
    return True, None


async def modify(guild, event_id: int, changes: dict, now=None, actor_id: int | None = None) -> dict:
    """``changes`` : title, description, game_key, starts_at, minutes, capacity (absent = inchangé).

    ``actor_id`` : qui demande ; l'organisateur non staff reste soumis au filtre et aux quotas."""
    now = now or _now()
    async with lock:
        event = await ce.get(event_id)
        if event is None or event["status"] != "scheduled" or now >= event["ends_at"]:
            return _invalid("Cet événement est introuvable, annulé ou terminé.")
        restricted, refusal = await _may_edit(guild, actor_id, event)
        if refusal:
            return refusal
        config = await ce.config()
        old_minutes = int((event["ends_at"] - event["starts_at"]).total_seconds() // 60)
        title = changes.get("title", event["title"]).strip()
        description = changes.get("description", event["description"]).strip()
        game_key = changes.get("game_key", event["game_key"]) or None
        starts_at = changes.get("starts_at", event["starts_at"])
        minutes = changes.get("minutes", old_minutes)
        capacity = changes.get("capacity", event["capacity"])
        moved = starts_at != event["starts_at"]
        ends_at = starts_at + timedelta(minutes=minutes)
        if moved and now >= event["starts_at"]:
            return _invalid("L'événement a commencé : son début ne change plus.")
        problem = ce.validate(
            title=title, description=description, starts_at=starts_at, minutes=minutes, capacity=capacity,
            now=now, check_start=moved,
            # Un plafond abaissé depuis ne bloque pas la correction d'un titre.
            max_minutes=config["max_minutes"] if minutes != old_minutes else ce.MAX_MINUTES)
        if problem:
            return _invalid(problem)
        if ends_at <= now:
            return _invalid("La fin serait déjà passée.")
        if restricted:
            if ("title" in changes or "description" in changes) and (
                    problem := await _content_problem(guild, title, description)):
                return _invalid(problem)
            if moved and (problem := await _quota_problem(config, event["organizer_id"], starts_at,
                                                          before=event["starts_at"], exclude_id=event_id)):
                return _refused("quota", problem)
        if game_key and game_key != event["game_key"] and await ce.game_name(game_key) is None:
            return _invalid("Jeu inconnu.")
        signups = await ce.signups(event_id)
        taken = sum(1 for s in signups if s["answer"] == "yes")
        if capacity is not None and capacity < taken:
            return _invalid(f"Il y a déjà {taken} inscrits « Je viens » : pas moins de places.")
        rescheduled = moved or ends_at != event["ends_at"]
        await ce.update(event_id, title, description, game_key, starts_at, ends_at, capacity)
        outbox: list = []
        # Salon ouvert trop tôt : supprimé tout de suite. Liste des membres incomplète : la boucle s'en chargera.
        if rescheduled and getattr(guild, "chunked", True):
            try:
                await _tick_event(guild, event_id, now, outbox)
            except Exception as e:  # l'horaire est enregistré : l'annonce et les MP doivent suivre
                logger.error("Événement %s modifié, passage en échec : %s", event_id, e, exc_info=True)
    await refresh(guild, event_id, now)
    for user_id, text in outbox:
        await _dm(guild, user_id, text)
    if rescheduled:
        for row in signups:
            await _dm(guild, row["user_id"],
                      f"🕒 Horaire modifié pour « {title} » : {ce.paris_text(starts_at)} (heure de Paris), "
                      f"durée {voice_time(minutes * 60)}.")
    return {"status": "ok", "id": event_id}


async def cancel(guild, event_id: int, now=None, actor_id: int | None = None) -> dict:
    async with lock:
        if actor_id is not None:
            event = await ce.get(event_id)
            if event is not None:
                _, refusal = await _may_edit(guild, actor_id, event)
                if refusal:
                    return refusal
        if not await ce.cancel(event_id):
            return _invalid("Cet événement est introuvable, annulé ou terminé.")
        event = await ce.get(event_id)
        signups = await ce.signups(event_id)
        await ce.close_presence(event_id, None, now or _now())
        await _remove_voice(guild, event)
    await refresh(guild, event_id, now)
    for row in signups:
        await _dm(guild, row["user_id"],
                  f"❌ L'événement « {event['title']} » du {ce.paris_text(event['starts_at'])} est annulé.")
    return {"status": "ok", "id": event_id}


async def signup(guild, event_id: int, user_id: int, answer: str, now=None) -> str:
    member = guild.get_member(user_id)
    if member is None or member.bot:
        return "not_member"
    async with lock:
        status = await ce.signup(event_id, user_id, answer)
    if status == "ok":
        await refresh(guild, event_id, now)
    return status


async def extend(guild, event_id: int, member, now=None) -> str:
    """Bouton « Prolonger de 30 min » : organisateur ou staff, jamais au-delà du plafond."""
    now = now or _now()
    event = await ce.get(event_id)
    if event is None or event["status"] != "scheduled" or now >= event["ends_at"]:
        return "Cet événement est terminé."
    if member.id != event["organizer_id"] and not await ce.has_events_right(member):
        return "Réservé à l'organisateur et au staff."
    async with lock:
        event = await ce.get(event_id)
        if event["status"] != "scheduled":
            return "Cet événement est terminé."
        if event["ends_at"] - now > ce.WARN_BEFORE:  # second clic sur le même avertissement
            return "La fermeture est déjà repoussée."
        limit = event["starts_at"] + timedelta(minutes=(await ce.config())["max_minutes"])
        ends_at = min(event["ends_at"] + ce.EXTENSION, limit)
        if ends_at <= event["ends_at"]:
            return "La durée maximale est atteinte."
        await ce.extend(event_id, ends_at)
    await refresh(guild, event_id, now)
    return f"✅ Fermeture repoussée à {ends_at.astimezone(ce.PARIS):%H:%M}."


# ── Salon vocal ──────────────────────────────────────────────────────────────

def _marker(event_id: int) -> str:
    return f"· n°{event_id}"


async def _marked(guild, event_id: int) -> list:
    """Salons de cet événement dans la catégorie (retrouvés même si la base ne les a pas notés)."""
    category_id = (await ce.config())["category_id"]
    return [c for c in guild.voice_channels
            if c.category_id == category_id and c.name.endswith(_marker(event_id))]


async def _open_voice(guild, event) -> None:
    _, _, category = await _settings(guild)
    if category is None:
        logger.warning("Événement %s : catégorie introuvable, salon non créé", event["id"])
        return
    existing = await _marked(guild, event["id"])
    if existing:  # créé avant un arrêt, jamais noté : repris, pas de second salon
        channel = existing[0]
    else:
        mute_role = guild.get_role(await mute_role_id(guild.id) or 0)
        name = f"🎉 {event['title']}"[:90] + f" {_marker(event['id'])}"
        overwrites = base_overwrites(guild, category, mute_role)
        if mute_role is not None:  # un membre muté voit l'annonce mais n'entre pas
            overwrites[mute_role].update(connect=False)
        try:
            channel = await guild.create_voice_channel(
                name, category=category, overwrites=overwrites,
                reason="Événement")
        except discord.HTTPException as e:
            logger.warning("Salon de l'événement %s non créé : %s", event["id"], e)
            return
    try:
        noted = await ce.set_voice(event["id"], channel.id)
    except Exception as e:  # le prochain passage reprendra ce salon par son nom
        logger.error("Salon %s créé mais non noté : %s", channel.id, e)
        return
    if noted:
        event["voice_channel_id"] = channel.id
        return
    try:
        await channel.delete(reason="Événement clos pendant la création")
    except discord.HTTPException as e:
        logger.error("Salon orphelin %s à supprimer à la main : %s", channel.id, e)


async def _remove_voice(guild, event) -> None:
    """Supprime le salon noté et tout salon marqué ; un refus de Discord sera retenté."""
    try:
        channels = await _marked(guild, event["id"])
        if event["voice_channel_id"]:
            known = await find_channel(guild, event["voice_channel_id"])
            if known is not None and all(c.id != known.id for c in channels):
                channels.append(known)
        for channel in channels:
            try:
                await channel.delete(reason="Fin de l'événement")
            except discord.NotFound:
                pass
    except discord.HTTPException as e:
        logger.warning("Salon de l'événement %s non supprimé : %s", event["id"], e)
        return
    if event["voice_channel_id"]:
        await ce.clear_voice(event["id"])


async def _sync_presence(event, channel, now) -> None:
    """Recale les présences sur le salon réel (après un redémarrage ou un événement vocal manqué)."""
    here = {m.id for m in channel.members if not m.bot}
    known = {r["user_id"] for r in await ce.presence(event["id"]) if r["left_at"] is None}
    for user_id in known - here:
        await ce.close_presence(event["id"], user_id, now)
    for user_id in here - known:
        await ce.open_presence(event["id"], user_id, now)


async def _warn(event, channel, now) -> None:
    if event["warned"] or now < event["ends_at"] - ce.WARN_BEFORE:
        return
    if not await ce.claim_warning(event["id"]):
        return
    left = max(1, round((event["ends_at"] - now).total_seconds() / 60))
    try:
        await channel.send(f"⏳ Fermeture dans {left} min.", view=views.extend_view(event["id"]),
                           allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Avertissement de fermeture %s non envoyé : %s", event["id"], e)
        await ce.release_warning(event["id"])


# ── Rappels, début, clôture ──────────────────────────────────────────────────

async def _announce_start(guild, event, user_ids: list[int]) -> None:
    """Seules mentions du système : les inscrits « Je viens », dans le fil (le salon, sans fil possible)."""
    target = event["thread_id"] or event["channel_id"]
    if not target or not user_ids:
        return
    try:
        thread = await _destination(guild, target)
        link = f" <#{event['voice_channel_id']}>" if event["voice_channel_id"] else ""
        for batch in ce.mention_batches(user_ids):
            await thread.send(
                " ".join(f"<@{u}>" for u in batch),
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, roles=False, users=[discord.Object(u) for u in batch]))
        await thread.send(f"🎬 C'est parti !{link}", allowed_mentions=NONE)
    except discord.HTTPException as e:
        logger.warning("Début de l'événement %s non annoncé : %s", event["id"], e)


async def _reminders(guild, event, now, outbox: list) -> None:
    signups = await ce.signups(event["id"])
    if now >= event["starts_at"] and not event["start_announced"] and await ce.claim_start(event["id"]):
        await _announce_start(guild, event, [s["user_id"] for s in signups if s["answer"] == "yes"])
        await refresh(guild, event["id"], now)  # plus de boutons d'inscription
    due = ce.due_reminders(event["starts_at"], event["ends_at"], signups,
                           await ce.sent_reminders(event["id"]), now)
    when = ce.paris_text(event["starts_at"])
    opens = (event["starts_at"] - ce.OPEN_BEFORE).astimezone(ce.PARIS)
    for user_id, kind in due:
        if kind == "start":
            link = (f"Salon vocal : https://discord.com/channels/{guild.id}/{event['voice_channel_id']}"
                    if event["voice_channel_id"] else "L'événement commence.")
            await ce.notify_start(event["id"], user_id, f"C'est parti : {event['title']}", link)
        elif await ce.claim_reminder(event["id"], user_id, kind):
            text = (f"📅 Rappel : « {event['title']} » le {when} (heure de Paris)." if kind == "day" else
                    f"⏰ « {event['title']} » commence à {event['starts_at'].astimezone(ce.PARIS):%H:%M}. "
                    f"Le salon vocal ouvre à {opens:%H:%M}.")
            outbox.append((user_id, text))


async def _close(guild, event, now) -> None:
    closed_at = min(now, event["ends_at"])
    await ce.close_presence(event["id"], None, closed_at)
    yes = {s["user_id"] for s in await ce.signups(event["id"]) if s["answer"] == "yes"}
    report = ce.build_report(await ce.presence(event["id"]), yes, event["starts_at"], event["ends_at"],
                             closed_at)
    if not await ce.close(event["id"], closed_at, report):
        return
    await _remove_voice(guild, event)
    await _publish_report(guild, event["id"], now)


def transcript_entry(message) -> dict | None:
    """Une ligne de transcription ; les messages système (création du fil…) sont ignorés."""
    if message.type not in (discord.MessageType.default, discord.MessageType.reply):
        return None
    text = message.content or ""
    if message.embeds and not text:
        text = " / ".join(filter(None, (e.title or e.description for e in message.embeds)))[:500]
    return {"at": message.created_at.isoformat(), "author_id": str(message.author.id),
            "author": message.author.display_name, "bot": bool(message.author.bot),
            "content": text[:2000], "attachments": [a.filename for a in message.attachments][:10]}


async def _archive_thread(guild, event) -> None:
    """Transcription du fil (base, 90 jours), puis suppression du fil. Une panne est retentée au passage suivant."""
    try:
        thread = await _destination(guild, event["thread_id"])
    except discord.NotFound:
        thread = None
    except discord.HTTPException as e:
        logger.warning("Fil de l'événement %s illisible, nouvel essai à venir : %s", event["id"], e)
        return
    if thread is not None:
        try:
            entries = [entry async for m in thread.history(limit=2000, oldest_first=True)
                       if (entry := transcript_entry(m))]
        except discord.HTTPException as e:
            logger.warning("Historique du fil de l'événement %s illisible : %s", event["id"], e)
            return
        await ce.save_transcript(event["id"], entries)
        try:
            await thread.delete(reason=f"Événement n°{event['id']} terminé : transcription enregistrée")
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            logger.warning("Fil de l'événement %s non supprimé, nouvel essai à venir : %s", event["id"], e)
            return
    await ce.clear_thread(event["id"])


async def _publish_report(guild, event_id: int, now) -> None:
    """Annonce modifiée puis compte rendu publié une fois ; une panne passagère est retentée."""
    if not await ce.claim_report(event_id):
        return
    try:
        await refresh(guild, event_id, now)
        event = await ce.get(event_id)
        if event["channel_id"]:  # dans le salon d'annonce, pas dans le fil : le fil est supprimé ensuite
            channel = await _destination(guild, event["channel_id"])
            reference = (discord.MessageReference(message_id=event["message_id"], channel_id=channel.id,
                                                  fail_if_not_exists=False) if event["message_id"] else None)
            await channel.send(embed=views.render(event, await ce.signups(event_id)),
                               reference=reference, allowed_mentions=NONE)
    except (discord.Forbidden, discord.NotFound) as e:
        logger.warning("Compte rendu %s abandonné, fil introuvable ou interdit : %s", event_id, e)
    except Exception as e:
        logger.warning("Compte rendu %s non publié, nouvel essai à venir : %s", event_id, e)
        await ce.release_report(event_id)


async def _tick_event(guild, event_id: int, now, outbox: list) -> None:
    event = await ce.get(event_id)
    if event is None:
        return
    if event["status"] != "scheduled":
        if event["voice_channel_id"]:
            await _remove_voice(guild, event)
        if event["status"] == "done" and not event["report_published"]:
            await _publish_report(guild, event_id, now)
        if event["thread_id"]:
            fresh = await ce.get(event_id)
            if fresh and fresh["thread_id"] and (fresh["status"] == "cancelled" or fresh["report_published"]):
                await _archive_thread(guild, fresh)
        return
    if now >= event["ends_at"]:
        await _close(guild, event, now)
        return
    await _repair_announce(guild, event, now)
    opening = now >= event["starts_at"] - ce.OPEN_BEFORE
    if event["voice_channel_id"]:
        if not opening:  # horaire repoussé
            await ce.close_presence(event_id, None, now)
            await _remove_voice(guild, event)
        else:
            channel = await find_channel(guild, event["voice_channel_id"])
            if channel is None:  # supprimé à la main pendant que le bot ne regardait pas
                await _close(guild, event, now)
                return
            await _sync_presence(event, channel, now)
            await _warn(event, channel, now)
    elif opening:
        await _open_voice(guild, event)
    await _reminders(guild, event, now, outbox)


async def tick(guild, now=None) -> None:
    for event_id in await ce.pending():
        outbox: list = []
        async with lock:  # relâché entre deux événements : un clic n'attend pas tout le passage
            try:
                await _tick_event(guild, event_id, now or _now(), outbox)
            except Exception as e:
                logger.error("Événement %s : %s", event_id, e, exc_info=True)
        for user_id, text in outbox:  # hors verrou : un envoi lent ne bloque aucune inscription
            await _dm(guild, user_id, text)
    for event_id in list(_stale):
        await refresh(guild, event_id, now)
    try:
        await ce.purge_transcripts()
    except Exception as e:
        logger.warning("Purge des transcriptions : %s", e)
    try:
        async with lock:
            await _sweep_orphans(guild)
    except Exception as e:
        logger.warning("Recherche des salons orphelins : %s", e)


# ── Écouteurs ────────────────────────────────────────────────────────────────

async def channel_deleted(guild, channel_id: int, now=None) -> None:
    now = now or _now()
    async with lock:
        event = await ce.by_voice(channel_id)
        if event and now >= event["starts_at"] - ce.OPEN_BEFORE:
            await _close(guild, event, now)


async def voice_change(member, before, after, now=None) -> None:
    if member.bot or getattr(before, "id", None) == getattr(after, "id", None):
        return
    now = now or _now()  # pris avant le verrou : l'attente ne décale pas l'heure notée
    async with lock:
        if before is not None:
            event = await ce.by_voice(before.id)
            if event:
                await ce.close_presence(event["id"], member.id, now)
        if after is not None:
            event = await ce.by_voice(after.id)
            if event:
                await ce.open_presence(event["id"], member.id, now)
