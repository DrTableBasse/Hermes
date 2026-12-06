"""Rapport hebdomadaire de modération : statistiques de la semaine et embed."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from utils.core.database import db_manager
from utils.core.embed_style import Colors, hermes_embed

_RULE_LABELS = {"mot": "mots bloqués", "spam": "spam", "mentions": "mentions", "invitation": "invitations"}
_FIELD_LIMIT = 1024
_PARIS = ZoneInfo("Europe/Paris")
_STATUS_LABELS = {
    "open": "ouverts", "lifted": "mute levé", "kicked": "exclus", "closed": "clos",
    "accepted": "acceptées", "rejected": "refusées", "pending": "en attente", "approved": "approuvés",
    "left": "partis avant décision",
}


@dataclass
class ReportStats:
    week_start: date
    week_end: date
    infractions: dict[str, int] = field(default_factory=dict)
    top_members: list[tuple[int, int]] = field(default_factory=list)
    cases: dict[str, int] = field(default_factory=dict)
    sanctions: dict[str, int] = field(default_factory=dict)
    appeals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, int] = field(default_factory=dict)


def week_bounds(now: datetime) -> tuple[date, date]:
    """Les 7 jours qui précèdent le lundi de la semaine de ``now`` (le lundi suivant exclu)."""
    monday = now.date() - timedelta(days=now.weekday())
    return monday - timedelta(days=7), monday


async def claim_week(guild_id: int, week_start: date) -> bool:
    """Réserve l'envoi de la semaine du serveur ; faux si un rapport est déjà parti (ou en cours)."""
    won = await db_manager.fetchval(
        "INSERT INTO moderation_reports (guild_id, week_start) VALUES ($1, $2) "
        "ON CONFLICT (guild_id, week_start) DO NOTHING RETURNING week_start",
        guild_id, week_start,
    )
    return won is not None


async def release_week(guild_id: int, week_start: date) -> None:
    """Annule la réservation quand l'envoi a échoué, pour réessayer au prochain tour."""
    await db_manager.execute(
        "DELETE FROM moderation_reports WHERE guild_id = $1 AND week_start = $2", guild_id, week_start)


def _paris(day: date) -> datetime:
    """Minuit à Paris : les colonnes sont en TIMESTAMPTZ, une date nue serait lue dans le fuseau du process."""
    return datetime(day.year, day.month, day.day, tzinfo=_PARIS)


async def _counts(query: str, key: str, guild_id: int, start: date, end: date) -> dict:
    rows = await db_manager.fetch(query, guild_id, _paris(start), _paris(end))
    return {r[key]: int(r["n"]) for r in rows}


async def collect_stats(guild_id: int, start: date, end: date) -> ReportStats:
    window = "created_at >= $2 AND created_at < $3"
    infractions = await _counts(
        f"SELECT split_part(reason, ':', 1) AS rule, COUNT(*) AS n FROM automod_logs "
        f"WHERE guild_id = $1 AND action = 'delete' AND {window} GROUP BY rule ORDER BY n DESC",
        "rule", guild_id, start, end)
    top = await db_manager.fetch(
        "SELECT l.user_id, COUNT(*) AS n FROM automod_logs l "
        "WHERE l.guild_id = $1 AND l.action = 'delete' AND l.created_at >= $2 AND l.created_at < $3 "
        "GROUP BY l.user_id ORDER BY n DESC LIMIT 5", guild_id, _paris(start), _paris(end))
    cases = await _counts(
        "SELECT status, COUNT(*) AS n FROM automod_cases "
        "WHERE guild_id = $1 AND opened_at >= $2 AND opened_at < $3 GROUP BY status",
        "status", guild_id, start, end)
    # audit_events n'a pas de colonne serveur : le décompte vaut pour l'unique serveur de l'application.
    sanction_rows = await db_manager.fetch(
        "SELECT action, COUNT(*) AS n FROM audit_events "
        "WHERE kind = 'sanction' AND occurred_at >= $1 AND occurred_at < $2 "
        "GROUP BY action ORDER BY n DESC",
        _paris(start), _paris(end))
    sanctions = {r["action"]: int(r["n"]) for r in sanction_rows}
    appeals = await _counts(
        "SELECT status, COUNT(*) AS n FROM appeals "
        "WHERE guild_id = $1 AND opened_at >= $2 AND opened_at < $3 GROUP BY status",
        "status", guild_id, start, end)
    checks = await _counts(
        "SELECT status, COUNT(*) AS n FROM member_checks "
        "WHERE guild_id = $1 AND created_at >= $2 AND created_at < $3 GROUP BY status",
        "status", guild_id, start, end)
    return ReportStats(start, end, infractions, [(int(r["user_id"]), int(r["n"])) for r in top],
                       cases, sanctions, appeals, checks)


def _lines(counts: dict[str, int], labels: dict[str, str] | None = None) -> str:
    if not counts:
        return "Aucune."
    text = "\n".join(f"{(labels or {}).get(k, k)} : **{v}**" for k, v in counts.items())
    return text[:_FIELD_LIMIT]


def build_embed(stats: ReportStats):
    span = f"{stats.week_start:%d/%m} → {(stats.week_end - timedelta(days=1)):%d/%m}"
    total = sum(stats.infractions.values())
    embed = hermes_embed(
        title=f"Rapport de modération · {span}",
        description=(f"{total} infraction(s) automod cette semaine." if total else "Aucune infraction automod cette semaine."),
        color=Colors.BLUE,
    )
    embed.add_field(name="Infractions par règle", value=_lines(stats.infractions, _RULE_LABELS), inline=True)
    top = "\n".join(f"<@{uid}> : **{n}**" for uid, n in stats.top_members) or "Aucun."
    embed.add_field(name="Membres les plus touchés", value=top[:_FIELD_LIMIT], inline=True)
    embed.add_field(name="Cas automod (ouverts cette semaine)", value=_lines(stats.cases, _STATUS_LABELS), inline=False)
    embed.add_field(name="Sanctions manuelles", value=_lines(stats.sanctions), inline=True)
    embed.add_field(name="Contestations", value=_lines(stats.appeals, {**_STATUS_LABELS, "open": "en cours"}), inline=True)
    embed.add_field(name="Comptes signalés à l'arrivée", value=_lines(stats.checks, _STATUS_LABELS), inline=True)
    return embed
