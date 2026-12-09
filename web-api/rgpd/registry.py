"""Liste explicite de ce que contient l'export RGPD d'un membre.

Rien ne sort sans figurer dans ``SOURCES``. Toute table et toute colonne de la base doit être
classée ici : lue par une source, écartée (``IGNORED_COLUMNS``) ou table exclue
(``EXCLUDED_TABLES``). ``tests/test_rgpd_schema.py`` (job ``db:export``) le vérifie sur une base
réellement reconstruite, et ``python -m rgpd --check`` sur la base courante.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    file: str                    # compte, activite, boutique, moderation, tickets, contributions, journaux
    key: str                     # clé dans le JSON, unique par fichier (sauf actions_equipe)
    table: str                   # table principale
    columns: tuple[str, ...]     # colonnes de `table` lues (sorties ou servant au filtre)
    sql: str                     # un seul paramètre : $1 = identifiant Discord (bigint)
    json_columns: tuple[str, ...] = ()   # alias à décoder
    transform: str | None = None         # nom d'un filtre de mask.py


def _own(file: str, key: str, table: str, fields: str, where: str = "user_id", *,
         json_columns: tuple[str, ...] = ()) -> Source:
    """Lignes de `table` appartenant au membre. ``fields`` : « colonne:alias » séparés par des espaces."""
    pairs = [(f.split(":") + [f])[:2] for f in fields.split()]
    selected = ", ".join(f'"{column}" AS "{alias}"' for column, alias in pairs)
    return Source(file, key, table, tuple(dict.fromkeys([c for c, _ in pairs] + [where])),
                  f'SELECT {selected} FROM "{table}" WHERE "{where}" = $1', json_columns)


def _src(file: str, key: str, table: str, columns: str, sql: str, **kwargs) -> Source:
    return Source(file, key, table, tuple(columns.split()), sql, **kwargs)


def _equipe(table: str, columns: str, quoi: str, quand: str, where: str) -> Source:
    """Action faite comme membre de l'équipe : quoi et quand, jamais sur qui."""
    return _src("journaux", "actions_equipe", table, columns,
                f"SELECT {quoi} AS quoi, {quand} AS quand FROM {table} WHERE {where} = $1")


_EQUIPE = "'l''équipe'"
# `user` n'a pas l'identifiant Discord en clé : session et account passent par user.id.
_VIA_USER = 'JOIN "user" u ON u.id = t."userId" WHERE u."discordId" = $1::bigint::text'

_COMPTE = (
    _src("compte", "connexion", "user",
         "name image discordId createdAt updatedAt isAdmin isRedacteur sitePermissions",
         'SELECT name AS nom, image, "discordId" AS identifiant_discord, "createdAt" AS cree_le, '
         '"updatedAt" AS modifie_le, "isAdmin" AS administrateur, "isRedacteur" AS redacteur, '
         '"sitePermissions" AS droits_sur_le_site FROM "user" WHERE "discordId" = $1::bigint::text'),
    _src("compte", "compte_discord_lie", "account",
         "providerId accountId userId scope accessTokenExpiresAt refreshTokenExpiresAt createdAt updatedAt",
         'SELECT t."providerId" AS fournisseur, t."accountId" AS identifiant, t.scope AS autorisations, '
         't."accessTokenExpiresAt" AS acces_expire_le, t."refreshTokenExpiresAt" AS renouvellement_expire_le, '
         't."createdAt" AS cree_le, t."updatedAt" AS modifie_le FROM account t ' + _VIA_USER),
    _src("compte", "sessions_du_site", "session", "userId createdAt updatedAt expiresAt ipAddress userAgent",
         'SELECT t."createdAt" AS ouverte_le, t."updatedAt" AS modifiee_le, t."expiresAt" AS expire_le, '
         't."ipAddress" AS adresse_ip, t."userAgent" AS navigateur FROM session t ' + _VIA_USER),
    _own("compte", "anciennes_sessions", "user_sessions", "created_at:cree_le expires_at:expire_le"),
    _own("compte", "profil_discord", "user_voice_data",
         "username:pseudo nickname:surnom discord_avatar:avatar is_member:membre_du_serveur "
         "last_seen:vu_le created_at:cree_le updated_at:modifie_le left_at:parti_le"),
    _own("compte", "anciennete", "member_tenure", "joined_at:arrivee_le source:origine recorded_at:enregistree_le"),
    _own("compte", "anniversaire", "birthdays", "day:jour month:mois set_at:saisi_le updated_at:modifie_le"),
    _own("compte", "dernier_changement_anniversaire", "birthday_changes", "changed_at:le"),
    _own("compte", "preferences_notifications", "push_preferences",
         "lfg:annonces_de_jeu lfg_games:jeux_suivis bell:cloche alerts:alertes"),
    _own("compte", "rappel_de_bump", "bump_reminder_subscribers", "created_at:abonne_le"),
    _own("compte", "fiche_equipe", "staff_profiles", "motto:devise games:jeux updated_at:modifiee_le"),
    _own("compte", "appareils_notifies", "push_subscriptions", "user_agent:navigateur created_at:abonne_le"),
)

_ACTIVITE = (
    _own("activite", "vocal", "user_voice_data",
         "total_time:temps_total longest_session_minutes:plus_longue_session_minutes "
         "total_voice_sessions:sessions unique_voice_channels_count:salons_differents "
         "voice_night_minutes:minutes_de_nuit voice_morning_minutes:minutes_du_matin "
         "consecutive_voice_days:jours_consecutifs max_streak_days:record_jours_consecutifs "
         "last_voice_date:dernier_jour_en_vocal"),
    _own("activite", "par_jour", "activity_daily",
         "day:jour voice_minutes:minutes_en_vocal xp messages coins:pieces"),
    _own("activite", "messages_par_salon", "user_message_stats",
         "channel_id:salon message_count:messages created_at:depuis updated_at:modifie_le"),
    _own("activite", "vocal_par_salon", "user_voice_channels",
         "channel_id:salon total_time:temps_total visit_count:visites first_visit:premiere_visite"),
    _own("activite", "commandes", "user_command_stats",
         "command_name:commande usage_count:utilisations last_used:derniere_fois"),
    _own("activite", "bumps", "user_bump_stats", "bump_count:bumps updated_at:modifie_le"),
    _own("activite", "invitations_comptees", "user_invite_stats", "invite_count:invitations updated_at:modifie_le"),
    _own("activite", "serie_vocale", "user_streaks",
         "current_streak:serie_en_cours max_streak:record last_active_date:dernier_jour streak_type:type "
         "xp_multiplier:multiplicateur_xp updated_at:modifie_le"),
    _own("activite", "serie_messages", "user_message_streaks",
         "current_streak:serie_en_cours max_streak:record last_message_date:dernier_jour "
         "messages_today:messages_du_jour updated_at:modifie_le"),
    _own("activite", "xp", "user_xp",
         "total_xp:total current_level:niveau weekly_xp:semaine monthly_xp:mois week_start:debut_de_semaine "
         "month_start:debut_de_mois updated_at:modifie_le"),
    _own("activite", "quetes_payees", "quest_payouts",
         "period:periode week_start:debut difficulty:difficulte"),
    _own("activite", "classements", "leaderboard_snapshots",
         "id period_type:periode period_start:debut metric_type:mesure metric_value:valeur rank:rang "
         "created_at:releve_le"),
    _own("activite", "paliers_anciennete", "tenure_milestones",
         "years:annees recorded_at:enregistre_le announced:annonce"),
    _own("activite", "reputation", "user_reputation",
         "helpful_count:serviable funny_count:drole creative_count:creatif inclusive_count:accueillant "
         "total_count:total updated_at:modifie_le"),
    _src("activite", "succes", "user_achievements", "user_id achievement_id unlocked_at",
         "SELECT a.name AS succes, a.description, t.unlocked_at AS obtenu_le FROM user_achievements t "
         "JOIN achievements a ON a.id = t.achievement_id WHERE t.user_id = $1"),
    _src("activite", "quetes", "user_quest_progress",
         "user_id quest_id progress_value completed completed_at xp_claimed",
         "SELECT q.title AS quete, t.progress_value AS avancement, t.completed AS terminee, "
         "t.completed_at AS terminee_le, t.xp_claimed AS xp_recue FROM user_quest_progress t "
         "JOIN weekly_quests q ON q.id = t.quest_id WHERE t.user_id = $1"),
    _own("activite", "notifications", "user_notifications",
         "type title:titre description read:lue created_at:le"),
)

_BOUTIQUE = (
    _own("boutique", "solde", "wallets", "balance:solde infinite:infini"),
    _src("boutique", "mouvements", "wafi_ledger", "user_id delta kind reason actor created_at",
         "SELECT delta AS montant, kind AS genre, reason AS motif, "
         f"CASE WHEN actor IS NULL THEN NULL ELSE {_EQUIPE} END AS par, created_at AS le "
         "FROM wafi_ledger WHERE user_id = $1"),
    _own("boutique", "achats", "shop_purchases",
         "kind:genre name:article price:prix status:etat granted:attribue expires_at:expire_le "
         "created_at:le prize:lot_gagne"),
    _src("boutique", "mises", "wafi_stakes", "event_id user_id choice qty paid",
         "SELECT e.title AS evenement, e.kind AS genre, t.choice AS choix, t.qty AS quantite, t.paid AS paye "
         "FROM wafi_stakes t JOIN wafi_events e ON e.id = t.event_id WHERE t.user_id = $1"),
    _own("boutique", "gagnes", "wafi_events", "title:evenement kind:genre closes_at:cloture pot:cagnotte",
         where="winner_id"),
    _own("boutique", "salons_vocaux_loues", "voice_rentals",
         "paid:paye status:etat end_reason:motif_de_fin expires_at:expire_le abandoned:abandonne "
         "created_at:loue_le ended_at:termine_le"),
    _src("boutique", "interdictions_de_location", "voice_rental_bans", "user_id created_at",
         f"SELECT created_at AS le, {_EQUIPE} AS par FROM voice_rental_bans WHERE user_id = $1"),
    _own("boutique", "cadeaux_anniversaire", "birthday_payouts",
         "year:annee amount:montant paid_at:paye_le role_until:role_jusqu_au"),
)

_MODERATION = (
    _src("moderation", "avertissements", "warn", "user_id reason create_time moderator_id",
         "SELECT reason AS motif, to_timestamp(create_time) AS le, "
         f"CASE WHEN moderator_id = $1 THEN 'toi' ELSE {_EQUIPE} END AS par FROM warn WHERE user_id = $1"),
    _own("moderation", "automod", "automod_logs",
         "action reason:motif channel_id:salon created_at:le"),
    _own("moderation", "cas", "automod_cases",
         "status:etat opened_at:ouvert_le decided_at:tranche_le decision"),
    _own("moderation", "verifications", "member_checks",
         "reasons:raisons status:etat created_at:le decided_at:tranchee_le"),
    _own("moderation", "contestations", "appeals",
         "reason:motif status:etat opened_at:ouverte_le decided_at:tranchee_le"),
    _src("moderation", "sanctions_anciennes", "admin_logs", "target_id action_type created_at details",
         "SELECT action_type AS action, created_at AS le, details->>'reason' AS motif "
         "FROM admin_logs WHERE target_id = $1"),
)

_TICKETS = (
    _src("tickets", "tickets", "tickets",
         "id user_id ticket_number subject status created_at closed_at channel_deleted_at last_activity_at "
         "answers type_id transcript_html",
         "SELECT t.id, t.ticket_number AS numero, y.label AS type, t.subject AS sujet, t.status AS etat, "
         "t.created_at AS ouvert_le, t.closed_at AS ferme_le, t.channel_deleted_at AS salon_supprime_le, "
         "t.last_activity_at AS derniere_activite, t.answers AS reponses, t.transcript_html AS transcript "
         "FROM tickets t LEFT JOIN ticket_types y ON y.id = t.type_id WHERE t.user_id = $1 ORDER BY t.id",
         json_columns=("reponses",)),
)

_CONTRIBUTIONS = (
    _own("contributions", "articles", "articles",
         "title:titre slug content:contenu cover_image_url:image published:publie created_at:cree_le "
         "updated_at:modifie_le view_count:vues", where="author_id"),
    _src("contributions", "commentaires", "article_comments", "user_id article_id content created_at updated_at",
         "SELECT a.title AS article, c.content AS contenu, c.created_at AS le, c.updated_at AS modifie_le "
         "FROM article_comments c JOIN articles a ON a.id = c.article_id WHERE c.user_id = $1"),
    _src("contributions", "votes_sur_les_articles", "article_votes", "user_id article_id vote_type created_at",
         "SELECT a.title AS article, v.vote_type AS vote, v.created_at AS le FROM article_votes v "
         "JOIN articles a ON a.id = v.article_id WHERE v.user_id = $1"),
    _src("contributions", "votes_sur_les_commentaires", "comment_votes", "user_id comment_id created_at",
         "SELECT a.title AS article, v.created_at AS le FROM comment_votes v "
         "JOIN article_comments c ON c.id = v.comment_id "
         "JOIN articles a ON a.id = c.article_id WHERE v.user_id = $1"),
    _own("contributions", "medias_envoyes", "media",
         "filename:fichier original_name:nom_d_origine url:adresse size:taille created_at:le",
         where="uploaded_by"),
    _own("contributions", "galerie", "gallery_items",
         "kind:genre file_name:fichier clip_url:clip caption:legende hidden:masque created_at:le",
         where="author_id"),
    _own("contributions", "annonces_de_jeu", "lfg_posts",
         "game_key:jeu starts_at:debut slots:places note created_at:le cancelled_at:annulee_le"),
    _src("contributions", "annonces_rejointes", "lfg_joins", "user_id post_id joined_at",
         "SELECT p.game_key AS jeu, p.starts_at AS debut, j.joined_at AS rejointe_le FROM lfg_joins j "
         "JOIN lfg_posts p ON p.id = j.post_id WHERE j.user_id = $1"),
    _own("contributions", "evenements_organises", "community_events",
         "title:titre description game_key:jeu starts_at:debut ends_at:fin capacity:places status:etat "
         "created_at:cree_le", where="organizer_id"),
    _src("contributions", "messages_dans_les_evenements", "community_events", "title transcript",
         "SELECT title AS evenement, transcript FROM community_events "
         "WHERE transcript @> jsonb_build_array(jsonb_build_object('author_id', $1::bigint::text))",
         json_columns=("transcript",), transform="event_transcript"),
    _src("contributions", "inscriptions", "community_event_signups", "event_id user_id answer signed_at yes_at",
         "SELECT e.title AS evenement, s.answer AS reponse, s.signed_at AS le, s.yes_at AS confirme_le "
         "FROM community_event_signups s JOIN community_events e ON e.id = s.event_id WHERE s.user_id = $1"),
    _src("contributions", "presences", "community_event_presence", "event_id user_id joined_at left_at",
         "SELECT e.title AS evenement, p.joined_at AS arrivee, p.left_at AS depart "
         "FROM community_event_presence p JOIN community_events e ON e.id = p.event_id WHERE p.user_id = $1"),
    _src("contributions", "rappels_recus", "community_event_reminders", "event_id user_id kind sent_at",
         "SELECT e.title AS evenement, r.kind AS rappel, r.sent_at AS le FROM community_event_reminders r "
         "JOIN community_events e ON e.id = r.event_id WHERE r.user_id = $1"),
    _own("contributions", "suggestions", "suggestions",
         "content:contenu status:etat staff_note:note_de_l_equipe created_at:le decided_at:tranchee_le"),
    _src("contributions", "votes_sur_les_suggestions", "suggestion_votes", "user_id suggestion_id vote",
         "SELECT s.content AS suggestion, v.vote FROM suggestion_votes v "
         "JOIN suggestions s ON s.id = v.suggestion_id WHERE v.user_id = $1"),
    _own("contributions", "publicites", "ad_requests",
         "body:texte link:lien price:prix status:etat created_at:le decided_at:tranchee_le"),
    _own("contributions", "recommandations_donnees", "endorsements", "category:categorie created_at:le",
         where="from_user_id"),
    _own("contributions", "recommandations_recues", "endorsements", "category:categorie created_at:le",
         where="to_user_id"),
    _own("contributions", "messages_dans_les_salons_loues", "voice_rental_messages",
         "original_content:texte_d_origine content:texte attachments:pieces_jointes created_at:le "
         "edited_at:modifie_le deleted_at:supprime_le", where="author_id", json_columns=("pieces_jointes",)),
    _own("contributions", "codes_d_invitation", "invite_codes",
         "code uses:utilisations max_uses:maximum expires_at:expire_le is_active:actif created_at:cree_le",
         where="inviter_id"),
    _own("contributions", "invitations_faites", "invite_uses", "invite_code:code joined_at:arrivee_le",
         where="inviter_id"),
    _own("contributions", "arrivee_par_invitation", "invite_uses", "joined_at:arrivee_le", where="invitee_id"),
)

_JOURNAUX = (
    _src("journaux", "mes_actions", "audit_events",
         "actor_id occurred_at kind action source channel_id channel_name success target_id details",
         "SELECT occurred_at, kind, action, source, channel_id, channel_name, success, target_id, details "
         "FROM audit_events WHERE actor_id = $1 ORDER BY occurred_at",
         json_columns=("details",), transform="audit_actor"),
    _src("journaux", "actions_me_concernant", "audit_events",
         "target_id actor_id occurred_at kind action success details",
         "SELECT occurred_at, kind, action, success, details FROM audit_events "
         "WHERE target_id = $1 AND actor_id IS DISTINCT FROM $1 ORDER BY occurred_at",
         json_columns=("details",), transform="audit_target"),
    _src("journaux", "messages_supprimes_en_groupe", "audit_events",
         "kind action occurred_at channel_id channel_name details",
         "SELECT occurred_at, channel_id, channel_name, details FROM audit_events "
         "WHERE kind = 'message' AND action = 'bulk_delete' "
         "AND details->'messages' @> jsonb_build_array(jsonb_build_object('author_id', $1::bigint)) "
         "ORDER BY occurred_at",
         json_columns=("details",), transform="bulk_delete"),
    _src("journaux", "requetes_au_site", "site_requests",
         "user_id occurred_at method path route query status duration_ms ip user_agent",
         "SELECT occurred_at, method, path, route, query, status, duration_ms, ip, user_agent "
         "FROM site_requests WHERE user_id = $1 ORDER BY occurred_at", transform="site_request"),
    _own("journaux", "actions_de_gestion_anciennes", "admin_logs", "action_type:action created_at:le",
         where="actor_id"),
    _equipe("warn", "moderator_id create_time", "'avertissement donné'", "to_timestamp(create_time)",
            "moderator_id"),
    _equipe("ad_requests", "decided_by decided_at", "'publicité tranchée'", "decided_at", "decided_by"),
    _equipe("suggestions", "decided_by decided_at", "'suggestion tranchée'", "decided_at", "decided_by"),
    # Date de publication de l'élément : celle de l'approbation n'est pas enregistrée.
    _equipe("gallery_items", "approved_by created_at", "'élément de galerie approuvé'", "created_at",
            "approved_by"),
    # wafi_events n'a pas de date de création : la clôture prévue en tient lieu.
    _equipe("wafi_events", "created_by closes_at", "'tombola ou pari créé (date de clôture)'", "closes_at",
            "created_by"),
    _equipe("role_rules", "created_by updated_at", "'règle de rôle créée'", "updated_at", "created_by"),
    _equipe("bot_settings", "updated_by key updated_at", "'réglage du bot : ' || key", "updated_at",
            "updated_by"),
    _equipe("site_pages", "updated_by slug updated_at", "'page du site modifiée : ' || slug", "updated_at",
            "updated_by"),
    _equipe("site_permissions", "granted_by permission granted_at", "'droit accordé : ' || permission",
            "granted_at", "granted_by"),
    _equipe("channel_templates", "applied_by template applied_at", "'modèle de salon appliqué : ' || template",
            "applied_at", "applied_by"),
    _equipe("live_sources", "created_by platform created_at", "'alerte live créée : ' || platform",
            "created_at", "created_by"),
    _equipe("live_sources", "updated_by platform updated_at", "'alerte live modifiée : ' || platform",
            "updated_at", "updated_by"),
)

SOURCES: tuple[Source, ...] = (
    _COMPTE + _ACTIVITE + _BOUTIQUE + _MODERATION + _TICKETS + _CONTRIBUTIONS + _JOURNAUX
)

_CATALOGUE = "catalogue, sans donnée de membre"
_REGLAGE = "réglage, sans donnée de membre"
EXCLUDED_TABLES: dict[str, str] = {
    **dict.fromkeys(
        ("achievements", "article_tags", "grades", "quest_templates", "shop_items", "site_games", "tags",
         "ticket_types", "weekly_quests"), _CATALOGUE),
    **dict.fromkeys(
        ("ad_config", "automod_config", "bot_heartbeats", "bump_reminder_state", "command_permissions",
         "community_event_config", "guild_stats_snapshots", "live_announced", "moderation_reports",
         "push_state", "schema_migrations", "ticket_panels", "voice_room_config"), _REGLAGE),
    "command_status": "réglage ; disabled_by_name est un nom, impossible à rattacher à un compte",
    "verification": "secret : jetons de vérification de la connexion",
}

_TECHNIQUE = "technique"
_SECRET = "secret"
_TIERS = "identité d'un tiers"
_BOT = "interne au bot"
_PSEUDO = ("pseudo d'un membre de l'équipe, impossible à rattacher à un compte ; "
           "l'action figure dans audit_events")
_FILTRE = "identifiant du membre lui-même ou clé de rattachement"


def _ignore(**reasons: str) -> dict[str, str]:
    """``_ignore(secret="a b", technique="c")`` -> {colonne: raison}."""
    labels = {"technique": _TECHNIQUE, "secret": _SECRET, "tiers": _TIERS, "bot": _BOT,
              "pseudo": _PSEUDO, "cle": _FILTRE}
    return {column: labels[name] for name, columns in reasons.items() for column in columns.split()}


IGNORED_COLUMNS: dict[str, dict[str, str]] = {
    "account": _ignore(technique="id", secret="accessToken refreshToken idToken password"),
    "activity_daily": _ignore(),
    "ad_requests": _ignore(technique="id", bot="message_id review_channel_id review_message_id"),
    "admin_logs": _ignore(technique="id", tiers="actor_name target_name"),
    "appeals": _ignore(technique="id guild_id ticket_channel_id", pseudo="decided_by"),
    "article_comments": _ignore(technique="id parent_comment_id"),
    "articles": _ignore(technique="id"),
    "audit_events": _ignore(technique="id channel_id request_id", tiers="actor_name target_name"),
    "automod_cases": _ignore(technique="id guild_id ticket_channel_id", pseudo="decided_by",
                             bot="last_reminder_at locked_channel_ids"),
    "automod_logs": _ignore(technique="id guild_id"),
    "birthday_payouts": _ignore(cle="user_id", bot="role_id role_removed announced role_given notified"),
    "bot_settings": _ignore(secret="value"),
    "channel_templates": _ignore(technique="channel_id roles"),
    "community_events": _ignore(
        technique="id guild_id", bot="channel_id message_id thread_id voice_channel_id start_announced warned "
        "closed_at report_published transcript_at", tiers="report"),
    "community_event_presence": _ignore(technique="id"),
    "endorsements": _ignore(technique="id"),
    "gallery_items": _ignore(technique="id message_id channel_id clip_provider"),
    "invite_codes": _ignore(technique="updated_at"),
    "invite_uses": _ignore(technique="id"),
    "lfg_posts": _ignore(technique="id"),
    "live_sources": _ignore(
        technique="id guild_id external_id discord_channel_id ping_role_id seeded message enabled",
        tiers="display_name"),
    "media": _ignore(technique="id"),
    "member_checks": _ignore(technique="id guild_id message_id", pseudo="decided_by"),
    "role_rules": _ignore(technique="id condition_type condition_value role_id create_role_name "
                          "create_role_color remove_when_lost exclusive_group active reconcile previous_role_id"),
    "session": _ignore(technique="id", secret="token"),
    "shop_purchases": _ignore(technique="id item_id role_id", bot="reminded_for grant_started"),
    "site_pages": _ignore(technique="title body_md"),
    "site_permissions": _ignore(technique="discord_role_id"),
    "site_requests": _ignore(technique="id", secret="body"),
    "staff_profiles": _ignore(),
    "suggestions": _ignore(technique="id guild_id channel_id message_id thread_id"),
    "tickets": _ignore(technique="guild_id channel_id panel_id",
                       bot="last_author_is_owner last_staff_message_id owner_read_message_id"),
    "user": _ignore(technique="id email emailVerified"),
    "user_notifications": _ignore(technique="id related_id"),
    "user_sessions": _ignore(technique="id", secret="access_token refresh_token"),
    "push_subscriptions": _ignore(technique="id", secret="endpoint p256dh auth"),
    "user_voice_data": _ignore(technique="purged_at"),
    "voice_rental_bans": _ignore(pseudo="banned_by"),
    "voice_rental_messages": _ignore(technique="message_id rental_id", cle="author_name"),
    "voice_rentals": _ignore(technique="id item_id channel_id control_message_id",
                             bot="reminded_48 reminded_24 reminded_2"),
    "wafi_events": _ignore(technique="id options item_id ticket_price max_per_user status",
                           bot="channel_id message_id winning announced closed_shown"),
    "wafi_ledger": _ignore(technique="id"),
    "warn": _ignore(technique="id"),
}

# Secrets qui ne doivent jamais être lus par une source.
FORBIDDEN: frozenset[tuple[str, str]] = frozenset(
    [("session", "token"), ("site_requests", "body")]
    + [("account", c) for c in ("accessToken", "refreshToken", "idToken", "password")]
    + [("user_sessions", c) for c in ("access_token", "refresh_token")]
    + [("push_subscriptions", c) for c in ("endpoint", "p256dh", "auth")]
    + [("verification", c) for c in ("id", "identifier", "value", "expiresAt", "createdAt", "updatedAt")]
)


def unclassified(columns: dict[str, set[str]]) -> list[str]:
    """Tables (« table ») et colonnes (« table.colonne ») de la base absentes du classement."""
    read: dict[str, set[str]] = {}
    for source in SOURCES:
        read.setdefault(source.table, set()).update(source.columns)
    missing: list[str] = []
    for table, names in columns.items():
        if table in EXCLUDED_TABLES:
            continue
        if table not in read:
            missing.append(table)
            continue
        known = read[table] | set(IGNORED_COLUMNS.get(table, {}))
        missing += [f"{table}.{name}" for name in names - known]
    return sorted(missing)
