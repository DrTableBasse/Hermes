import time
from collections import OrderedDict
from typing import Optional
from fastapi import Cookie, HTTPException
import database as db
import journal
from permissions import PERMISSIONS

_SESSION_QUERY = """
    SELECT u."discordId", u."isAdmin", u."isRedacteur", u."sitePermissions"
    FROM session s
    JOIN "user" u ON u.id = s."userId"
    WHERE s.token = $1 AND s."expiresAt" > NOW()
"""


def _note_identity(discord_id) -> None:
    """Pose l'identité dans le porteur du journal (lu par le middleware en fin de requête)."""
    holder = journal.current.get()
    if holder is not None:
        try:
            holder["user_id"] = int(discord_id)
        except (TypeError, ValueError):
            pass


# Cache des sessions, par worker : une lecture en base par jeton et par SESSION_TTL_S au lieu d'une par requête.
# Choix du propriétaire (2026-12-15) : une déconnexion ou un droit retiré prend effet au plus 30 s après.
SESSION_TTL_S = 30
SESSION_MISS_TTL_S = 5   # jeton inconnu : retenu moins longtemps (une session tout juste créée)
SESSION_CACHE_MAX = 20000
_sessions: "OrderedDict[str, tuple]" = OrderedDict()  # jeton -> (échéance monotonic, utilisateur ou None)


def clear_session_cache() -> None:
    _sessions.clear()


async def _fetch_session(session_token: str) -> Optional[dict]:
    # BetterAuth appends ".{signature}" to the token in browser cookies — strip it
    token = session_token.split('.')[0]
    now = time.monotonic()
    hit = _sessions.get(token)
    if hit and hit[0] > now:
        _sessions.move_to_end(token)
        return hit[1]
    user = await _read_session(token)
    _sessions[token] = (now + (SESSION_TTL_S if user else SESSION_MISS_TTL_S), user)
    _sessions.move_to_end(token)
    while len(_sessions) > SESSION_CACHE_MAX:
        _sessions.popitem(last=False)
    return user


async def _read_session(token: str) -> Optional[dict]:
    row = await db.fetchrow(_SESSION_QUERY, token)
    if not row:
        return None
    return {
        "sub":          row["discordId"],
        "is_admin":     row["isAdmin"],
        "is_redacteur": row["isRedacteur"],
        # Clés hors catalogue ignorées : un droit retiré du catalogue ne survit pas en base.
        "permissions":  frozenset(p for p in (row["sitePermissions"] or []) if p in PERMISSIONS),
    }


async def get_current_user(
    session_token: Optional[str] = Cookie(None, alias="better-auth.session_token"),
) -> dict:
    if not session_token:
        raise HTTPException(status_code=401, detail="Non authentifié")
    user = await _fetch_session(session_token)
    if not user:
        raise HTTPException(status_code=401, detail="Session invalide ou expirée")
    _note_identity(user["sub"])
    return user


async def get_optional_user(
    session_token: Optional[str] = Cookie(None, alias="better-auth.session_token"),
) -> Optional[dict]:
    if not session_token:
        return None
    user = await _fetch_session(session_token)
    if user:
        _note_identity(user["sub"])
    return user


def has_permission(user: Optional[dict], perm: str) -> bool:
    """Vrai si ``user`` est admin (propriétaire ou ``admin_role``) ou détient ``perm``.

    ``perm`` hors catalogue lève ``ValueError`` : une faute de frappe échoue dès le premier appel.
    """
    if perm not in PERMISSIONS:
        raise ValueError(f"Droit inconnu : {perm}")
    if not user:
        return False
    return bool(user.get("is_admin")) or perm in user.get("permissions", frozenset())


def require_permission(user: Optional[dict], perm: str) -> dict:
    if not has_permission(user, perm):
        raise HTTPException(status_code=403, detail=f"Droit requis : {PERMISSIONS[perm]}")
    return user


def require_any_permission(user: Optional[dict], *perms: str) -> dict:
    """403 sauf si ``user`` détient au moins un des ``perms`` (admin : toujours)."""
    if not perms:
        raise ValueError("Au moins un droit attendu")
    if not any([has_permission(user, p) for p in perms]):  # liste : chaque clé est vérifiée
        labels = " ou ".join(PERMISSIONS[p] for p in perms)
        raise HTTPException(status_code=403, detail=f"Droit requis : {labels}")
    return user


def effective_permissions(user: dict) -> list[str]:
    """Droits effectifs triés : tout le catalogue pour un admin."""
    if user.get("is_admin"):
        return sorted(PERMISSIONS)
    return sorted(user.get("permissions", frozenset()))


# Alias de migration (non utilisés dans routes/).
def require_admin(user: dict) -> dict:
    return require_permission(user, "admin.view")


def require_redacteur(user: dict) -> dict:
    return require_permission(user, "articles.write")
