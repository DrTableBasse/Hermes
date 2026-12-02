# Chantier 2.1 — Automod (design)

Premier des quatre sous-projets du chantier « Modération » (automod → vérification des nouveaux → contestation → rapport hebdo). Les trois autres ont chacun leur design.

## Intention

Le serveur doit pouvoir grossir sans que le staff lise chaque message. L'automod retire seul les infractions évidentes, journalise tout, et, quand un membre en accumule trop, le met en retrait et confie la décision au staff via un ticket. Pas de douleur actuelle : c'est de l'anticipation, donc des réglages prudents par défaut et tout réglable.

## Objectifs

- Détecter automatiquement : mots bloqués, spam en rafale, mentions de masse, liens d'invitation Discord externes.
- Supprimer le message, journaliser (`automod_logs`), envoyer un DM bref « infraction N/5 ».
- Au 5ᵉ strike (fenêtre glissante, 7 jours par défaut) : poser le rôle `mute`, ouvrir un ticket avec le dossier, laisser le staff décider.
- Tout est manipulable **sur le site et sur Discord** (`/automod …`), sur la même config en base.
- Anti-raid : un afflux de comptes neufs lève une alerte staff (pas un strike).

## Non-objectifs

- Pas de sanction automatique au-delà du mute + ticket (pas de kick/ban/timeout automatique).
- Pas de filtre par IA ni de détection d'images.
- Pas de dossier dans un salon staff séparé (variante « B » : réglage ultérieur possible).
- La vérification des nouveaux, la contestation et le rapport hebdo ne sont pas dans ce lot ; l'anti-raid ne fait qu'alerter.

## Anti-objectifs (échec même si « ça marche »)

- Sanctionner à tort un modérateur, un admin ou un salon exempté.
- Un membre muté qui ne peut pas écrire dans son propre ticket.
- Une modif du site et une modif Discord qui divergent.
- Du code bloquant dans la boucle d'événements partagée avec l'API interne.

## Contraintes

- Bot et web-api : async uniquement ; l'API interne partage la boucle du bot (voir `CLAUDE.md`, « Key Design Constraints »).
- Le site passe par `web-api` → API interne du bot (jeton `BOT_API_TOKEN`) ; jamais d'accès direct à Discord depuis le site.
- Migration idempotente `db/migrations/028_automod.sql`, reflétée dans `db/init.sql`, appliquée par `db/migrate.sh`.
- Rôle `mute` existant : id `777129457227923456`, position 64, sous le rôle du bot, 0 membre (relevé le 2026-12-02). Les tickets Hermes donnent l'accès au staff par le réglage `staff_roles` ; le rôle `ticket` (id `777141637046337586`) est un reste d'un ancien outil, ignoré.
- `automod_config` et `automod_logs` existent dans `db/init.sql` mais aucun code ne les utilise.

## Approches considérées

Dossier au 5ᵉ strike :

- **A (retenue)** : ticket normal, premier message riche (5 infractions, messages supprimés, salons, dates) + boutons « Lever le mute », « Avertir », « Exclure ». Réutilise `bot/cogs/system/ticket_manager.py` ; un seul endroit pour le staff.
- B : salon de dossier staff séparé + ticket pour le membre. Plus propre pour des preuves sensibles, mais deux endroits et plus de code. Gardée comme réglage futur.
- C : simple alerte dans le salon d'alertes. Trop légère, le membre ne peut pas s'expliquer.

Sanction : le timeout natif ne convient pas (il bloque aussi l'écriture dans le ticket) ; on utilise le rôle `mute`.

## Décisions prises avec l'utilisateur

- Réponse automatique, jusqu'à 5 infractions ; à la 5ᵉ : ticket + mute dans les autres salons, le staff décide.
- Fenêtre de comptage : glissante, **7 jours**, réglable.
- Réutiliser le rôle `mute` existant (confirmé).
- Spam : plus restrictif que le défaut actuel (3 msg / 5 s) ; viser les rafales massives sur 1 à 2 s.
- Détections de départ : mots bloqués, spam, mentions de masse, invitations Discord (liste blanche), alerte anti-raid ; exemptions modérateurs/admins/salons choisis.
- DM à chaque infraction (« infraction N/5 », règle nommée) ; DM fermé = silence, pas de message public.
- Le mute ne s'expire pas ; rappel dans le salon d'alertes après 24 h puis toutes les 24 h tant que le ticket n'a pas de décision.

## Conception

**Config** (`automod_config`, une ligne par serveur), colonnes à ajouter : un interrupteur par détection, `spam_threshold` / `spam_window_seconds`, `strike_threshold`, `strike_window_days`, `mute_role_id`, `invite_whitelist`, salons et rôles exemptés, `raid_*` (seuil, fenêtre, âge de compte), `reminder_hours`. Le bot la relit sur notification de l'API interne (site) ou à l'écriture d'une commande (Discord), avec le rechargement périodique existant en filet.

**Détection** : un cog `bot/cogs/moderation/automod.py` écoute `on_message`, applique les détections dans l'ordre, supprime, écrit dans `automod_logs`, compte les strikes de la fenêtre. Un état en mémoire par utilisateur sert au spam ; un strike ne se compte qu'une fois par message.

**5ᵉ strike** : le bot pose `mute_role_id`, crée le ticket (la création est extraite de `_create_ticket` dans une fonction sans interaction, réutilisée par `/newticket`), poste le dossier et les boutons, et note le cas dans une nouvelle table `automod_cases` (membre, salon du ticket, ouverture, statut, décideur, décision). Le membre muté garde l'écriture dans son ticket par une permission de salon propre à ce ticket. Pendant un cas ouvert, pas de nouveau cas ; « Lever le mute » ferme le cas et remet le compteur à zéro à partir de cette date.

**Commandes `/automod`** : état, activer/désactiver une détection, régler les seuils, mots bloqués (ajout/retrait/liste), exemptions, rôle de mute, audit du rôle, lister/lever les cas.

**Site** : page admin « Automod » (réglages, journal filtrable, cas ouverts avec lever/exclure), via `web-api` et l'API interne ; alertes dans le salon d'alertes existant.

**Audit du rôle `mute`** : vérification en lecture seule, salon par salon (texte, forum, vocal, catégories), des permissions qui refusent écriture, voix, création de fils et réactions. Le rapport liste les salons non couverts ; la correction n'est jamais faite sans validation de l'utilisateur.

## Choix de l'auteur (à relire)

- Spam par défaut : **6 messages en 2 secondes** (au lieu de 3 en 5 s).
- Anti-raid par défaut : 8 comptes de moins de 7 jours arrivés en 60 s.
- Rappel de ticket : 24 h, toutes les 24 h.
- Table `automod_cases` plutôt que d'étendre `tickets`.

## Laissé au constructeur

- Noms exacts des colonnes et des commandes ; découpage des fichiers et des tests ; présentation de la page du site (suivre l'existant) ; vérification de l'intent « contenu des messages » du bot ; messages exacts des DM et des embeds (style `embed_style`).
