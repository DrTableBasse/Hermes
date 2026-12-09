"""Règles de la purge RGPD : que faire de chaque colonne qui désigne un membre parti.

Design : ``docs/superpowers/specs/2026-12-08-purge-rgpd-design.md``, § 4. Ce module ne contient que des
données et le garde-fou de couverture ; le moteur qui les applique est ailleurs (une transaction par
membre, étape 1 à 2 ans, étape 2 à 3 ans après ``left_at``).

Familles (valeur d'une règle) :
- ``delete`` : lignes du membre supprimées à l'étape 1 (statistiques, XP, séries, succès, préférences,
  achats, inscriptions, recommandations, invitations, fiche équipe…).
- ``sanction`` : lignes du membre supprimées à l'étape 2 (3 ans), jamais avant : avertissements, automod,
  cas, contestations, interdictions de location, actions de gestion dont il est la cible.
- ``anonymize`` : la colonne passe à NULL, la ligne reste (article, commentaire, suggestion, média,
  organisateur d'un événement) : le contenu lu par d'autres ne disparaît pas.
- ``staff`` : la colonne passe à NULL dans la ligne d'un **autre** (le membre était l'auteur d'une décision
  ou d'une action de gestion), à l'étape 1.
- ``name`` : colonne texte (VARCHAR/TEXT) qui contient un pseudo, pas un identifiant. Mise à NULL, à l'étape 1,
  quand elle égale l'identifiant en texte (``str(id)``, le bot ou le site retombent sur l'identifiant faute de
  pseudo, toujours appliqué) ou un nom du membre : pseudo Discord (``user_voice_data.username``), surnom, nom de
  son compte du site, **sauf** si un autre membre ou un autre compte porte le même nom (l'homonyme ne perd pas
  le sien ; un pseudo d'avant les pseudos uniques peut égaler celui d'un autre ; le moteur compte les noms
  écartés sous ``homonymes_ecartes``). ``admin_logs.actor_name`` n'est effacé que sur les lignes dont
  ``actor_id`` est le membre ou NULL. Jamais de comparaison avec un BIGINT. Le moteur lit les noms **avant** de
  réduire la ligne du membre ; à l'étape 2 il ne reste que ``str(id)``.
- ``custom:<handler>`` : cas particuliers, implémentés par le moteur (voir ``HANDLERS``).
  ``own_retention`` ne fait rien : journaux, messages de salons loués et transcriptions ont leur propre
  durée de conservation (spec, non-objectifs). ``follows_row`` : colonne portée par une ligne que traite
  déjà une autre règle de la même table.

Toute table et toute colonne qui désigne un membre doit être classée ici, sinon le job ``db:export``
échoue (``unclassified_purge``, comme ``registry.unclassified`` pour l'export).
"""
import re
from typing import Literal, get_args

Kind = Literal["delete", "anonymize", "staff", "name", "sanction", "custom"]
KINDS: frozenset[str] = frozenset(get_args(Kind))

# Noms des handlers ``custom:<nom>``.
#  user_account   : ``user`` par ``discordId``, puis ``session``/``account`` en cascade.
#  sanction_ticket: tickets liés à un cas automod ou une contestation -> étape 2 ; les autres -> étape 1.
#  member_check   : statut ``kicked`` -> étape 2, sinon étape 1.
#  event_report   : retire l'identifiant et le pseudo des listes de ``community_events.report``.
#  gallery        : ligne de galerie et fichier dans /app/media.
#  wallet         : appelle ``wafi_forget`` (pièces, mouvements, mises closes, cadeaux, gagnant).
#  member_row     : ``user_voice_data`` : réduite à l'étape 1, supprimée à l'étape 2.
#  own_retention, follows_row : ne font rien (voir plus haut).
HANDLERS: frozenset[str] = frozenset({
    "user_account", "sanction_ticket", "member_check", "event_report", "gallery", "wallet",
    "member_row", "own_retention", "follows_row",
})

_OWN = "custom:own_retention"
_FOLLOWS = "custom:follows_row"
_ACCOUNT = "custom:user_account"
_WALLET = "custom:wallet"


def _delete(*tables: str) -> dict[str, dict[str, str]]:
    return {table: {"user_id": "delete"} for table in tables}


PURGE: dict[str, dict[str, str]] = {
    # Compte du site (BetterAuth) : `user` par discordId, session et account suivent.
    "user": {"discordId": _ACCOUNT},
    "session": {"userId": _ACCOUNT},
    "account": {"userId": _ACCOUNT},
    # Ligne du membre : réduite à l'étape 1, supprimée à l'étape 2.
    "user_voice_data": {"user_id": "custom:member_row", "username": "custom:member_row",
                        "nickname": "custom:member_row"},
    # Données propres au membre : étape 1.
    **_delete(
        "activity_daily", "article_votes", "birthday_changes", "birthdays", "bump_reminder_subscribers", "comment_votes",
        "community_event_presence", "community_event_reminders", "community_event_signups",
        "leaderboard_snapshots", "lfg_joins", "lfg_posts", "member_tenure", "push_preferences",
        "push_subscriptions", "quest_payouts", "shop_purchases", "staff_profiles", "suggestion_votes",
        "tenure_milestones", "user_achievements", "user_bump_stats", "user_command_stats",
        "user_invite_stats", "user_message_stats", "user_message_streaks", "user_notifications",
        "user_quest_progress", "user_reputation", "user_sessions", "user_streaks", "user_voice_channels",
        "user_xp", "voice_rentals"),
    "ad_requests": {"user_id": "delete", "decided_by": "staff"},
    "endorsements": {"from_user_id": "delete", "to_user_id": "delete"},
    "invite_codes": {"inviter_id": "delete"},
    "invite_uses": {"inviter_id": "delete", "invitee_id": "delete"},
    # Pièces : une seule fonction SQL (wafi_forget) ; wafi_ledger.actor est la colonne du membre du staff.
    "wallets": {"user_id": _WALLET},
    "wafi_ledger": {"user_id": _WALLET, "actor": "name"},
    "wafi_stakes": {"user_id": _WALLET},
    "birthday_payouts": {"user_id": _WALLET},
    "wafi_events": {"winner_id": _WALLET, "created_by": "staff"},
    # Contenu lu par d'autres : anonymisé, jamais supprimé.
    "articles": {"author_id": "anonymize"},
    "article_comments": {"user_id": "anonymize"},
    "suggestions": {"user_id": "anonymize", "decided_by": "staff"},
    "media": {"uploaded_by": "anonymize"},
    "gallery_items": {"author_id": "custom:gallery", "approved_by": "staff"},
    "community_events": {"organizer_id": "anonymize", "report": "custom:event_report", "transcript": _OWN},
    # Sanctions : étape 2 (3 ans), et la décision d'un autre membre du staff est anonymisée dès l'étape 1.
    "warn": {"user_id": "sanction", "moderator_id": "staff"},
    "automod_logs": {"user_id": "sanction"},
    "automod_cases": {"user_id": "sanction", "decided_by": "name"},
    "appeals": {"user_id": "sanction", "decided_by": "name"},
    "member_checks": {"user_id": "custom:member_check", "decided_by": "name"},
    "voice_rental_bans": {"user_id": "sanction", "banned_by": "name"},
    "admin_logs": {"target_id": "sanction", "target_name": _FOLLOWS, "details": _FOLLOWS,
                   "actor_id": "staff", "actor_name": "name"},
    # Tickets : ceux de sanction (liés à un cas automod ou une contestation) partent à l'étape 2.
    "tickets": {"user_id": "custom:sanction_ticket", "transcript_html": _FOLLOWS},
    # Réglages et actions de gestion : seul le nom de la personne qui a agi est un identifiant.
    "bot_settings": {"updated_by": "staff"},
    "channel_templates": {"applied_by": "staff"},
    "live_sources": {"created_by": "staff", "updated_by": "staff"},
    "role_rules": {"created_by": "staff"},
    "site_pages": {"updated_by": "staff"},
    "site_permissions": {"granted_by": "staff"},
    "command_status": {"disabled_by_name": "name"},
    # Journaux et messages déjà purgés par leur propre durée : rien à faire ici.
    "audit_events": {"actor_id": _OWN, "actor_name": _OWN, "target_id": _OWN, "target_name": _OWN,
                     "details": _OWN},
    "site_requests": {"user_id": _OWN},
    "voice_rental_messages": {"author_id": _OWN, "author_name": _OWN},
}

_CATALOGUE = "catalogue, sans donnée de membre"
_REGLAGE = "réglage, sans donnée de membre"
NO_MEMBER: dict[str, str] = {
    **dict.fromkeys(
        ("achievements", "article_tags", "grades", "quest_templates", "shop_items", "site_games", "tags",
         "ticket_types", "weekly_quests"), _CATALOGUE),
    **dict.fromkeys(
        ("ad_config", "automod_config", "bot_heartbeats", "bump_reminder_state", "command_permissions",
         "community_event_config", "guild_stats_snapshots", "live_announced", "moderation_reports",
         "push_state", "schema_migrations", "ticket_panels", "voice_room_config"), _REGLAGE),
    "verification": "jetons de vérification de la connexion, sans identifiant de membre",
}

# Noms de colonnes qui désignent un membre (identifiant, pseudo, ou texte qui peut en contenir un).
DESIGNATING = re.compile(
    r"^(?:user_id|userId|discordId|username|nickname|winner_id|organizer_id|inviter_id|invitee_id"
    r"|moderator_id|reviewer_id|owner_id|member_id|actor.*|author.*|target_id|target_name|target_user.*|.*_by|.*_user_id|.*_name"
    r"|creator_id|sender_id|recipient_id|reporter_id|assignee_id|host_id|staff_id|closer_id"
    r"|transcript|transcript_html|report|details)$")
# Colonnes en `_name` qui ne désignent pas un membre (commande, salon, fichier, rôle, chaîne de streaming).
NOT_DESIGNATING = frozenset({"command_name", "channel_name", "original_name", "file_name",
                             "create_role_name", "display_name"})


def unclassified_purge(columns: dict[str, set[str]]) -> list[str]:
    """Tables (« table ») absentes de ``PURGE`` et ``NO_MEMBER``, et colonnes (« table.colonne »)
    qui désignent un membre sans règle (ou présentes dans une table ``NO_MEMBER``)."""
    missing: list[str] = []
    for table, names in columns.items():
        if table in NO_MEMBER:
            # Une colonne désignante dans une table « sans membre » est un oubli de classement.
            missing += [f"{table}.{name}" for name in names
                        if name not in NOT_DESIGNATING and DESIGNATING.match(name)]
            continue
        if table not in PURGE:
            missing.append(table)
            continue
        ruled = PURGE[table]
        missing += [f"{table}.{name}" for name in names
                    if name not in ruled and name not in NOT_DESIGNATING and DESIGNATING.match(name)]
    return sorted(missing)
