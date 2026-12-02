# Modération (suite) : rapport hebdo, vérification des nouveaux, contestation

Date : 2026-12-02. Décisions prises par Claude sur délégation de l'utilisateur (« je te laisse gérer »).
Chaque choix ci-dessous est un **ruling** : à corriger si la réalité du serveur diffère.

## Objectifs
- Le staff voit chaque semaine, sans rien chercher, ce que la modération a fait.
- Les comptes suspects sont signalés à l'arrivée ; le staff tranche en un clic.
- Un membre sanctionné peut contester ; le staff décide, la trace reste.

## Non-objectifs
- Aucune modification des permissions de salons ni de rôles à l'arrivée d'un membre (risque trop élevé sur un serveur en production).
- Pas de sanction automatique sur le seul critère d'un compte jeune.

## 1. Rapport hebdomadaire
- Tâche bot, **lundi 09:00 (Europe/Paris)**, couvre les 7 jours écoulés. Une table `moderation_reports(week_start DATE PRIMARY KEY, sent_at)` empêche tout double envoi, même après un redémarrage.
- Contenu (embed) : infractions automod par règle, membres les plus touchés (5), cas ouverts / levés / exclus / en attente, sanctions manuelles (`audit_events` kind `sanction`, par action), contestations (ouvertes / acceptées / refusées), comptes signalés à l'arrivée (approuvés / exclus / en attente).
- Salon : réglage `mod_report_channel` ; à défaut le salon du journal automod ; à défaut rien n'est envoyé (journalisé).
- Aucun ping. Commande `/moderation rapport` pour le générer à la demande (staff).

## 2. Vérification des nouveaux
- Critères (fonction pure, testée) : compte de moins de `raid_account_age_days` jours (réglage automod existant, 7) ; avatar par défaut. Un compte qui remplit le premier critère est « suspect » ; l'avatar seul ne suffit pas.
- Un suspect déclenche un message dans le salon du journal automod (ou d'alerte) avec les boutons persistants **Approuver** / **Exclure** (staff seulement). Rien n'est restreint avant la décision.
- Table `member_checks(id, guild_id, user_id, reasons TEXT[], status pending|approved|kicked|left, created_at, decided_at, decided_by)`.
- Un membre déjà approuvé n'est pas resignalé. Un départ avant décision passe le statut à `left`.
- Les bots sont ignorés.

## 3. Contestation
- Commande `/contester` (tout membre) : ouvre un ticket contenant le dossier (avertissements, infractions automod des 30 jours, cas automod). Un seul appel ouvert à la fois. Motif libre.
- Table `appeals(id, guild_id, user_id, ticket_channel_id, status open|accepted|rejected, reason, opened_at, decided_at, decided_by)`.
- Boutons staff dans le ticket : **Accepter** (les strikes automod antérieurs ne comptent plus, le mute éventuel est levé via `lift_case`) / **Refuser**. Le membre reçoit un DM avec la décision.
- Effet d'une acceptation sur les strikes : `count_strikes` prend aussi en compte la dernière contestation acceptée (même mécanisme que la décision d'un cas).
- Les avertissements manuels ne sont pas supprimés (le staff les retire à la main s'il le souhaite) : pas d'effacement silencieux de l'historique.

## Approches considérées
1. Tout en un cog : rejeté, trois responsabilités.
2. Trois modules indépendants partageant `automod_store` pour les strikes : **retenu**.
3. Vérification par restriction de rôle (quarantaine) : rejeté, trop risqué sans connaître le détail des permissions du serveur.

## Reste au constructeur
- Textes exacts des embeds ; limites Discord (1024 caractères par champ).
- Site : lecture du rapport et des contestations dans `/admin/moderation` (web-api en lecture seule) dans un second temps.
