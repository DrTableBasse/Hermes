"""Événements communautaires : règles (heures, rappels, présences) et accès à la base.

Rien ici ne parle à Discord : voir ``community_events_flow``.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from utils import settings
from utils.database import db_manager
from utils.embed_style import voice_time
from utils.tenure import PARIS

PERMISSION = "events.manage"
MIN_MINUTES, MAX_MINUTES = 15, 240
MAX_AHEAD = timedelta(days=30)
OPEN_BEFORE = timedelta(minutes=30)
WARN_BEFORE = timedelta(minutes=10)
EXTENSION = timedelta(minutes=30)
ATTENDED_SECONDS = 600
DAY, HOUR = timedelta(hours=24), timedelta(hours=1)


# ── Heures et validation ─────────────────────────────────────────────────────

def parse_when(date_text: str, time_text: str, now: datetime) -> datetime | None:
    """« JJ/MM[/AAAA] » et « HH:MM » (ou « 21h ») en heure de Paris. Sans année : la prochaine."""
    date = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s*", date_text or "")
    time = re.fullmatch(r"\s*(\d{1,2})\s*(?:[:hH]\s*(\d{2})|[hH])\s*", time_text or "")
    if not date or not time:
        return None
    day, month, year = int(date[1]), int(date[2]), date[3]
    local = now.astimezone(PARIS)
    try:
        when = datetime(int(year or local.year), month, day, int(time[1]), int(time[2] or 0), tzinfo=PARIS)
        if year is None and when < local:
            when = when.replace(year=when.year + 1)
    except (ValueError, OverflowError):  # « 01/01/0001 » sort de la plage une fois converti en UTC
        return None
    # En UTC : ajouter une durée en heure de Paris fausserait un changement d'heure.
    try:
        return when.astimezone(timezone.utc)
    except OverflowError:
        return None


def paris_text(when: datetime) -> str:
    return f"{when.astimezone(PARIS):%d/%m/%Y à %H:%M}"


def validate(*, title: str, description: str, starts_at: datetime, minutes: int, capacity: int | None,
             now: datetime, max_minutes: int, check_start: bool = True) -> str | None:
    if not 1 <= len(title.strip()) <= 100:
        return "Le titre doit faire entre 1 et 100 caractères."
    if len(description) > 1000:
        return "La description est limitée à 1000 caractères."
    if not MIN_MINUTES <= minutes <= max_minutes:
        return f"La durée doit être comprise entre {MIN_MINUTES} et {max_minutes} minutes."
    if check_start and starts_at <= now:
        return "Le début doit être dans le futur."
    if check_start and starts_at > now + MAX_AHEAD:
        return "Un événement se crée au plus 30 jours à l'avance."
    if capacity is not None and not 1 <= capacity <= 99:
        return "Le nombre de places va de 1 à 99."
    return None


# ── Rappels ──────────────────────────────────────────────────────────────────

def due_reminders(starts_at, ends_at, signups, sent: set, now) -> list[tuple[int, str]]:
    """(membre, rappel) à envoyer maintenant. Chaque rappel a sa fenêtre : manquée, il ne part plus.

    Une réponse donnée après l'heure d'un rappel ne le reçoit pas."""
    if now >= ends_at:
        return []
    due = []
    for row in signups:
        user, yes = row["user_id"], row["answer"] == "yes"
        if now >= starts_at:
            kind = "start" if yes else None
        elif now >= starts_at - HOUR:
            kind = "hour" if row["signed_at"] <= starts_at - HOUR else None
        elif now >= starts_at - DAY:
            kind = "day" if yes and row["yes_at"] <= starts_at - DAY else None
        else:
            kind = None
        if kind and (user, kind) not in sent:
            due.append((user, kind))
    return due


def mention_batches(user_ids: list[int], limit: int = 1900) -> list[list[int]]:
    batches, size = [], 0
    for user_id in user_ids:
        length = len(f"<@{user_id}>") + 1
        if not batches or size + length > limit:
            batches.append([])
            size = 0
        batches[-1].append(user_id)
        size += length
    return batches


# ── Présences et compte rendu ────────────────────────────────────────────────

def build_report(presence, yes_ids: set, starts_at, ends_at, closed_at) -> dict:
    """Présences comptées entre le début et la fin réelle (au plus tard la fin de plage)."""
    end = min(closed_at, ends_at)
    seconds: dict[int, float] = {}
    marks = []
    for row in presence:
        joined = max(row["joined_at"], starts_at)
        left = min(row["left_at"] or end, end)
        if left <= joined:
            continue
        user = row["user_id"]
        seconds[user] = seconds.get(user, 0) + (left - joined).total_seconds()
        marks += [(joined, 1), (left, -1)]
    here = peak = 0
    for _, step in sorted(marks):  # à instant égal, les départs d'abord
        here += step
        peak = max(peak, here)
    attended = sorted((u for u, s in seconds.items() if s >= ATTENDED_SECONDS), key=lambda u: (-seconds[u], u))
    return {"attended": attended, "yes_total": len(yes_ids), "yes_attended": len(yes_ids & set(attended)),
            "peak": peak, "duration_seconds": int(max(0, (end - starts_at).total_seconds()))}


def report_text(report: dict) -> str:
    attended = report["attended"]
    shown = " ".join(f"<@{u}>" for u in attended[:120])
    if len(attended) > 120:
        shown += f" et {len(attended) - 120} autres"
    lines = [f"**{len(attended)}** {'venu' if len(attended) < 2 else 'venus'} (10 min au moins)"]
    if shown:
        lines.append(shown)
    lines += [f"Inscrits « Je viens » venus : **{report['yes_attended']}** sur **{report['yes_total']}**",
              f"Pic : **{report['peak']}** en même temps",
              f"Durée réelle : **{voice_time(report['duration_seconds'])}**"]
    return "\n".join(lines)


# ── Droits ───────────────────────────────────────────────────────────────────

async def has_events_right(member) -> bool:
    """Propriétaire et rôle admin toujours ; sinon le droit de site ``events.manage`` d'un de ses rôles."""
    if member.guild.owner_id == member.id:
        return True
    admin = settings.get_role(member.guild, "admin_role")
    role_ids = [r.id for r in member.roles]
    if admin is not None and admin.id in role_ids:
        return True
    return bool(await db_manager.fetchval(
        "SELECT 1 FROM site_permissions WHERE permission = $1 AND discord_role_id = ANY($2::bigint[]) LIMIT 1",
        PERMISSION, role_ids))


# ── Base ─────────────────────────────────────────────────────────────────────

async def _did(sql: str, *args) -> bool:
    return await db_manager.fetchval(sql, *args) is not None


def _event(row):
    for key in ("report", "transcript"):
        if row and isinstance(row.get(key), str):
            row[key] = json.loads(row[key])
    return row


DEFAULT_LIMITS = {"member_creation": True, "member_weekly_max": 3, "member_day_max": 1, "day_max": 3}


async def config() -> dict:
    row = await db_manager.fetchrow(
        "SELECT announce_channel_id, category_id, max_minutes, member_creation, member_weekly_max, "
        "member_day_max, day_max FROM community_event_config")
    return row or {"announce_channel_id": None, "category_id": None, "max_minutes": MAX_MINUTES,
                   **DEFAULT_LIMITS}


def day_bounds(when: datetime) -> tuple[datetime, datetime]:
    """Jour de Paris contenant ``when`` : [minuit, minuit suivant[, en UTC (un jour de 23 h ou 25 h compris)."""
    local = when.astimezone(PARIS)
    start = datetime(local.year, local.month, local.day, tzinfo=PARIS)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def week_bounds(when: datetime) -> tuple[datetime, datetime]:
    """Semaine de Paris (lundi 00:00 au lundi suivant) contenant ``when``, en UTC."""
    local = when.astimezone(PARIS)
    monday = datetime(local.year, local.month, local.day, tzinfo=PARIS) - timedelta(days=local.weekday())
    return monday.astimezone(timezone.utc), (monday + timedelta(days=7)).astimezone(timezone.utc)


async def count_between(start: datetime, end: datetime, organizer_id: int | None = None,
                        exclude_id: int | None = None) -> int:
    """Événements non annulés commençant dans [start, end[ (d'un organisateur, sauf ``exclude_id``)."""
    return await db_manager.fetchval(
        "SELECT count(*) FROM community_events WHERE status <> 'cancelled' AND starts_at >= $1 "
        "AND starts_at < $2 AND ($3::bigint IS NULL OR organizer_id = $3) AND ($4::int IS NULL OR id <> $4)",
        start, end, organizer_id, exclude_id)


async def count_created_since(organizer_id: int, since: datetime) -> int:
    """Événements créés par ``organizer_id`` depuis ``since``, annulés compris."""
    return await db_manager.fetchval(
        "SELECT count(*) FROM community_events WHERE organizer_id = $1 AND created_at >= $2", organizer_id, since)


async def game_name(key: str | None) -> str | None:
    if not key:
        return None
    return await db_manager.fetchval("SELECT name FROM site_games WHERE key = $1", key)


async def get(event_id: int):
    return _event(await db_manager.fetchrow(
        "SELECT e.*, g.name AS game_name FROM community_events e "
        "LEFT JOIN site_games g ON g.key = e.game_key WHERE e.id = $1", event_id))


async def create(guild_id, title, description, game_key, starts_at, ends_at, capacity, organizer_id) -> int:
    return await db_manager.fetchval(
        "INSERT INTO community_events (guild_id, title, description, game_key, starts_at, ends_at, capacity, "
        "organizer_id) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id",
        guild_id, title, description, game_key, starts_at, ends_at, capacity, organizer_id)


async def delete(event_id: int) -> None:
    await db_manager.execute("DELETE FROM community_events WHERE id = $1", event_id)


async def pending() -> list:
    """Tout ce qui demande encore un passage : à venir ou en cours, salon à supprimer, compte rendu à publier."""
    return [r["id"] for r in await db_manager.fetch(
        "SELECT id FROM community_events WHERE status = 'scheduled' OR voice_channel_id IS NOT NULL "
        "OR (status = 'done' AND NOT report_published) "
        "OR (status IN ('done', 'cancelled') AND thread_id IS NOT NULL) ORDER BY starts_at, id")]


async def choices(organizer_id: int | None = None) -> list:
    return await db_manager.fetch(
        "SELECT id, title, starts_at FROM community_events WHERE status = 'scheduled' "
        "AND ($1::bigint IS NULL OR organizer_id = $1) ORDER BY starts_at LIMIT 100", organizer_id)


async def set_message(event_id: int, channel_id: int, message_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET channel_id = $2, message_id = $3 WHERE id = $1",
                             event_id, channel_id, message_id)


TRANSCRIPT_DAYS = 90  # durée de garde d'une transcription (comme les messages des salons loués)


async def save_transcript(event_id: int, entries: list) -> None:
    """Transcription du fil, écrite AVANT la suppression du fil (le fil reste noté tant qu'il existe)."""
    await db_manager.execute(
        "UPDATE community_events SET transcript = $2::jsonb, transcript_at = now() WHERE id = $1",
        event_id, json.dumps(entries, ensure_ascii=False))


async def clear_thread(event_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET thread_id = NULL WHERE id = $1", event_id)


async def purge_transcripts() -> None:
    await db_manager.execute(
        "UPDATE community_events SET transcript = NULL "
        "WHERE transcript IS NOT NULL AND transcript_at < now() - make_interval(days => $1)", TRANSCRIPT_DAYS)


async def events_role_ids() -> list[int]:
    """Rôles Discord qui ont le droit de site ``events.manage``."""
    rows = await db_manager.fetch(
        "SELECT DISTINCT discord_role_id FROM site_permissions WHERE permission = $1", PERMISSION)
    return [r["discord_role_id"] for r in rows]


async def set_announce_channel(channel_id: int) -> None:
    await db_manager.execute(
        "INSERT INTO community_event_config (announce_channel_id) "
        "SELECT $1 WHERE NOT EXISTS (SELECT 1 FROM community_event_config)", channel_id)
    await db_manager.execute("UPDATE community_event_config SET announce_channel_id = $1", channel_id)


async def set_thread(event_id: int, thread_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET thread_id = $2 WHERE id = $1", event_id, thread_id)


async def set_voice(event_id: int, channel_id: int) -> bool:
    return await _did(
        "UPDATE community_events SET voice_channel_id = $2 WHERE id = $1 AND voice_channel_id IS NULL "
        "AND status = 'scheduled' RETURNING id", event_id, channel_id)


async def clear_voice(event_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET voice_channel_id = NULL WHERE id = $1", event_id)


async def by_voice(channel_id: int):
    return _event(await db_manager.fetchrow(
        "SELECT * FROM community_events WHERE voice_channel_id = $1 AND status = 'scheduled'", channel_id))


async def claim_start(event_id: int) -> bool:
    return await _did("UPDATE community_events SET start_announced = TRUE "
                      "WHERE id = $1 AND NOT start_announced RETURNING id", event_id)


async def claim_warning(event_id: int) -> bool:
    return await _did("UPDATE community_events SET warned = TRUE WHERE id = $1 AND NOT warned RETURNING id",
                      event_id)


async def release_warning(event_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET warned = FALSE WHERE id = $1", event_id)


async def update(event_id: int, title, description, game_key, starts_at, ends_at, capacity) -> None:
    """Un nouvel horaire réarme l'avertissement de fermeture et la mention du début."""
    await db_manager.execute(
        "UPDATE community_events SET title = $2, description = $3, game_key = $4, capacity = $7, "
        "warned = warned AND ends_at = $6, start_announced = start_announced AND starts_at = $5, "
        "starts_at = $5, ends_at = $6 WHERE id = $1 AND status = 'scheduled'",
        event_id, title, description, game_key, starts_at, ends_at, capacity)


async def extend(event_id: int, ends_at) -> None:
    await db_manager.execute("UPDATE community_events SET ends_at = $2, warned = FALSE WHERE id = $1",
                             event_id, ends_at)


async def cancel(event_id: int) -> bool:
    return await _did("UPDATE community_events SET status = 'cancelled', closed_at = now() "
                      "WHERE id = $1 AND status = 'scheduled' RETURNING id", event_id)


async def close(event_id: int, closed_at, report: dict) -> bool:
    return await _did(
        "UPDATE community_events SET status = 'done', closed_at = $2, report = $3::jsonb "
        "WHERE id = $1 AND status = 'scheduled' RETURNING id", event_id, closed_at, json.dumps(report))


async def claim_report(event_id: int) -> bool:
    return await _did("UPDATE community_events SET report_published = TRUE "
                      "WHERE id = $1 AND status = 'done' AND NOT report_published RETURNING id", event_id)


async def release_report(event_id: int) -> None:
    await db_manager.execute("UPDATE community_events SET report_published = FALSE WHERE id = $1", event_id)


async def signup(event_id: int, user_id: int, answer: str) -> str:
    return await db_manager.fetchval("SELECT community_event_signup($1, $2, $3)", event_id, user_id, answer)


async def signups(event_id: int) -> list:
    return await db_manager.fetch(
        "SELECT user_id, answer, signed_at, yes_at FROM community_event_signups "
        "WHERE event_id = $1 ORDER BY signed_at, user_id", event_id)


async def sent_reminders(event_id: int) -> set:
    rows = await db_manager.fetch("SELECT user_id, kind FROM community_event_reminders WHERE event_id = $1",
                                  event_id)
    return {(r["user_id"], r["kind"]) for r in rows}


async def claim_reminder(event_id: int, user_id: int, kind: str) -> bool:
    """Noté AVANT l'envoi : au pire un rappel perdu, jamais deux."""
    return await _did(
        "INSERT INTO community_event_reminders (event_id, user_id, kind) VALUES ($1, $2, $3) "
        "ON CONFLICT DO NOTHING RETURNING user_id", event_id, user_id, kind)


async def notify_start(event_id: int, user_id: int, title: str, description: str) -> None:
    """Trace et notification en une seule requête (un membre inconnu de la base n'a que la trace)."""
    await db_manager.execute(
        "WITH claimed AS (INSERT INTO community_event_reminders (event_id, user_id, kind) "
        "VALUES ($1, $2, 'start') ON CONFLICT DO NOTHING RETURNING user_id) "
        "INSERT INTO user_notifications (user_id, type, title, description, related_id) "
        "SELECT c.user_id, 'community_event', $3, $4, $1 FROM claimed c "
        "WHERE EXISTS (SELECT 1 FROM user_voice_data u WHERE u.user_id = c.user_id)",
        event_id, user_id, title[:255], description)


async def presence(event_id: int) -> list:
    return await db_manager.fetch(
        "SELECT user_id, joined_at, left_at FROM community_event_presence WHERE event_id = $1", event_id)


async def open_presence(event_id: int, user_id: int, at) -> None:
    await db_manager.execute(
        "INSERT INTO community_event_presence (event_id, user_id, joined_at) "
        "SELECT e.id, $2, $3 FROM community_events e WHERE e.id = $1 AND e.status = 'scheduled' "
        "AND $3 < e.ends_at ON CONFLICT (event_id, user_id) WHERE left_at IS NULL DO NOTHING",
        event_id, user_id, at)


async def close_presence(event_id: int, user_id: int | None, at) -> None:
    """Referme la présence d'un membre, ou toutes (``user_id`` None), au plus tard à la fin de plage."""
    await db_manager.execute(
        "UPDATE community_event_presence p SET left_at = GREATEST(p.joined_at, LEAST($3, e.ends_at)) "
        "FROM community_events e WHERE e.id = p.event_id AND p.event_id = $1 AND p.left_at IS NULL "
        "AND ($2::bigint IS NULL OR p.user_id = $2)", event_id, user_id, at)


async def games() -> list:
    return await db_manager.fetch(
        "SELECT key, name FROM site_games WHERE active AND NOT archived ORDER BY position")
