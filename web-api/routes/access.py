"""Gestion des droits du site par rôle Discord, avec anti-escalade (étape 2, tâche 4).

Règles (§4.1) : sauf le propriétaire du serveur, l'acteur ne modifie que les rôles **strictement
sous** son rôle le plus haut et n'accorde ni ne retire un droit qu'il ne possède pas lui-même.
Les détenteurs d'``admin_role`` y sont soumis (``is_admin`` leur donne seulement tous les droits).
"""
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

import database as db
from actor_rank import actor_rank, outranks
from limiter import limiter
from middleware.auth_middleware import get_current_user, require_permission
from permissions import PERMISSIONS
from routes import admin

router = APIRouter(prefix="/admin", tags=["access"])
logger = logging.getLogger(__name__)


class AccessUpdate(BaseModel):
    permissions: list[str]


class AccessBatch(BaseModel):
    """Un même jeu de droits pour plusieurs rôles : ``add`` l'ajoute à l'existant, ``replace`` le remplace."""
    role_ids: list[Annotated[str, StringConstraints(pattern=r"^\d{1,20}$")]] = Field(min_length=1, max_length=50)
    permissions: list[str] = Field(max_length=64)
    mode: Literal["add", "replace"]


def check_escalation(actor: dict, role_position: int, before: set[str], after: set[str]) -> str | None:
    """Message de refus, ou ``None`` si l'acteur peut passer le rôle de ``before`` à ``after``."""
    if actor["is_owner"]:
        return None
    if not outranks(actor, role_position):
        return "Ce rôle est au niveau du vôtre ou au-dessus : vous ne pouvez pas modifier ses accès"
    lacking = sorted((before ^ after) - set(actor["permissions"]))
    if lacking:
        return "Vous ne pouvez accorder ou retirer que des droits que vous possédez : " + ", ".join(lacking)
    return None


async def _roles() -> list[dict]:
    return (await admin._bot("get", "/discord/roles"))["roles"]


async def _current(role_id: int) -> set[str]:
    return {
        row["permission"]
        for row in await db.fetch("SELECT permission FROM site_permissions WHERE discord_role_id = $1", role_id)
    }


async def _write(role: dict, role_id: int, before: set[str], after: set[str], actor_id: int) -> list[str]:
    """Remplace les droits du rôle (une seule instruction atomique) et journalise."""
    new = sorted(after)
    # Retrait des absents et ajout des nouveaux, atomiques.
    await db.execute(
        """WITH removed AS (
               DELETE FROM site_permissions
               WHERE discord_role_id = $1 AND NOT (permission = ANY($2::text[]))
           )
           INSERT INTO site_permissions (discord_role_id, permission, granted_by)
           SELECT $1, p, $3 FROM unnest($2::text[]) AS p
           ON CONFLICT DO NOTHING""",
        role_id, new, actor_id,
    )
    await admin._log(
        "update", actor_id, target_id=role_id, target_name=role["name"],
        details={"role": role["name"], "before": sorted(before), "after": new},
    )
    return new


@router.get("/access")
async def get_access(user: dict = Depends(get_current_user)):
    require_permission(user, "permissions.manage")
    actor = await actor_rank(user)
    roles = await _roles()
    grants: dict[str, list[str]] = {}
    for row in await db.fetch(
        "SELECT discord_role_id, permission FROM site_permissions ORDER BY permission"
    ):
        if row["permission"] in PERMISSIONS:
            grants.setdefault(str(row["discord_role_id"]), []).append(row["permission"])
    return {
        "catalog": [{"key": k, "label": v} for k, v in PERMISSIONS.items()],
        "roles": [
            {
                "id": r["id"], "name": r["name"], "color": r["color"],
                "position": r["position"], "managed": r["managed"],
                "permissions": sorted(grants.get(r["id"], [])),
                "editable": outranks(actor, r["position"]),
            }
            for r in roles
        ],
        "actor": actor,
    }


@router.put("/access/batch")
@limiter.limit("10/minute")
async def put_access_batch(request: Request, body: AccessBatch, user: dict = Depends(get_current_user)):
    """Applique le même jeu de droits à plusieurs rôles, mêmes contrôles que ``PUT /access/{role_id}``.

    Chaque rôle est traité seul (une instruction atomique) : un rôle refusé ne bloque pas les
    autres, le rapport dit pour chacun ce qui a été fait."""
    require_permission(user, "permissions.manage")
    unknown = sorted(set(body.permissions) - set(PERMISSIONS))
    if unknown:
        raise HTTPException(status_code=422, detail="Droits inconnus : " + ", ".join(unknown))
    wanted = set(body.permissions)
    by_id = {r["id"]: r for r in await _roles()}
    actor = await actor_rank(user)
    results = []
    for rid in dict.fromkeys(body.role_ids):
        role = by_id.get(rid)
        if role is None:
            results.append({"id": rid, "name": None, "status": "not_found", "permissions": [],
                            "added": [], "removed": [], "error": "Rôle introuvable"})
            continue
        before = await _current(int(rid))
        after = before | wanted if body.mode == "add" else set(wanted)
        added, removed = sorted(after - before), sorted(before - after)
        item = {"id": rid, "name": role["name"], "added": added, "removed": removed, "error": None}
        refusal = check_escalation(actor, role["position"], before, after)
        if refusal:
            results.append({**item, "status": "refused", "permissions": sorted(before), "error": refusal})
        elif not added and not removed:
            results.append({**item, "status": "unchanged", "permissions": sorted(before)})
        else:
            try:
                new = await _write(role, int(rid), before, after, int(user["sub"]))
            except Exception:
                logger.exception("Droits du rôle %s : enregistrement en lot en échec", rid)
                results.append({**item, "status": "failed", "permissions": sorted(before),
                                "error": "Échec de l'enregistrement : l'état de ce rôle est à vérifier "
                                         "(rouvre la page) avant de recommencer"})
                continue
            results.append({**item, "status": "changed", "permissions": new})
    return {"results": results}


@router.put("/access/{role_id}")
async def put_access(role_id: int, body: AccessUpdate, user: dict = Depends(get_current_user)):
    require_permission(user, "permissions.manage")
    unknown = sorted(set(body.permissions) - set(PERMISSIONS))
    if unknown:
        raise HTTPException(status_code=422, detail="Droits inconnus : " + ", ".join(unknown))
    after = set(body.permissions)

    role = next((r for r in await _roles() if r["id"] == str(role_id)), None)
    if role is None:
        raise HTTPException(status_code=404, detail="Rôle introuvable")

    actor = await actor_rank(user)
    before = await _current(role_id)
    refusal = check_escalation(actor, role["position"], before, after)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    new = await _write(role, role_id, before, after, int(user["sub"]))
    return {"id": str(role_id), "permissions": new}
