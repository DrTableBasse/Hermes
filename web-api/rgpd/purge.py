"""Moteur de la purge RGPD : qui purger, quand, et l'application membre par membre.

Design : ``docs/superpowers/specs/2026-12-08-purge-rgpd-design.md``. Règles par colonne :
``purge_rules.py`` ; application d'un membre : ``purge_handlers.py``.

- Étape 1 : 2 ans après le départ (``left_at``). Tout est effacé ou anonymisé sauf les sanctions ; la ligne
  ``user_voice_data`` est réduite. Étape 2 : 3 ans, sanctions puis ligne effacées (suspendue tant que le
  membre est banni sur Discord).
- Jamais de purge si le bot refuse ou ne répond pas, ou si son dernier battement a plus de 5 minutes.
- Un membre que Discord dit présent est épargné et son ``left_at`` remis à NULL.
- Une transaction par membre, qui commence par verrouiller sa ligne et revérifier qu'il est toujours parti.
- ``apply=False`` (essai) : mêmes requêtes dans une transaction annulée ; rien n'est écrit, aucun fichier supprimé.
"""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import database
from bot_client import bot_post
from rgpd import purge_handlers as handlers
from rgpd.purge_handlers import Ctx, Skip

logger = logging.getLogger(__name__)

HEARTBEAT_MAX_AGE = timedelta(minutes=5)
BATCH = 500           # limite de /members/present
BOT_TIMEOUT_S = 30.0


@dataclass
class Candidate:
    user_id: int
    username: Optional[str]      # None à l'étape 2 (ligne réduite) et pour un orphelin
    left_at: datetime
    stage: Literal[1, 2]
    orphan: bool


@dataclass
class Report:
    stage1: int = 0
    stage2: int = 0
    skipped: list[tuple[int, str]] = field(default_factory=list)
    rows: dict[str, int] = field(default_factory=dict)
    homonyms: int = 0               # mentions d'un homonyme écartées (comptées, jamais effacées)
    aborted: Optional[str] = None   # "bot" | "battement" : rien n'a été effacé


class _Rollback(Exception):
    """Fin d'un essai : on annule la transaction après avoir joué toutes les requêtes."""


# ── Candidats ─────────────────────────────────────────────────────────────────

_MEMBERS_SQL = """
    SELECT user_id, username, left_at, purged_at FROM user_voice_data
     WHERE is_member = FALSE AND left_at IS NOT NULL
       AND ((purged_at IS NULL AND left_at < $1::timestamptz - interval '2 years')
         OR (purged_at IS NOT NULL AND left_at < $1::timestamptz - interval '3 years'))
     ORDER BY left_at, user_id"""

# Identifiants sans ligne user_voice_data (anciens de la v1, comptes du site jamais vus sur le serveur) :
# (table, colonne identifiant, expression de date). La date retenue est la plus récente de toutes leurs lignes.
_DISCORD_ID = ("CASE WHEN u.\"discordId\" ~ '^[0-9]{1,19}$' THEN CASE WHEN u.\"discordId\"::numeric <= "
               "9223372036854775807 THEN u.\"discordId\"::numeric::bigint END END")
_ORPHAN_SOURCES: list[tuple[str, str, str]] = [
    ("activity_daily", "user_id", "day::timestamptz"),
    ("ad_requests", "user_id", "GREATEST(created_at, decided_at)"),
    ("admin_logs", "target_id", "created_at"),
    ("appeals", "user_id", "GREATEST(opened_at, decided_at)"),
    ("article_comments", "user_id", "created_at"),
    ("article_votes", "user_id", "created_at"),
    ("comment_votes", "user_id", "created_at"),
    ("articles", "author_id", "created_at"),
    ("automod_cases", "user_id", "GREATEST(opened_at, decided_at)"),
    ("automod_logs", "user_id", "created_at"),
    ("birthday_changes", "user_id", "changed_at"),
    ("birthday_payouts", "user_id", "paid_at"),
    ("birthdays", "user_id", "updated_at"),
    ("bump_reminder_subscribers", "user_id", "created_at"),
    ("community_event_presence", "user_id", "joined_at"),
    ("community_event_reminders", "user_id", "sent_at"),
    ("community_event_signups", "user_id", "signed_at"),
    ("community_events", "organizer_id", "created_at"),
    ("endorsements", "from_user_id", "created_at"),
    ("endorsements", "to_user_id", "created_at"),
    ("gallery_items", "author_id", "created_at"),
    ("invite_codes", "inviter_id", "updated_at"),
    ("invite_uses", "inviter_id", "joined_at"),
    ("invite_uses", "invitee_id", "joined_at"),
    ("leaderboard_snapshots", "user_id", "created_at"),
    ("lfg_joins", "user_id", "joined_at"),
    ("lfg_posts", "user_id", "created_at"),
    ("member_checks", "user_id", "GREATEST(created_at, decided_at)"),
    ("member_tenure", "user_id", "recorded_at"),
    ("push_subscriptions", "user_id", "created_at"),
    ("quest_payouts", "user_id", "week_start::timestamptz"),
    ("shop_purchases", "user_id", "created_at"),
    ("staff_profiles", "user_id", "updated_at"),
    ("suggestions", "user_id", "created_at"),
    ("tenure_milestones", "user_id", "recorded_at"),
    ("tickets", "user_id", "GREATEST(created_at, closed_at, last_activity_at)"),
    ("user_achievements", "user_id", "unlocked_at"),
    ("user_bump_stats", "user_id", "updated_at"),
    ("user_command_stats", "user_id", "last_used"),
    ("user_invite_stats", "user_id", "updated_at"),
    ("user_message_stats", "user_id", "updated_at"),
    ("user_message_streaks", "user_id", "updated_at"),
    ("user_notifications", "user_id", "created_at"),
    ("user_quest_progress", "user_id", "completed_at"),
    ("user_reputation", "user_id", "updated_at"),
    ("user_sessions", "user_id", "created_at"),
    ("user_streaks", "user_id", "updated_at"),
    ("user_voice_channels", "user_id", "first_visit"),
    ("user_xp", "user_id", "updated_at"),
    ("voice_rental_bans", "user_id", "created_at"),
    ("voice_rentals", "user_id", "GREATEST(created_at, ended_at)"),
    ("wafi_events", "winner_id", "closes_at"),
    ("wafi_ledger", "user_id", "created_at"),
    ("wafi_stakes s JOIN wafi_events e ON e.id = s.event_id", "s.user_id", "e.closes_at"),
    ("warn", "user_id", "to_timestamp(create_time)"),
]


# Tables dont l'identifiant de membre n'a aucune date d'activité : elles révèlent un orphelin, jamais sa date.
_UNDATED_SOURCES: list[tuple[str, str]] = [
    ("push_preferences", "user_id"),
    ("suggestion_votes", "user_id"),
    ("wallets", "user_id"),
]


def _orphan_union() -> str:
    parts = [f"SELECT {col}::bigint AS uid, {ts} AS ts FROM {table}" for table, col, ts in _ORPHAN_SOURCES]
    parts += [f"SELECT {col}::bigint AS uid, NULL::timestamptz AS ts FROM {table}" for table, col in _UNDATED_SOURCES]
    # Compte du site : sa date et celle de ses sessions (dernière connexion).
    parts.append(
        f'SELECT {_DISCORD_ID} AS uid, GREATEST(u."createdAt", u."updatedAt", '
        '(SELECT MAX(s."updatedAt") FROM session s WHERE s."userId" = u.id), '
        '(SELECT MAX(s."createdAt") FROM session s WHERE s."userId" = u.id)) AS ts FROM "user" u')
    return ("FROM (" + " UNION ALL ".join(parts) + ") s "
            "WHERE uid IS NOT NULL AND NOT EXISTS (SELECT 1 FROM user_voice_data v WHERE v.user_id = s.uid) "
            "GROUP BY uid ")


def _orphans_sql() -> str:
    return ("SELECT uid, MAX(ts) AS last, "
            "CASE WHEN MAX(ts) < $1::timestamptz - interval '3 years' THEN 2 ELSE 1 END AS stage "
            + _orphan_union() + "HAVING MAX(ts) < $1::timestamptz - interval '2 years' ORDER BY 2, 1")


async def undated_orphans() -> list[int]:
    """Identifiants sans ligne ``user_voice_data`` et sans aucune date : jamais candidats, à traiter à la main."""
    rows = await database.fetch("SELECT uid " + _orphan_union() + "HAVING MAX(ts) IS NULL ORDER BY uid")
    return [r["uid"] for r in rows]


async def candidates(now: datetime) -> list[Candidate]:
    """Membres partis (étape 1 si ``purged_at`` est NULL, sinon étape 2 à 3 ans) et orphelins (date = la plus
    récente de leurs lignes ; sans date : jamais candidats)."""
    found = [Candidate(r["user_id"], None if r["purged_at"] else r["username"], r["left_at"],
                       2 if r["purged_at"] else 1, False)
             for r in await database.fetch(_MEMBERS_SQL, now)]
    for r in await database.fetch(_orphans_sql(), now):
        found.append(Candidate(r["uid"], None, r["last"], r["stage"], True))
    return found


# ── États non finaux ──────────────────────────────────────────────────────────

async def blockers(conn, user_id: int) -> list[str]:
    """Raisons de ne pas purger aujourd'hui (le membre est repris au passage suivant)."""
    row = await conn.fetchrow(
        "SELECT EXISTS (SELECT 1 FROM tickets WHERE user_id = $1 "
        "                AND (status = 'open' OR (status = 'closed' AND channel_deleted_at IS NULL "
        "                    AND closed_at IS NOT NULL AND closed_at > now() - interval '7 days'))) "
        "AS ticket_ouvert, "
        "EXISTS (SELECT 1 FROM ad_requests WHERE user_id = $1 "
        "         AND status IN ('pending', 'publishing')) AS publicite_en_attente, "
        "EXISTS (SELECT 1 FROM wafi_stakes s JOIN wafi_events e ON e.id = s.event_id "
        "         WHERE s.user_id = $1 AND e.status = 'open') AS mise_ouverte, "
        "EXISTS (SELECT 1 FROM voice_rentals WHERE user_id = $1 AND status <> 'ended') AS location_en_cours, "
        "EXISTS (SELECT 1 FROM automod_cases WHERE user_id = $1 AND status = 'open') AS cas_ouvert, "
        "EXISTS (SELECT 1 FROM appeals WHERE user_id = $1 AND status = 'open') AS contestation_ouverte, "
        "EXISTS (SELECT 1 FROM community_events WHERE organizer_id = $1 "
        "         AND status = 'scheduled') AS evenement_a_venir", user_id)
    return [name for name, blocked in dict(row or {}).items() if blocked]


# ── Un membre ─────────────────────────────────────────────────────────────────

_WALLET_SKIP = {"open_stake": "mise_ouverte", "pending_ad": "publicite_en_attente"}


def _still_due(row, c: Candidate) -> bool:
    """Le membre est-il toujours dans l'état où le passage l'a vu ? (retour, nouveau départ, étape déjà faite)"""
    if c.orphan:
        return row is None
    if row is None or row["is_member"] or row["left_at"] != c.left_at:
        return False
    return (row["purged_at"] is None) == (c.stage == 1)


async def purge_member(conn, c: Candidate, apply: bool) -> dict[str, int]:
    """Purge un membre dans sa propre transaction ; renvoie les lignes touchées par table.

    Lève ``Skip(raison)`` (transaction annulée, rien d'effacé) s'il est revenu ou dans un état non final.
    ``apply=False`` : mêmes requêtes, transaction annulée à la fin. Les fichiers de galerie ne sont supprimés
    qu'après le commit."""
    ctx = None
    try:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT is_member, left_at, purged_at, username, nickname FROM user_voice_data "
                "WHERE user_id = $1 FOR UPDATE", c.user_id)
            if not _still_due(row, c):
                raise Skip("revenu")
            reasons = await blockers(conn, c.user_id)
            if reasons:
                raise Skip(",".join(reasons))
            # Les noms sont lus avant que la ligne soit réduite : les règles « name » en ont besoin.
            names, discarded = [str(c.user_id)], 0
            if c.stage == 1:
                names, discarded = await handlers.resolve_names(conn, c.user_id, row)
            ctx = Ctx(c.user_id, c.stage, names, orphan=c.orphan, left_at=c.left_at)
            if discarded:
                ctx.counts[handlers.HOMONYMES] = discarded
            status = await handlers.wallet(conn, ctx)
            if status != "ok":
                if status in _WALLET_SKIP:
                    raise Skip(_WALLET_SKIP[status])
                raise RuntimeError(f"wafi_forget a répondu {status!r}")
            await handlers.apply_rules(conn, ctx)
            if not apply:
                raise _Rollback
    except _Rollback:
        return ctx.counts
    if ctx.files:
        await asyncio.to_thread(handlers.delete_files, ctx.files)
    return ctx.counts


# ── Passage ───────────────────────────────────────────────────────────────────

async def _heartbeat_ok() -> bool:
    last = await database.fetchval("SELECT MAX(minute) FROM bot_heartbeats")
    return last is not None and datetime.now(timezone.utc) - last <= HEARTBEAT_MAX_AGE


async def _ask_bot(ids: list[int]) -> Optional[tuple[set[int], set[int]]]:
    """Présents et bannis parmi ``ids`` (lots de 500). ``None`` si un lot est refusé : tout le passage s'arrête."""
    present: set[int] = set()
    banned: set[int] = set()
    for i in range(0, len(ids), BATCH):
        answer = await bot_post("/members/present", {"ids": ids[i:i + BATCH]}, timeout=BOT_TIMEOUT_S)
        if (not isinstance(answer, dict) or not isinstance(answer.get("present"), list)
                or not isinstance(answer.get("banned"), list)):
            return None
        present |= {int(x) for x in answer["present"]}
        banned |= {int(x) for x in answer["banned"]}
    return present, banned


async def run_once(now: datetime, apply: bool) -> Report:
    report = Report()
    if not await _heartbeat_ok():
        report.aborted = "battement"
        return report
    todo = await candidates(now)
    if not todo:
        return report
    answer = await _ask_bot(list(dict.fromkeys(c.user_id for c in todo)))
    if answer is None:
        report.aborted = "bot"
        return report
    present, banned = answer
    if apply and present:
        await database.execute(
            "UPDATE user_voice_data SET left_at = NULL WHERE user_id = ANY($1::bigint[]) AND is_member = FALSE",
            sorted(present))
    for c in todo:
        if c.user_id in present:
            continue
        if c.stage == 2 and c.user_id in banned:
            report.skipped.append((c.user_id, "banni"))
            continue
        if not await _heartbeat_ok():
            report.aborted = "battement"
            return report
        try:
            async with database.get_conn() as conn:
                counts = await purge_member(conn, c, apply)
        except Skip as skip:
            report.skipped.append((c.user_id, skip.reason))
            continue
        except Exception:  # un membre en erreur ne bloque pas les autres
            logger.exception("Purge RGPD : erreur sur un membre (étape %s), transaction annulée", c.stage)
            report.skipped.append((c.user_id, "erreur"))
            continue
        report.homonyms += counts.pop(handlers.HOMONYMES, 0)
        for table, n in counts.items():
            report.rows[table] = report.rows.get(table, 0) + n
        if c.orphan and not sum(counts.values()):
            continue  # orphelin sans rien d'autre à effacer (il ne reste que ses sanctions)
        if c.stage == 1:
            report.stage1 += 1
        else:
            report.stage2 += 1
    return report
