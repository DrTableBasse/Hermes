"""Filtres qui retirent les autres personnes des journaux et transcriptions. Aucun accès à la base.

Seuls les champs structurés sont examinés : le texte libre écrit par le membre (message,
confession, réponse de formulaire) n'est ni lu ni modifié. Ne pas confondre avec le masquage de
``routes/audit.py``, fait pour l'équipe.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import unquote_plus

MASK = "[membre]"
# Tout nombre de 17 à 20 chiffres autre que le sien est traité comme l'identifiant d'un tiers.
_SNOWFLAKE = re.compile(r"(?<!\d)\d{17,20}(?!\d)")
_NAMED = re.compile(r"(?:.*\((\d{17,20})\)|<@!?(\d{17,20})>|(\d{17,20}))", re.DOTALL)

# Menus dont les choix ne sont jamais des membres : n'en ajouter qu'après l'avoir vérifié.
SAFE_MENUS = {"ticket_panel_select"}
_OWN_KINDS = {"command", "interaction", "message", "voice", "member"}
_OTHERS_KEYS = ("deleted_by", "deleted_by_name", "inviter_id", "inviter_name", "invite_code")
# Raisons d'audit Discord écrites par le bot : elles nomment le membre de l'équipe qui a agi
# (bot/api.py, utils/automod_actions.py, utils/member_check_actions.py).
_NAMING_REASONS = ("via le site par ", "Automod : décision de ", "Vérification des nouveaux (")


@dataclass(frozen=True)
class Others:
    me: int
    names: frozenset[str]     # pseudos et surnoms des autres, en minuscules ; sans ceux de `me`
    ticket_channels: frozenset[int] = frozenset()   # salons des tickets des autres (nom = leur pseudo)


def _channel(row: dict, others: Others) -> object:
    return None if row.get("channel_id") in others.ticket_channels else row.get("channel_name")


def _is_other(value: object, others: Others) -> bool:
    text = str(value).strip()
    match = _NAMED.fullmatch(text)
    if match:
        return int(next(g for g in match.groups() if g)) != others.me
    return text.lower() in others.names


def designates_other(details: object, others: Others) -> bool:
    """Une option, un choix ou l'identifiant du composant désigne-t-il quelqu'un d'autre ?"""
    if not isinstance(details, dict):
        return False
    options, choices = details.get("options"), details.get("choix")
    values = list(options.values()) if isinstance(options, dict) else []
    if isinstance(choices, list):
        values += choices
    if any(_is_other(v, others) for v in values):
        return True
    return any(int(i) != others.me for i in _SNOWFLAKE.findall(str(details.get("custom_id") or "")))


def _audit_actor(row: dict, others: Others) -> list[dict]:
    out = {"date": row.get("occurred_at"), "genre": row.get("kind"), "action": row.get("action"),
           "source": row.get("source"), "reussi": row.get("success")}
    details = row.get("details")
    keep = (row.get("kind") in _OWN_KINDS and row.get("source") != "site"
            and row.get("target_id") in (None, others.me)
            and not designates_other(details, others))
    # Le nom du salon peut désigner la personne visée (ticket, salon) : il suit les détails.
    if keep:
        if row.get("channel_id") not in others.ticket_channels:
            out["salon"] = row.get("channel_name")
        if isinstance(details, dict):
            details = {k: v for k, v in details.items() if k not in _OTHERS_KEYS}
            if details.get("from_channel_id") in others.ticket_channels:  # déplacement vocal
                details.pop("from_channel", None)
                details.pop("from_channel_id", None)
            custom_id = details.get("custom_id")
            if not (isinstance(custom_id, str) and custom_id in SAFE_MENUS):
                details.pop("choix", None)
            out["details"] = details
    return [out]


def _audit_target(row: dict, others: Others) -> list[dict]:
    out = {"date": row.get("occurred_at"), "action": row.get("action"), "reussi": row.get("success")}
    details = row.get("details")
    if not isinstance(details, dict):
        return [out]
    reason = details.get("reason")
    if row.get("kind") == "sanction" and reason is not None and not str(reason).startswith(_NAMING_REASONS):
        out["motif"] = reason
    if row.get("action") == "comment_delete":  # son propre commentaire, supprimé par l'équipe
        out["texte"] = details.get("texte")
    return [out]


def _entries(value: object, key: str, mine: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [e for e in value if isinstance(e, dict) and e.get(key) == mine]


def _bulk_delete(row: dict, others: Others) -> list[dict]:
    details = row.get("details")
    messages = details.get("messages") if isinstance(details, dict) else None
    return [{"date": row.get("occurred_at"), "salon": _channel(row, others), "contenu": m.get("content"),
             "pieces_jointes": m.get("attachments"), "embeds": m.get("embeds")}
            for m in _entries(messages, "author_id", others.me)]


def _event_transcript(row: dict, others: Others) -> list[dict]:
    return [{"evenement": row.get("evenement"), "date": e.get("at"), "contenu": e.get("content"),
             "pieces_jointes": e.get("attachments")}
            for e in _entries(row.get("transcript"), "author_id", str(others.me))]


def _mask_ids(text: str, others: Others) -> str:
    return _SNOWFLAKE.sub(lambda m: m[0] if int(m[0]) == others.me else MASK, text)


def _mask_param(part: str, others: Others) -> str:
    key, sep, value = part.partition("=")
    if sep and unquote_plus(value).strip().lower() in others.names:
        value = MASK
    return _mask_ids(key + sep + value, others)


def _site_request(row: dict, others: Others) -> list[dict]:
    path, query = row.get("path"), row.get("query")
    if isinstance(path, str):
        path = _mask_ids(path, others)
    if isinstance(query, str):
        query = "&".join(_mask_param(part, others) for part in query.split("&"))
    return [{"date": row.get("occurred_at"), "methode": row.get("method"), "chemin": path,
             "route": row.get("route"), "parametres": query, "statut": row.get("status"),
             "duree_ms": row.get("duration_ms"), "adresse_ip": row.get("ip"),
             "navigateur": row.get("user_agent")}]


# Chaque filtre reçoit une ligne (JSON déjà décodé) et rend 0 à n lignes.
TRANSFORMS: dict[str, Callable[[dict, Others], list[dict]]] = {
    "audit_actor": _audit_actor,
    "audit_target": _audit_target,
    "bulk_delete": _bulk_delete,
    "site_request": _site_request,
    "event_transcript": _event_transcript,
}
