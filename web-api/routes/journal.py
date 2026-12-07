"""Journal du site : actions faites depuis le site (``audit_events`` source ``site``), actions faites sur
Discord avec le bot (source ``hermes``, commandes et boutons/menus/formulaires) et requêtes (``site_requests``).

Actions : droit ``journal.view``. Requêtes (IP, user-agent, corps) et lien ``request_id`` des
actions : administrateurs seulement. Valeurs utilisateur toujours en paramètres SQL ; listes
fermées validées ; CSV protégé contre les formules.
"""
import csv
import io
import json
import time
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

import database as db
from middleware.auth_middleware import get_current_user, require_permission
from routes.audit import (
    CONFESSION_SQL, CSV_HEADER, CSV_MAX_ROWS, PAGE_SIZE, PARIS, _event, _is_id, _like, _paris_midnight,
    _unprocessable, build_audit_filters, csv_cell,
)

router = APIRouter(prefix="/admin/journal", tags=["journal"])

METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
STATUS_CLASSES = {"2xx": (200, 300), "3xx": (300, 400), "4xx": (400, 500), "5xx": (500, 600)}
FACETS_TTL_S = 60
_facets_cache: dict = {}  # origine -> {"at": float, "value": dict}

# origine (paramètre ``origine``) -> (source forcée, types forcés ou None)
ORIGINS: dict[str, tuple[str, list[str] | None]] = {
    "site": ("site", None),
    "discord": ("hermes", ["command", "interaction"]),
}

REQUEST_CSV_HEADER = ["Date", "Méthode", "Chemin", "Route", "Requête", "Statut", "Durée (ms)",
                      "Utilisateur", "IP", "User-agent", "Corps"]

_ACTIONS_SELECT = """SELECT id, occurred_at, kind, action, source, actor_id, actor_name, target_id, target_name,
       channel_id, channel_name, success, details, request_id
FROM audit_events {where}
ORDER BY occurred_at DESC, id DESC
"""

_REQUESTS_SELECT = """SELECT r.id, r.occurred_at, r.method, r.path, r.route, r.query, r.status, r.duration_ms,
       r.user_id, COALESCE(v.nickname, v.username) AS user_name, r.ip, r.user_agent, r.body
FROM site_requests r
LEFT JOIN user_voice_data v ON v.user_id = r.user_id
{where}
ORDER BY r.occurred_at DESC, r.id DESC
"""


def _require_admin(user: dict) -> dict:
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Réservé aux administrateurs")
    return user


def _origin(value: str | None) -> str:
    origin = (value or "site").strip().lower()
    if origin not in ORIGINS:
        raise _unprocessable("« origine » doit valoir site ou discord")
    return origin


def _action_filters(request: Request, is_admin: bool) -> tuple[str, list]:
    params = dict(request.query_params)
    source, kinds = ORIGINS[_origin(params.get("origine"))]
    params["source"] = source  # jamais surchargé par l'appelant
    if kinds is not None:
        params["kind"] = ",".join(kinds)
    # La recherche couvre aussi les détails (options, champs, texte supprimé).
    return build_audit_filters(params, search_details=True, confessions_visible=is_admin)


def _action_row(r: Any, is_admin: bool) -> dict:
    e = _event(r)
    if is_admin:
        e["request_id"] = None if r["request_id"] is None else str(r["request_id"])
    return e


def _pages(total: int) -> int:
    return max(1, -(-total // PAGE_SIZE))


@router.get("/actions")
async def list_actions(request: Request, page: int = Query(1, ge=1), user: dict = Depends(get_current_user)):
    require_permission(user, "journal.view")
    is_admin = bool(user.get("is_admin"))
    where, args = _action_filters(request, is_admin)
    total = int(await db.fetchval(f"SELECT COUNT(*) FROM audit_events {where}", *args) or 0)
    n = len(args)
    rows = await db.fetch(
        _ACTIONS_SELECT.format(where=where) + f"LIMIT ${n + 1} OFFSET ${n + 2}",
        *args, PAGE_SIZE, (page - 1) * PAGE_SIZE,
    )
    return {"events": [_action_row(r, is_admin) for r in rows], "total": total,
            "page": page, "pages": _pages(total)}


@router.get("/actions/facets")
async def action_facets(origine: str = Query("site"), user: dict = Depends(get_current_user)):
    require_permission(user, "journal.view")
    is_admin = bool(user.get("is_admin"))
    origin = _origin(origine)
    source, kinds = ORIGINS[origin]
    now = time.monotonic()
    entry = _facets_cache.get(origin)
    if entry is not None and now - entry["at"] < FACETS_TTL_S:
        return _visible_actions(entry["value"], is_admin)
    scope = "source = $1 AND ($2::varchar[] IS NULL OR kind = ANY($2::varchar[]))"
    actions = await db.fetch(f"SELECT DISTINCT action FROM audit_events WHERE {scope} ORDER BY action", source, kinds)
    actors = await db.fetch(
        f"""SELECT DISTINCT ON (actor_id) actor_id AS id, actor_name AS name
           FROM audit_events
           WHERE {scope} AND actor_id IS NOT NULL AND actor_name IS NOT NULL AND NOT {CONFESSION_SQL}
           ORDER BY actor_id, occurred_at DESC""", source, kinds,
    )
    value = {
        "actions": [r["action"] for r in actions],
        "actors": sorted(({"id": str(a["id"]), "name": a["name"]} for a in actors),
                         key=lambda a: a["name"].lower()),
    }
    _facets_cache[origin] = {"at": now, "value": value}
    return _visible_actions(value, is_admin)


def _visible_actions(value: dict, is_admin: bool) -> dict:
    """Le cache est commun : « /confess » est retiré à la sortie pour les non-administrateurs."""
    if is_admin:
        return value
    return {**value, "actions": [a for a in value["actions"] if a != "/confess"]}


def _csv_response(buffer: io.StringIO, prefix: str) -> Response:
    stamp = datetime.now(PARIS).strftime("%Y%m%d")
    return Response(
        content=("﻿" + buffer.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{prefix}-{stamp}.csv"'},
    )


@router.get("/actions.csv")
async def export_actions_csv(request: Request, user: dict = Depends(get_current_user)):
    require_permission(user, "journal.view")
    is_admin = bool(user.get("is_admin"))
    where, args = _action_filters(request, is_admin)
    rows = await db.fetch(
        _ACTIONS_SELECT.format(where=where) + f"LIMIT ${len(args) + 1}", *args, CSV_MAX_ROWS,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for r in rows:
        e = _event(r)
        writer.writerow([
            r["occurred_at"].astimezone(PARIS).strftime("%Y-%m-%d %H:%M:%S"),
            csv_cell(e["kind"]), csv_cell(e["action"]), csv_cell(e["source"]),
            csv_cell(e["actor_name"] or e["actor_id"] or ""),
            csv_cell(e["target_name"] or e["target_id"] or ""),
            csv_cell(e["channel_name"] or e["channel_id"] or ""),
            "Oui" if e["success"] else "Non",
            csv_cell(json.dumps(e["details"], ensure_ascii=False, separators=(",", ":"))),
        ])
    prefix = "journal-discord" if _origin(request.query_params.get("origine")) == "discord" else "journal-site-actions"
    return _csv_response(buffer, prefix)


def build_request_filters(params: Any) -> tuple[str, list]:
    clauses: list[str] = []
    args: list[Any] = []

    def add(template: str, value: Any) -> None:
        args.append(value)
        clauses.append(template.format(n=len(args)))

    def get(name: str) -> str:
        return (params.get(name) or "").strip()

    if get("method"):
        method = get("method").upper()
        if method not in METHODS:
            raise _unprocessable(f"Valeur inconnue pour « method » : {get('method')}")
        add("r.method = ${n}", method)
    if get("route"):
        add("r.route = ${n}", get("route"))
    if get("status"):
        bounds = STATUS_CLASSES.get(get("status").lower())
        if bounds is None:
            raise _unprocessable("« status » doit valoir 2xx, 3xx, 4xx ou 5xx")
        args.extend(bounds)
        clauses.append(f"(r.status >= ${len(args) - 1} AND r.status < ${len(args)})")
    failed = get("failed").lower()
    if failed not in ("", "true", "false"):
        raise _unprocessable("« failed » doit valoir true ou false")
    if failed == "true":
        add("r.status >= ${n}", 400)
    if get("request_id"):
        try:
            rid = uuid.UUID(get("request_id"))
        except ValueError:
            raise _unprocessable("« request_id » doit être un identifiant valide")
        add("r.id = ${n}", rid)
    value = get("user")
    if value:
        if _is_id(value):
            add("r.user_id = ${n}", int(value))
        else:
            add("COALESCE(v.nickname, v.username) ILIKE ${n}", _like(value))
    if get("from"):
        add("r.occurred_at >= ${n}", _paris_midnight("from", get("from")))
    if get("to"):
        add("r.occurred_at < ${n}", _paris_midnight("to", get("to"), plus_days=1))
    if get("q"):
        args.append(_like(get("q")))
        n = len(args)
        clauses.append(f"(r.path ILIKE ${n} OR r.route ILIKE ${n})")
    return ("WHERE " + " AND ".join(clauses) if clauses else ""), args


def _request(r: Any) -> dict:
    body = r["body"]
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    return {
        "id": str(r["id"]),
        "occurred_at": r["occurred_at"].isoformat(),
        "method": r["method"],
        "path": r["path"],
        "route": r["route"],
        "query": r["query"],
        "status": r["status"],
        "duration_ms": r["duration_ms"],
        "user_id": None if r["user_id"] is None else str(r["user_id"]),
        "user_name": r["user_name"],
        "ip": r["ip"],
        "user_agent": r["user_agent"],
        "body": body,
    }


@router.get("/requests")
async def list_requests(request: Request, page: int = Query(1, ge=1), user: dict = Depends(get_current_user)):
    _require_admin(user)
    where, args = build_request_filters(request.query_params)
    join = ""
    name = (request.query_params.get("user") or "").strip()
    if name and not _is_id(name):
        join = " LEFT JOIN user_voice_data v ON v.user_id = r.user_id"
    total = int(await db.fetchval(
        f"SELECT COUNT(*) FROM site_requests r{join} {where}",
        *args,
    ) or 0)
    n = len(args)
    rows = await db.fetch(
        _REQUESTS_SELECT.format(where=where) + f"LIMIT ${n + 1} OFFSET ${n + 2}",
        *args, PAGE_SIZE, (page - 1) * PAGE_SIZE,
    )
    return {"requests": [_request(r) for r in rows], "total": total, "page": page, "pages": _pages(total)}


@router.get("/requests.csv")
async def export_requests_csv(request: Request, user: dict = Depends(get_current_user)):
    _require_admin(user)
    where, args = build_request_filters(request.query_params)
    rows = await db.fetch(
        _REQUESTS_SELECT.format(where=where) + f"LIMIT ${len(args) + 1}", *args, CSV_MAX_ROWS,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(REQUEST_CSV_HEADER)
    for r in rows:
        e = _request(r)
        writer.writerow([
            r["occurred_at"].astimezone(PARIS).strftime("%Y-%m-%d %H:%M:%S"),
            csv_cell(e["method"]), csv_cell(e["path"]), csv_cell(e["route"] or ""),
            csv_cell(e["query"] or ""), e["status"], e["duration_ms"],
            csv_cell(e["user_name"] or e["user_id"] or ""),
            csv_cell(e["ip"] or ""), csv_cell(e["user_agent"] or ""),
            csv_cell(json.dumps(e["body"], ensure_ascii=False, separators=(",", ":")) if e["body"] is not None else ""),
        ])
    return _csv_response(buffer, "journal-site-requetes")
