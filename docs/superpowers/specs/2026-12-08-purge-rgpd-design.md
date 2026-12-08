# Purge RGPD des anciennes données — design

Date : 2026-12-08. Statut : **à valider par le propriétaire** (aucun code avant).

## Intention

Les mentions légales disent aujourd'hui que profil, activité, boutique, sanctions et tickets sont gardés
« tant que le service existe, y compris après votre départ du serveur ». Le propriétaire a donné son accord
de principe pour une durée limitée : **2 ans après le départ du serveur, 3 ans pour les sanctions**. Le but
est de tenir la promesse RGPD de limitation de la conservation sans gêner le staff (un membre exclu qui
revient vite garde son dossier) ni casser ce que voient les autres membres.

Le propriétaire a délégué les décisions de ce chantier ; tout ce qui suit est marqué **(choix de Claude)**
quand il n'en a pas parlé.

## Objectifs

- Effacer automatiquement, chaque jour, ce qui désigne un membre parti depuis plus de 2 ans.
- Garder ses sanctions jusqu'à 3 ans après le départ, puis tout effacer : il ne reste rien qui le désigne.
- Un membre qui revient avant l'échéance garde tout ; le délai repart de zéro à son prochain départ.
- Garde-fou : toute nouvelle colonne de la base doit avoir une règle de purge (comme pour l'export).

## Non-objectifs

- Rien sur Discord : les messages restent sur Discord, qui en est responsable.
- Les journaux (`audit_events` 365 j, `site_requests` 90 j), les messages des salons loués (90 j) et les
  transcriptions d'événements (90 j) ont déjà leur purge : on n'y touche pas.
- Les sauvegardes (environ 6 mois) ne sont pas réécrites : une donnée purgée y reste au plus 6 mois, et les
  mentions légales le disent.
- Pas de durée de conservation pour les membres **présents** (une sanction d'un membre toujours là reste).
- Pas de page du site pour la purge.

## Anti-objectifs (échec même si « ça marche »)

- Effacer un membre **présent**, même une seule fois.
- Laisser des pièces, des tickets ou des publicités dans un état incohérent (une boucle du bot qui recrée
  un ticket, une mise orpheline dans une tombola ouverte).
- Faire disparaître le contenu d'un autre membre (un article, une discussion) parce qu'un participant est
  parti.

## Contraintes trouvées dans le code

- **Aucune date de départ n'existe.** `user_voice_data.is_member` est un booléen ; au démarrage, `bot/main.py`
  le remet à faux pour tous avant de resynchroniser. Une purge qui lirait `is_member` pendant ce démarrage
  verrait tout le serveur parti.
- Beaucoup de tables du membre ont `REFERENCES user_voice_data(user_id) ON DELETE CASCADE`.
- `web-api` fait déjà tourner des boucles dans son `lifespan` (purge de `site_requests`) et contient le
  registre RGPD (`web-api/rgpd/registry.py`).
- Seules les fonctions SQL appelées par le bot modifient un solde (CLAUDE.md, WafiPiece).

## Approches envisagées

1. **Règles de purge à côté du registre, exécutées par web-api (retenue).** Un dictionnaire `PURGE` dans
   `web-api/rgpd/` donne une règle par colonne ; une boucle quotidienne de web-api l'applique. Le registre
   et la purge vivent au même endroit ; le test qui exige que toute colonne soit classée couvre les deux.
   Coût : web-api ne voit pas Discord, il doit demander au bot qui est présent.
2. Une fonction SQL `rgpd_purge(user_id)` appelée par une boucle du bot. Atomique et proche des données, mais
   chaque nouvelle table impose de réécrire une fonction en migration, et la couverture se vérifie mal.
3. Une cog du bot avec ses propres règles. Le bot voit Discord, mais les règles seraient en double du
   registre, qui est dans web-api.

Le propriétaire a délégué le choix : **approche 1 (choix de Claude)**.

## Design

### 1. Date de départ (bot + migration)

Migration `063_rgpd_purge.sql` (idempotente, reflétée dans `init.sql`) :
- `user_voice_data.left_at TIMESTAMPTZ` (NULL = présent ou inconnu) et `user_voice_data.purged_at
  TIMESTAMPTZ` (étape 1 faite).
- les colonnes à anonymiser qui sont `NOT NULL` deviennent nullables (ex. `articles.author_id`,
  `gallery_items.approved_by`, `warn.moderator_id`).
- **clés étrangères vers `user_voice_data`** : celles des données propres au membre passent en
  `ON DELETE CASCADE` (aujourd'hui `warn` et `user_message_stats` n'en ont pas) ; celles d'un contenu lu par
  d'autres (`articles.author_id`, `media.uploaded_by`…) passent en `ON DELETE SET NULL`. Ainsi la suppression
  de la ligne à l'étape 2 ne peut ni échouer ni emporter un contenu à garder.
- la fonction `wafi_forget(user_id)` (voir § 5).

Bot :
- `on_member_remove` : `left_at = NOW()` (en plus de `is_member = FALSE`).
- `sync_member` (arrivée, retour, démarrage) : `left_at = NULL`, `purged_at = NULL`.
- Démarrage, **seulement après une synchronisation complète réussie** : `left_at = COALESCE(last_seen,
  updated_at, NOW())` pour `is_member = FALSE AND left_at IS NULL`. Cette même règle donne une date aux
  membres déjà partis avant le déploiement : `last_seen` est la dernière fois que le bot les a vus présents
  **(choix de Claude)**. Si la synchronisation échoue, aucune date n'est posée.

`left_at` et `purged_at` entrent dans `registry.py` (`left_at` exporté sous `parti_le`, `purged_at` en
`technique`).

### 2. Qui est purgé, et quand

Point de départ des deux délais : **la date de départ** (lecture littérale de la consigne ; **choix de
Claude**, le propriétaire ayant délégué). Conséquence assumée : un membre présent garde ses sanctions.

**Membres bannis (choix de Claude)** : l'étape 1 s'applique à 2 ans comme pour tout le monde, mais
**l'étape 2 attend tant que le ban Discord est actif** : le staff garde le motif pour juger une demande de
levée. Au débannissement, l'étape 2 se fait au passage suivant si les 3 ans sont déjà dépassés. La route
`/members/present` (§ 3) renvoie aussi les identifiants bannis, lus dans la liste des bans du serveur.

- **Étape 1** — `left_at < now() - 2 ans`, `purged_at IS NULL`, `is_member = FALSE` : tout est effacé ou
  anonymisé sauf les sanctions ; la ligne `user_voice_data` est réduite à `user_id`, `left_at`,
  `purged_at`, `is_member` (pseudo, surnom, avatar, statistiques vidés).
- **Étape 2** — `left_at < now() - 3 ans` : sanctions effacées, puis la ligne `user_voice_data` elle-même.
  Après l'étape 2, l'identifiant n'apparaît plus nulle part (hors limites listées § 8).

**Identifiants orphelins** (présents dans des tables du membre ou dans `user."discordId"`, sans ligne
`user_voice_data` : anciens de la v1, comptes du site jamais vus sur le serveur) : le délai part de la date
la plus récente trouvée dans leurs lignes ; sans aucune date, ils ne sont pas purgés et sont listés par
l'aperçu **(choix de Claude)**.

### 3. Vérification auprès de Discord (anti-objectif n° 1)

Avant de purger qui que ce soit, web-api demande au bot une nouvelle route interne
`POST /members/present` (`{ids: [...]}` → `{present: [...], banned: [...]}`), qui répond d'après le cache
des membres du serveur et la liste des bans, et **refuse (503)** tant que ce cache n'est pas complet (bot en
train de démarrer) ou si la liste des bans ne peut être lue. Tous les candidats y passent, orphelins compris. Si le bot ne
répond pas, refuse, ou si le dernier `bot_heartbeats` a plus de 5 minutes, **la purge ne fait rien ce
jour-là** et le note au journal. Un identifiant présent est retiré de la liste et sa date de départ remise à
NULL.

Chaque membre est ensuite traité dans **sa propre transaction**, qui commence par reverrouiller sa ligne
`user_voice_data` (`FOR UPDATE`) et revérifier `is_member = FALSE` et `left_at` : un retour arrivé entre-temps
annule son traitement.

### 4. Règles par colonne (`PURGE`)

Chaque colonne de la base reçoit une règle, classée dans `web-api/rgpd/purge.py` à côté du registre :

| Règle | Effet | Exemples |
|---|---|---|
| `delete` (étape 1) | supprimer les lignes du membre | statistiques, XP, séries, succès, quêtes, notifications, préférences et abonnements push, sessions, compte du site (`user` puis `session`/`account` en cascade), anniversaire, ancienneté et paliers, achats, locations terminées, annonces LFG et inscriptions, recommandations données et reçues, inscriptions/présences/rappels d'événements, publicités tranchées, votes, tickets fermés dont il est l'auteur (hors tickets de sanction), invitations, fiche équipe, galerie (et le fichier dans `/app/media`) |
| `anonymize` (étape 1) | mettre la colonne à NULL, garder la ligne | auteur d'un article, d'un commentaire, d'une suggestion (affichés « Ancien membre »), auteur d'un média utilisé dans un article, organisateur d'un événement passé |
| `staff` (étape 1) | NULL quand la ligne est celle d'un **autre** | `wafi_ledger.actor`, `warn.moderator_id`, tous les `decided_by`, `approved_by`, `created_by`, `updated_by`, `granted_by`, `applied_by`, `banned_by`, `admin_logs.actor_id`/`actor_name` |
| `json` (étape 1) | retirer l'identifiant et le pseudo d'un JSON | `community_events.report` (listes de présents) |
| `sanction` (étape 2) | supprimer à 3 ans | `warn`, `automod_logs`, `automod_cases`, `appeals`, `member_checks` (statut `kicked` ; les autres partent à l'étape 1), `admin_logs` où il est la cible, `voice_rental_bans`, tickets liés à un cas automod ou à une contestation |
| `keep` | rien à faire, avec la raison | catalogues, réglages, colonnes techniques, journaux déjà purgés par leur propre durée |

Commentaires, articles et suggestions sont **anonymisés plutôt que supprimés** pour ne pas casser les
discussions et les pages lues par d'autres **(choix de Claude)**. Le texte reste ; le membre n'est plus
rattaché. `command_status.disabled_by_name` est mis à NULL quand il égale le pseudo connu du membre.

Le classement exact table par table est laissé au constructeur, dans ces familles ; le test du § 7 l'oblige
à n'en oublier aucune.

### 5. Pièces

`wafi_forget(user_id)` (fonction SQL, migration 063) supprime `wallets` et `wafi_ledger` du membre, ses
mises sur des événements **clos**, ses `birthday_payouts`, et met `wafi_events.winner_id` à NULL. Elle
refuse si une mise sur un événement ouvert ou une publicité non tranchée existe. **Exception assumée à la
règle « seul le bot appelle les fonctions de pièces »** : web-api l'appelle, pour la purge seulement
(CLAUDE.md sera mis à jour). La WafiPiece n'a aucune valeur réelle : aucune obligation comptable ne
justifie de garder ces lignes.

### 6. États non finaux : on saute le membre

Un membre n'est pas purgé (ni à l'étape 1 ni à l'étape 2) s'il a : un ticket ouvert (`status = 'open'`),
ou fermé dont le salon n'est pas encore supprimé tant que la fermeture date de moins de 7 jours
(`closed_at` renseigné ; au-delà, ou sans `closed_at`, le bot ne reprend plus le ticket et il ne bloque
plus : un ticket v1 sans dates ou un statut inattendu ne bloque donc jamais), une publicité en attente ou en cours de publication, une mise sur une tombola ou un pari
ouvert, une location de salon vocal en cours, un cas automod ou une contestation ouverts, un événement à
venir qu'il organise. Il est repris au passage suivant, quand l'état est final. L'aperçu et le rapport le
listent avec la raison.

### 7. Exécution, essai à blanc, activation

- Boucle dans le `lifespan` de web-api, une fois par jour à **04:30 (Paris)**, après la sauvegarde de 03:30 :
  la dernière sauvegarde contient donc toujours l'état d'avant la purge.
- Variable `RGPD_PURGE` (`.env.example`) : `essai` par défaut — calcule tout, n'efface rien, écrit le
  résultat dans `web-api.log` ; `actif` — efface. Toute autre valeur : rien.
- Aperçu à la demande : `python -m rgpd --purge-apercu` liste, pour chaque membre concerné, identifiant,
  pseudo, date de départ, étape, nombre de lignes par table, ou raison du saut ; liste aussi les orphelins
  sans date.
- Après chaque passage réel : une ligne `audit_events` (source `site`, kind `rgpd`, action `purge`) avec les
  **nombres seulement** (membres par étape, sautés), jamais d'identifiant. Échec (exception, bot
  injoignable trois jours de suite) : alerte dans le salon d'alertes, sans ping.
- **Mise en service** : déployer en `essai`, lancer l'aperçu en production, le remettre au propriétaire,
  et ne passer en `actif` qu'avec son accord. L'effacement est irréversible, hors 6 mois de sauvegardes.

### 8. Limites assumées (à écrire dans les mentions légales)

- Le texte d'un membre parti dans la **transcription du ticket d'un autre** reste tant que ce ticket existe
  (il appartient au dossier de l'autre ; le HTML ne se nettoie pas de façon fiable).
- Les sauvegardes gardent tout au plus 6 mois de plus.
- Les commentaires, articles et suggestions anonymisés gardent leur texte : s'il contient le nom du membre,
  il y reste.
- Le texte libre écrit par un membre peut subsister dans les lignes d'autres personnes : l'aperçu d'une
  réponse de ticket dans la notification d'un autre membre, le motif d'un mouvement de pièces.
- Pour les départs antérieurs au déploiement, la date de départ est **estimée** (dernière fois vu) : la purge
  peut venir un peu avant les 2 ans réels.
- Un identifiant sans ligne `user_voice_data` (orphelin) reçoit à l'étape 1 une ligne réduite qui fige sa date
  de départ ; les délais suivants partent de cette date.

### 9. Règles écrites que cette purge renverse (à mettre à jour dans CLAUDE.md)

- `member_tenure` « jamais écrasée » : effacée à 2 ans ; un membre qui revient après repart de sa date
  Discord.
- `tenure_milestones` « à garder » : effacés avec l'ancienneté (sinon pas de félicitation au nouveau palier).
- `birthday_payouts` et `wafi_ledger` « restent » : effacés à 2 ans (§ 5).
- « Les avertissements manuels ne sont jamais effacés automatiquement » : vrai tant que le membre est là ;
  effacés 3 ans après son départ.

### 10. Tests

- **Couverture** (job `db:export`, base reconstruite) : chaque colonne du schéma réel a une règle `PURGE`,
  sinon échec — même principe que `unclassified`.
- **Purge sur base réelle** (`ci/test-purge.sh`, base jetable) : un membre X parti depuis 2 ans + 1 jour,
  présent dans toutes les tables et cité dans les lignes des autres (y compris comme membre de l'équipe) ;
  un membre présent ; un parti récent ; un parti bloqué par un état non final. Après la purge, on cherche
  l'identifiant **et le pseudo** de X dans le dump complet : seules les sanctions et les limites du § 8 (sur
  une liste explicite) peuvent rester. Puis on avance à 3 ans + 1 jour : plus rien. Les trois autres
  membres sont intacts, et le nombre de lignes de chaque table ne baisse que de ce qui est prévu (aucune
  cascade inattendue, articles et commentaires anonymisés toujours là). Un membre banni garde ses
  sanctions à 3 ans + 1 jour.
- web-api utilise le même rôle PostgreSQL que le bot (`PG_USER`) : aucun droit à ajouter.
- Bot : `left_at` posé au départ, effacé au retour, non posé si la synchronisation de démarrage échoue ;
  `/members/present` refuse tant que le cache n'est pas complet.
- web-api : bot injoignable ou battement trop vieux → rien n'est effacé ; `essai` n'efface rien ; retour
  pendant le passage → membre épargné.

### 11. Documents à mettre à jour

`docs/ops/mentions-legales.md` (durées, limites, sauvegardes) à republier, `docs/ops/registre-traitements.md`
(colonne « Durée appliquée »), CLAUDE.md (section « Purge RGPD » + règles du § 9), `.env.example`.

## Laissé au constructeur

- Le classement colonne par colonne dans les familles du § 4, et les colonnes `NOT NULL` à assouplir.
- L'ordre des suppressions dans une transaction (contraintes de clés étrangères).
- Le format exact de l'aperçu et du rapport.
- La façon d'identifier les tickets de sanction (par `automod_cases.ticket_channel_id` /
  `appeals.ticket_channel_id` ou autrement).
