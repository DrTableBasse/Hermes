"""Journal unique des évènements (table audit_events) : écriture et helpers purs."""
import json
import logging
from datetime import datetime, timezone
from typing import Optional

import discord

from utils.database import db_manager

logger = logging.getLogger(__name__)

MASKED_COMMANDS: frozenset = frozenset({"confess"})
# Tout est gardé (choix du propriétaire) : 4000 = taille d'un champ de formulaire Discord.
MAX_VALUE_LEN = 4000
MASK = "[masqué]"
SENSITIVE_WORDS = ("secret", "password", "token", "key", "mot de passe", "mdp", "jeton", "clé")
# Types de composants Discord : 2 = bouton, 3 et 5 à 8 = menus de choix.
COMPONENT_BUTTON = 2

_AUDIT_ACTIONS = {
    discord.AuditLogAction.kick: ("sanction", "kick"),
    discord.AuditLogAction.ban: ("sanction", "ban"),
    discord.AuditLogAction.unban: ("sanction", "unban"),
    discord.AuditLogAction.message_delete: ("sanction", "message_delete"),
    discord.AuditLogAction.message_bulk_delete: ("sanction", "message_bulk_delete"),
}


def _option_text(value: object) -> str:
    if isinstance(value, discord.Attachment):
        text = value.filename
    elif isinstance(value, (discord.abc.GuildChannel, discord.Role, discord.abc.User)):
        text = f"{getattr(value, 'name', '?')} ({value.id})"
    else:
        text = str(value)
    if len(text) > MAX_VALUE_LEN:
        text = text[:MAX_VALUE_LEN] + "…"
    return text


def command_options(command_name: str, raw: dict) -> dict:
    """Options d'une commande converties en texte ; tout masqué pour les commandes anonymes."""
    if command_name in MASKED_COMMANDS:
        return {key: MASK for key in raw}
    return {key: _option_text(value) for key, value in raw.items()}


def map_audit_action(action: discord.AuditLogAction) -> Optional[tuple]:
    """(kind, action) du journal pour une entrée d'audit Discord, ou None."""
    return _AUDIT_ACTIONS.get(action)


def timeout_change(before, after) -> Optional[str]:
    """'timeout' / 'untimeout' selon l'évolution de timed_out_until, sinon None."""
    moment = datetime.now(timezone.utc)
    was = getattr(before, "timed_out_until", None)
    now = getattr(after, "timed_out_until", None)
    was_active = was is not None and was > moment
    now_active = now is not None and now > moment
    if now_active and not was_active:
        return "timeout"
    if was_active and not now_active:
        return "untimeout"
    return None


async def record(
    *,
    kind: str,
    action: str,
    source: str,
    actor_id: Optional[int],
    actor_name: Optional[str],
    target_id: Optional[int] = None,
    target_name: Optional[str] = None,
    channel_id: Optional[int] = None,
    channel_name: Optional[str] = None,
    success: bool = True,
    details: Optional[dict] = None,
) -> Optional[int]:
    """Écrit une ligne de journal. Ne lève jamais : retourne None en cas d'échec."""
    try:
        return await db_manager.fetchval(
            """
            INSERT INTO audit_events
                (kind, action, source, actor_id, actor_name, target_id, target_name,
                 channel_id, channel_name, success, details)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb)
            RETURNING id
            """,
            kind, action, source, actor_id, actor_name, target_id, target_name,
            channel_id, channel_name, success,
            json.dumps(details or {}, ensure_ascii=False, default=str),
        )
    except Exception as e:
        logger.warning("Écriture du journal impossible (%s/%s) : %s", kind, action, e)
        return None


async def attach_discord_entry(
    *, action: str, target_id: Optional[int], audit_id: int, window_s: int = 120
) -> bool:
    """Complète la ligne site/hermes récente correspondante avec l'id d'audit Discord."""
    try:
        updated = await db_manager.fetchval(
            """
            UPDATE audit_events
            SET details = details || jsonb_build_object('discord_audit_id', $1::bigint)
            WHERE id = (
                SELECT id FROM audit_events
                WHERE source IN ('site','hermes')
                  AND action = $2
                  AND target_id IS NOT DISTINCT FROM $3
                  AND occurred_at > NOW() - make_interval(secs => $4)
                  AND NOT details ? 'discord_audit_id'
                ORDER BY occurred_at DESC
                LIMIT 1
            )
            RETURNING id
            """,
            audit_id, action, target_id, window_s,
        )
        return updated is not None
    except Exception as e:
        logger.warning("Rapprochement du journal impossible (%s) : %s", action, e)
        return False


async def attach_deleted_by(
    *, author_id: Optional[int], author_name: Optional[str], channel_id: Optional[int],
    moderator_id: Optional[int], moderator_name: Optional[str], window_s: int = 10,
) -> bool:
    """Complète avec `deleted_by` les lignes message/delete récentes (même auteur, même salon).

    Discord regroupe en une seule entrée d'audit les suppressions successives d'un
    modérateur visant le même auteur dans le même salon : **toutes** les lignes sans
    `deleted_by` de la fenêtre sont donc complétées. Sans aucune ligne de cet auteur,
    la ligne hors cache (auteur inconnu) la plus récente du salon convient, en dernier
    choix ; l'auteur lu dans l'entrée d'audit y est alors reporté.

    Limite : Discord n'émet l'évènement qu'à la création de l'entrée ; les suppressions
    suivantes ne font qu'augmenter son `count` sans nouvel évènement. Elles restent
    sans `deleted_by` (le total figure dans `details.count` de la ligne sanction).
    """
    try:
        updated = await db_manager.fetchval(
            """
            WITH matched AS (
                SELECT id FROM audit_events
                WHERE kind = 'message' AND action = 'delete'
                  AND channel_id IS NOT DISTINCT FROM $5
                  AND actor_id = $3
                  AND occurred_at > NOW() - make_interval(secs => $6)
                  AND NOT details ? 'deleted_by'
            ), fallback AS (
                SELECT id FROM audit_events
                WHERE kind = 'message' AND action = 'delete'
                  AND channel_id IS NOT DISTINCT FROM $5
                  AND actor_id IS NULL
                  AND occurred_at > NOW() - make_interval(secs => $6)
                  AND NOT details ? 'deleted_by'
                  AND NOT EXISTS (SELECT 1 FROM matched)
                ORDER BY occurred_at DESC
                LIMIT 1
            ), u AS (
                UPDATE audit_events
                SET details = details || jsonb_build_object(
                        'deleted_by', jsonb_build_object('id', $1::bigint, 'name', $2::text)),
                    actor_id = COALESCE(actor_id, $3),
                    actor_name = COALESCE(actor_name, $4)
                WHERE id IN (SELECT id FROM matched UNION ALL SELECT id FROM fallback)
                RETURNING 1
            )
            SELECT count(*) FROM u
            """,
            moderator_id, moderator_name, author_id, author_name, channel_id, window_s,
        )
        return bool(updated)
    except Exception as e:
        logger.warning("Complément de suppression impossible : %s", e)
        return False


async def purge_older_than(days: int = 365) -> int:
    """Supprime les lignes plus vieilles que `days` jours ; retourne leur nombre."""
    count = await db_manager.fetchval(
        """
        WITH d AS (
            DELETE FROM audit_events
            WHERE occurred_at < NOW() - make_interval(days => $1)
            RETURNING 1
        )
        SELECT count(*) FROM d
        """,
        days,
    )
    return int(count or 0)


async def record_command(interaction, command, success: bool, refusal: Optional[str] = None) -> None:
    """Journalise une commande slash (sous-commandes incluses). Ne lève jamais.

    ``refusal`` : raison d'un refus avant exécution (droits), ajoutée aux détails.
    """
    if command is None:
        return
    name = command.qualified_name
    # Hors serveur (message privé), pas de salon à journaliser.
    channel = interaction.channel if interaction.guild is not None else None
    try:
        options = command_options(name, dict(iter(interaction.namespace)))
    except Exception as e:
        logger.warning("Options de /%s illisibles : %s", name, e)
        options = {}
    details: dict = {"options": options}
    if refusal:
        details["refus"] = refusal
    await record(
        kind="command", action=f"/{name}", source="hermes",
        actor_id=interaction.user.id, actor_name=interaction.user.display_name,
        channel_id=getattr(channel, "id", None), channel_name=getattr(channel, "name", None),
        success=success, details=details,
    )


# ── Boutons, menus et formulaires ────────────────────────────────────────────

def _clip(value: object) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= MAX_VALUE_LEN else text[:MAX_VALUE_LEN] + "…"


def _sensitive(name: str) -> bool:
    low = name.lower()
    return any(w in low for w in SENSITIVE_WORDS)


def _walk(node):
    """Parcourt un arbre de composants (objets discord.py ou dicts bruts) en profondeur."""
    stack = [node]
    while stack:
        item = stack.pop()
        if item is None:
            continue
        if isinstance(item, (list, tuple)):
            stack.extend(reversed(item))
            continue
        yield item
        get = item.get if isinstance(item, dict) else (lambda k, _i=item: getattr(_i, k, None))
        for key in ("children", "components", "component", "accessory"):
            child = get(key)
            if child is not None:
                stack.append(child)


def component_label(message, custom_id: str) -> Optional[str]:
    """Libellé (ou texte d'invite d'un menu) du composant ``custom_id`` dans le message."""
    for comp in _walk(getattr(message, "components", None)):
        if getattr(comp, "custom_id", None) == custom_id:
            label = getattr(comp, "label", None) or getattr(comp, "placeholder", None)
            emoji = getattr(comp, "emoji", None)
            if not label and emoji is not None:
                label = str(emoji)
            return label or None
    return None


def _resolved_names(data: dict) -> dict:
    """{id: nom} des membres, rôles et salons choisis dans un menu de sélection."""
    out: dict = {}
    resolved = data.get("resolved") or {}
    for kind in ("users", "members", "roles", "channels"):
        for key, value in (resolved.get(kind) or {}).items():
            if isinstance(value, dict):
                name = value.get("global_name") or value.get("username") or value.get("name") or value.get("nick")
                if name and key not in out:
                    out[key] = str(name)
    return out


def _modal(interaction, custom_id: str):
    """Formulaire discord.py encore en mémoire (libellés des champs), ou None. Accès défensif."""
    try:
        return interaction.client._connection._view_store._modals.get(custom_id)
    except Exception:
        return None


def modal_fields(interaction, data: dict) -> tuple[Optional[str], dict]:
    """(titre, {libellé: valeur}) d'un formulaire envoyé ; libellé = custom_id à défaut."""
    modal = _modal(interaction, data.get("custom_id", ""))
    labels: dict = {}
    if modal is not None:
        for child in _walk(getattr(modal, "children", None)):
            # TextInput porte label ; ui.Label (discord.py 2.6+) porte text et son composant.
            inner = getattr(child, "component", None)
            cid = getattr(child, "custom_id", None) or getattr(inner, "custom_id", None)
            label = getattr(child, "label", None) or getattr(child, "text", None)
            if cid and isinstance(label, str) and label and cid not in labels:
                labels[cid] = label
    fields: dict = {}
    for comp in _walk(data.get("components")):
        if not isinstance(comp, dict) or not comp.get("custom_id"):
            continue
        if "value" in comp:
            value = comp.get("value")
        elif "values" in comp:
            value = ", ".join(str(v) for v in comp.get("values") or [])
        else:
            continue
        name = labels.get(comp["custom_id"], comp["custom_id"])
        fields[name] = MASK if _sensitive(name) or _sensitive(comp["custom_id"]) else _clip(value)
    title = getattr(modal, "title", None) if modal is not None else None
    return (str(title) if title else None), fields


def describe_interaction(interaction) -> Optional[tuple[str, dict]]:
    """(action, details) d'un bouton, menu ou formulaire ; None pour tout autre type."""
    data = interaction.data or {}
    custom_id = str(data.get("custom_id") or "")
    if interaction.type is discord.InteractionType.component:
        details: dict = {"custom_id": _clip(custom_id)}
        label = component_label(getattr(interaction, "message", None), custom_id)
        if label:
            details["libellé"] = _clip(label)
        message = getattr(interaction, "message", None)
        if message is not None:
            details["message_id"] = message.id
        if data.get("component_type") == COMPONENT_BUTTON:
            return "bouton", details
        names = _resolved_names(data)
        details["choix"] = [_clip(names.get(str(v), v)) for v in data.get("values") or []]
        return "menu", details
    if interaction.type is discord.InteractionType.modal_submit:
        title, fields = modal_fields(interaction, data)
        details = {"custom_id": _clip(custom_id)}
        if title:
            details["libellé"] = _clip(title)
        details["champs"] = fields
        return "formulaire", details
    return None


async def record_interaction(interaction) -> None:
    """Journalise un clic de bouton, un choix de menu ou un formulaire envoyé. Ne lève jamais.

    Enregistré à la réception : ``success`` dit que l'interaction est arrivée, pas que
    l'action qu'elle déclenche a réussi (celle-ci a sa propre ligne quand elle en écrit une).
    """
    try:
        if getattr(interaction.user, "bot", False):
            return
        described = describe_interaction(interaction)
        if described is None:
            return
        action, details = described
        channel = interaction.channel if interaction.guild is not None else None
        await record(
            kind="interaction", action=action, source="hermes",
            actor_id=interaction.user.id, actor_name=interaction.user.display_name,
            channel_id=getattr(channel, "id", None), channel_name=getattr(channel, "name", None),
            success=True, details=details,
        )
    except Exception as e:
        logger.warning("Journal de l'interaction impossible : %s", e)
