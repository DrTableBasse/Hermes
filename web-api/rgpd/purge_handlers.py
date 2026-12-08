"""Application des règles de ``purge_rules.PURGE`` pour un membre, dans la transaction du moteur.

Aucune transaction ici : le moteur (``purge.py``) ouvre, verrouille la ligne du membre puis appelle
``apply_rules``. Les noms de tables et de colonnes viennent de ``PURGE`` (constantes du dépôt), jamais
d'une saisie ; les valeurs passent toujours en paramètres.
"""
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime
from typing import Any, Optional

from rgpd.purge_rules import PURGE

logger = logging.getLogger(__name__)

# Pseudo mis à la place de celui d'un membre dont la ligne est réduite (étape 1) : ``username`` est NOT NULL.
REDUCED_NAME = "Ancien membre"
# Clé du rapport : noms écartés parce qu'une autre personne les porte (jamais effacés).
HOMONYMES = "homonymes_ecartes"


class Skip(Exception):
    """Le membre n'est pas purgé aujourd'hui (état non final, retour…) ; la transaction est annulée."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Ctx:
    """Un membre en cours de purge. ``names`` : pseudo, surnom, nom du compte du site et identifiant en
    texte, lus AVANT la réduction de sa ligne (étape 1) ; à l'étape 2 : l'identifiant seulement."""
    uid: int
    stage: int
    names: list[str]
    counts: dict[str, int] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)  # fichiers de galerie, supprimés après le commit
    orphan: bool = False                            # sans ligne user_voice_data : l'étape 1 en crée une, réduite
    left_at: Optional[datetime] = None              # date de départ retenue (celle de l'orphelin, à figer)


def count(status: Any) -> int:
    """Nombre de lignes d'une réponse ``execute`` (« DELETE 3 », « UPDATE 2 ») ; 0 sinon."""
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


def _add(ctx: Ctx, table: str, n: int) -> None:
    if n > 0:
        ctx.counts[table] = ctx.counts.get(table, 0) + n


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _plan() -> dict[str, list[tuple[str, str]]]:
    plan: dict[str, list[tuple[str, str]]] = {}
    for table, rules in PURGE.items():
        for column, rule in rules.items():
            kind = "custom" if rule.startswith("custom:") else rule
            plan.setdefault(kind, []).append((table, column))
    return plan


_PLAN = _plan()


# ── Règles simples ────────────────────────────────────────────────────────────

async def _delete(conn, ctx: Ctx, kind: str) -> None:
    for table, column in _PLAN.get(kind, []):
        status = await conn.execute(f"DELETE FROM {_q(table)} WHERE {_q(column)} = $1", ctx.uid)
        _add(ctx, table, count(status))


async def _null_id(conn, ctx: Ctx, kind: str) -> None:
    """``anonymize`` et ``staff`` : la colonne passe à NULL, la ligne reste."""
    for table, column in _PLAN.get(kind, []):
        status = await conn.execute(
            f"UPDATE {_q(table)} SET {_q(column)} = NULL WHERE {_q(column)} = $1", ctx.uid)
        _add(ctx, table, count(status))


async def resolve_names(conn, uid: int, row) -> tuple[list[str], int]:
    """Noms qui désignent le membre pour les règles ``name`` : l'identifiant en texte toujours ; pseudo Discord,
    surnom et nom du compte du site seulement si personne d'autre ne les porte (un pseudo d'avant les pseudos
    uniques peut égaler celui d'un autre : l'homonyme ne perd pas son nom). Renvoie (noms, noms écartés)."""
    names = [str(uid)]
    weak = [row["username"]] if row is not None else []
    weak += [r["name"] for r in await conn.fetch('SELECT name FROM "user" WHERE "discordId" = $1', str(uid))]
    if row is not None:
        weak.append(row["nickname"])
    weak = [n for n in dict.fromkeys(weak) if n and n not in names]
    taken = {r["n"] for r in await conn.fetch(
        "SELECT n FROM (SELECT username AS n FROM user_voice_data WHERE user_id <> $1 "
        "UNION SELECT nickname FROM user_voice_data WHERE user_id <> $1 "
        'UNION SELECT name FROM "user" WHERE "discordId" IS DISTINCT FROM $2) t WHERE n = ANY($3::text[])',
        uid, str(uid), weak)}
    kept = [n for n in weak if n not in taken]
    return names + kept, len(weak) - len(kept)


async def _null_names(conn, ctx: Ctx) -> None:
    """``name`` : texte égal à un nom du membre (jamais comparé à un BIGINT). Dans ``admin_logs``, le nom de
    l'acteur n'est effacé que sur les lignes dont l'acteur est lui (ou inconnu), avant l'anonymisation de l'id."""
    for table, column in _PLAN.get("name", []):
        sql = f"UPDATE {_q(table)} SET {_q(column)} = NULL WHERE {_q(column)} = ANY($1::text[])"
        args: tuple = (ctx.names,)
        if (table, column) == ("admin_logs", "actor_name"):
            sql += " AND (actor_id = $2 OR actor_id IS NULL)"
            args = (ctx.names, ctx.uid)
        _add(ctx, table, count(await conn.execute(sql, *args)))


# ── Handlers ``custom:<nom>`` ─────────────────────────────────────────────────

async def wallet(conn, ctx: Ctx) -> str:
    """Pièces : ``wafi_forget`` (SQL). Renvoie son statut ; rien n'est modifié tant qu'il n'est pas « ok »."""
    row = await conn.fetchrow(
        "SELECT (SELECT count(*) FROM wallets WHERE user_id = $1) AS wallets, "
        "(SELECT count(*) FROM wafi_ledger WHERE user_id = $1) AS wafi_ledger, "
        "(SELECT count(*) FROM wafi_stakes WHERE user_id = $1) AS wafi_stakes, "
        "(SELECT count(*) FROM birthday_payouts WHERE user_id = $1) AS birthday_payouts", ctx.uid)
    status = await conn.fetchval("SELECT wafi_forget($1)", ctx.uid)
    if status == "ok":
        for table, n in dict(row or {}).items():
            _add(ctx, table, n)
    return status


async def user_account(conn, ctx: Ctx) -> None:
    """Compte du site : ``user`` par ``discordId`` ; ``session`` et ``account`` partent en cascade."""
    row = await conn.fetchrow(
        'SELECT (SELECT count(*) FROM session s JOIN "user" u ON u.id = s."userId" WHERE u."discordId" = $1) '
        'AS session, (SELECT count(*) FROM account a JOIN "user" u ON u.id = a."userId" '
        'WHERE u."discordId" = $1) AS account', str(ctx.uid))
    status = await conn.execute('DELETE FROM "user" WHERE "discordId" = $1', str(ctx.uid))
    deleted = count(status)
    _add(ctx, "user", deleted)
    if deleted:
        for table, n in dict(row or {}).items():
            _add(ctx, table, n)


async def gallery(conn, ctx: Ctx) -> None:
    """Lignes de galerie du membre ; les fichiers sont supprimés par le moteur après le commit."""
    rows = await conn.fetch("DELETE FROM gallery_items WHERE author_id = $1 RETURNING file_name", ctx.uid)
    _add(ctx, "gallery_items", len(rows))
    ctx.files += [r["file_name"] for r in rows if r["file_name"]]


def delete_files(names: list[str]) -> None:
    """Fichiers de galerie (même dossier que les routes web-api) ; un fichier absent n'est pas une erreur."""
    folder = Path(os.getenv("MEDIA_DIR", "/app/media")) / "gallery"
    for name in names:
        try:
            # .name : le nom vient de la base, jamais un chemin hors du dossier.
            (folder / Path(name).name).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Purge RGPD : fichier de galerie non supprimé (%s)", exc)


def scrub_json(value, uid: int, names: set[str]):
    """Retire l'identifiant et les pseudos d'un JSON : éléments de liste, valeurs et clés de dictionnaire."""
    def is_ref(v) -> bool:
        return (isinstance(v, int) and not isinstance(v, bool) and v == uid) or (isinstance(v, str) and v in names)

    if isinstance(value, list):
        return [scrub_json(v, uid, names) for v in value if not is_ref(v)]
    if isinstance(value, dict):
        return {k: (None if is_ref(v) else scrub_json(v, uid, names)) for k, v in value.items() if k not in names}
    if isinstance(value, str):
        for mention in (f"<@{uid}>", f"<@!{uid}>"):
            value = value.replace(mention, "")
    return value


async def event_report(conn, ctx: Ctx) -> None:
    rows = await conn.fetch(
        "SELECT id, report FROM community_events WHERE report IS NOT NULL "
        "AND EXISTS (SELECT 1 FROM unnest($1::text[]) n WHERE strpos(report::text, n) > 0)", ctx.names)
    names = set(ctx.names)
    for row in rows:
        report = json.loads(row["report"]) if isinstance(row["report"], str) else row["report"]
        clean = scrub_json(report, ctx.uid, names)
        if clean != report:
            await conn.execute("UPDATE community_events SET report = $2::jsonb WHERE id = $1",
                               row["id"], json.dumps(clean))
            _add(ctx, "community_events", 1)


_SANCTION_CHANNELS = (
    "SELECT ticket_channel_id FROM automod_cases WHERE ticket_channel_id IS NOT NULL "
    "UNION SELECT ticket_channel_id FROM appeals WHERE ticket_channel_id IS NOT NULL")


async def sanction_ticket(conn, ctx: Ctx) -> None:
    """Tickets du membre : ceux d'un cas automod ou d'une contestation partent à l'étape 2, les autres
    à l'étape 1 (l'étape 2 supprime tout ce qui reste)."""
    if ctx.stage == 1:
        sql = f"DELETE FROM tickets WHERE user_id = $1 AND channel_id NOT IN ({_SANCTION_CHANNELS})"
    else:
        sql = "DELETE FROM tickets WHERE user_id = $1"
    _add(ctx, "tickets", count(await conn.execute(sql, ctx.uid)))


async def member_check(conn, ctx: Ctx) -> None:
    """Vérifications d'arrivée : le statut ``kicked`` est une sanction (étape 2), le reste part à l'étape 1."""
    sql = "DELETE FROM member_checks WHERE user_id = $1"
    if ctx.stage == 1:
        sql += " AND status <> 'kicked'"
    _add(ctx, "member_checks", count(await conn.execute(sql, ctx.uid)))


async def member_row(conn, ctx: Ctx) -> None:
    """``user_voice_data`` : réduite à l'étape 1 (identifiant, départ, présence), supprimée à l'étape 2."""
    if ctx.stage == 1 and ctx.orphan:
        # Un orphelin n'a pas de ligne : on en crée une réduite qui fige sa date de départ. Sans elle, la date
        # serait recalculée chaque jour d'après ses lignes restantes (une vieille sanction) et l'étape 2 viendrait
        # trop tôt. Rien n'est compté : ce n'est pas une ligne effacée. Un retour la remet à NULL (sync_member).
        await conn.execute(
            "INSERT INTO user_voice_data (user_id, username, is_member, left_at, purged_at) "
            "VALUES ($1, $2, FALSE, $3, now()) ON CONFLICT (user_id) DO NOTHING",
            ctx.uid, REDUCED_NAME, ctx.left_at)
        return
    if ctx.stage == 1:
        status = await conn.execute(
            "UPDATE user_voice_data SET username = $2, nickname = NULL, discord_avatar = NULL, total_time = 0, "
            "last_seen = NULL, longest_session_minutes = 0, total_voice_sessions = 0, "
            "unique_voice_channels_count = 0, voice_night_minutes = 0, voice_morning_minutes = 0, "
            "consecutive_voice_days = 0, max_streak_days = 0, last_voice_date = NULL, purged_at = now() "
            "WHERE user_id = $1", ctx.uid, REDUCED_NAME)
    else:
        status = await conn.execute("DELETE FROM user_voice_data WHERE user_id = $1", ctx.uid)
    _add(ctx, "user_voice_data", count(status))


# ── Ordre d'application ───────────────────────────────────────────────────────

async def apply_rules(conn, ctx: Ctx) -> None:
    """Règles du membre, sans le contrôle des états non finaux ni les pièces (déjà faits par le moteur).

    Étape 1 : données propres, anonymisation, noms ; l'étape 2 rejoue tout cela (rien ne doit rester) puis
    supprime les sanctions (les tickets de sanction avant les cas et contestations qui les désignent) et,
    en dernier, la ligne du membre."""
    await user_account(conn, ctx)
    await gallery(conn, ctx)
    await event_report(conn, ctx)
    await member_check(conn, ctx)
    await sanction_ticket(conn, ctx)
    await _delete(conn, ctx, "delete")
    await _null_id(conn, ctx, "anonymize")
    await _null_names(conn, ctx)   # avant « staff » : admin_logs.actor_name se décide d'après actor_id
    await _null_id(conn, ctx, "staff")
    if ctx.stage == 2:
        await _delete(conn, ctx, "sanction")
    await member_row(conn, ctx)
