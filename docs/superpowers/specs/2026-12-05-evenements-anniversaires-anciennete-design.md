# Chantier 4 : ancienneté, anniversaires, événements

Date : 2026-12-05. Conçu avec le propriétaire ; les choix marqués « (choix de Claude) » ont été
proposés par Claude et acceptés en bloc, ils restent révisables.

## Intention

SaucisseLand commence à organiser des événements, mais les joueurs n'y font pas attention.
Le chantier vise l'**engagement** : rendre les événements impossibles à rater (rappels, salon
dédié, compte rendu) et reconnaître la fidélité des membres (ancienneté, anniversaire).

Succès : un membre inscrit à un événement est prévenu assez tôt et assez souvent pour venir ;
le staff voit après coup qui est venu ; les membres fidèles reçoivent un rôle visible ;
chaque anniversaire déclaré est fêté une fois par an.

### Non-objectifs

- Pas d'appui sur les « événements programmés » natifs de Discord : tout est construit.
- Pas de création d'événements par les membres (« Qui joue ce soir ? » couvre déjà les parties
  improvisées).
- Pas de récompense en pièces ou en XP pour la présence à un événement (pour l'instant).
- Pas d'année de naissance, pas d'âge.
- Pas de reconstitution de l'ancienneté d'avant la dernière arrivée Discord.
- Un seul serveur Discord (voir mémoire projet) : pas de multi-serveur.

### Anti-objectifs (échecs même si « ça marche »)

- Noyer les membres sous les annonces ou les mentions : seules les mentions décrites ici existent.
- Créer des pièces hors des fonctions SQL prévues, ou pouvoir toucher deux fois le cadeau
  d'anniversaire dans la même année.
- Laisser un salon d'événement vivre au-delà de sa plage, ou donner à un membre une permission
  de salon qui passe outre le rôle `mute`.

## Approches envisagées

- **A. Tout d'un bloc** (une branche, une migration, un déploiement) : une seule relecture, mais
  gros, et l'enregistrement des dates d'arrivée attendrait la fin des événements.
- **B. Trois livraisons dans un même design** : ancienneté, puis anniversaires, puis
  événements ; chacune relue, déployée et essayée en vrai avant la suivante.

**Retenue : B**, choisie par le propriétaire. L'ancienneté est urgente (chaque jour sans
enregistrement est une arrivée qu'on ne note pas chez nous) et les événements, environ deux
tiers du travail, méritent d'être essayés seuls. Un plan par livraison, une migration par
livraison (049, 050, 051 à date d'écriture).

---

## Livraison 1 : ancienneté

### Décidé

- **Référence** : la date d'arrivée telle que Discord la connaît (`member.joined_at`, donc la
  **dernière** arrivée), pour tout le monde, au déploiement. Tant pis pour les plus anciens.
- **À partir du déploiement, la date est enregistrée en base** et ne bouge plus : un membre qui
  part et revient garde la date notée (choix de Claude, cohérent avec la décision du
  2026-12-02 « conservée après un départ »).
- Table à part (pas dans une table de stats), effaçable sur demande (RGPD).
- Paliers **1, 2, 3 et 5 ans** : rôle automatique via le moteur de rôles, nouvelle condition
  `seniority_days` (ou équivalent) dans `bot/utils/role_rules.py` (`CONDITIONS`, `MemberStats`),
  réglable sur la page des règles de rôles du site comme les autres.
- Affichage « Membre depuis le 12 mars 2022 (2 ans) » sur le profil du site et dans `/stats`.
- Au passage d'un palier, message de félicitations dans le salon des annonces de succès
  (choix de Claude), sans mention de masse.

### Comportement

- Table proposée `member_tenure (user_id PK, joined_at TIMESTAMPTZ NOT NULL, source TEXT, recorded_at)`.
  `source` : `discord_backfill` (date Discord au premier enregistrement) ou `join_event`.
- Insertion **jamais écrasante** : `INSERT … ON CONFLICT DO NOTHING`.
- `on_member_join` : insère si absent (le membre qui revient garde sa ligne).
- Au démarrage (et à la reconnexion) : parcours des membres présents, insertion de ceux qui
  manquent avec `member.joined_at` ; rattrape les arrivées survenues bot arrêté.
- Les bots Discord sont ignorés.
- Le palier se calcule en jours depuis `joined_at`, jour de Paris. Le moteur de rôles réévalue
  déjà périodiquement ; un palier franchi pendant la nuit est attribué au passage suivant.
- Le message de félicitations n'est envoyé qu'une fois par membre et par palier (trace en base,
  pour ne pas le répéter après un redémarrage ou une réattribution).
- Effacement RGPD : suppression de la ligne ; elle sera recréée avec la date Discord actuelle
  si le membre est encore présent au prochain parcours (à signaler à celui qui demande).

### Laissé au builder

Nom exact de la condition et des colonnes, forme de la trace « palier annoncé », fréquence du
parcours, endroit de l'affichage dans `/stats`, texte du message.

---

## Livraison 2 : anniversaires

### Décidé

- `/anniversaire definir` (jour et mois) et une page/section du site : **jour et mois
  seulement, jamais l'année**. La saisie vaut consentement. `/anniversaire retirer` efface tout.
- Le jour J à **09:00 Europe/Paris** : message dans un salon réglable, avec la mention du membre
  (seule mention), et rôle « 🎂 Anniversaire » pendant 24 h.
- **Cadeau : 100 WafiPiece**, hors plafonds (comme les quêtes), **une fois par année civile et
  par membre**, quelle que soit la date saisie : une ligne par (membre, année), contrainte
  d'unicité, pièces versées dans la même transaction par une fonction SQL dédiée (seules les
  fonctions SQL modifient un solde ; seul le bot l'appelle).
- La date ne se modifie qu'**une fois tous les 30 jours** (contre les changements à répétition).
- Une date saisie le jour même de l'anniversaire n'est pas fêtée cette année-là (choix de
  Claude ; avec la règle « une fois par année civile », impossible de forcer un cadeau).
- 29 février : fêté le 28 février les années non bissextiles (choix de Claude).

### Comportement

- Table proposée `birthdays (user_id PK, day, month, set_at, updated_at)` et
  `birthday_payouts (user_id, year, PK(user_id, year), paid_at)`.
- Annonce rattrapée si le bot était arrêté à 09:00 (même jour seulement) ; un membre absent du
  serveur le jour J n'est ni annoncé ni payé.
- Portefeuille infini (GroFlex) : pas de pièces créées pour lui (règle existante : l'infini ne
  crée jamais de pièces) ; l'annonce et le rôle restent.
- Le rôle est retiré au bout de 24 h, y compris après un redémarrage (échéance en base).
- Sans salon réglé, pas d'annonce ; le rôle et les pièces restent attribués (choix de Claude).
- Le membre reçoit aussi une notification `user_notifications` (type `birthday`).
- Effacement RGPD : `/anniversaire retirer` supprime la date ; l'historique des versements
  (`birthday_payouts`, `wafi_ledger`) reste, comme toute écriture comptable.

### Laissé au builder

Texte de l'annonce, création ou choix du rôle (réglage avec repli : créé s'il manque), endroit
du réglage du salon sur le site (`/admin/…`, droit `settings.manage`).

---

## Livraison 3 : événements

### Décidé

**Création**
- Réservée au staff : nouveau droit de site `events.manage` (donnable aux animateurs), et le
  même contrôle pour `/evenement creer` sur Discord.
- Création principalement sur le site (formulaire : titre, description, date de début, durée,
  jeu facultatif parmi `site_games`, places limitées ou non) ; `/evenement creer` sur Discord
  pour les cas simples. Modification et annulation par le staff (site et Discord).
- Durée : **4 h au plus** (plafond réglable sur le site) ; création au plus **30 jours** à
  l'avance.

**Annonce et inscriptions**
- Annonce dans un salon Discord réglable, boutons persistants **« Je viens » / « Peut-être » /
  « Je ne viens plus »**, et affichage sur le site avec les mêmes boutons (liste des événements
  à venir, page d'un événement).
- Places limitées : au-delà, « Je viens » est refusé (complet) ; « Peut-être » ne compte pas
  dans les places.
- Un membre muté peut voir l'annonce mais n'entrera pas dans le salon (voir droits).

**Rappels** (contre l'inattention)
- « Je viens » : MP **la veille**, MP **1 h avant** (annonce l'heure d'ouverture du salon),
  notification site + poussée navigateur **au début** avec le lien du vocal.
- « Peut-être » : seulement le rappel d'1 h avant.
- Chaque rappel n'est envoyé qu'une fois par inscrit (trace en base) ; un MP refusé n'est pas
  retenté. Inscription après l'heure d'un rappel : ce rappel n'est pas envoyé.
- Au début, le bot mentionne les inscrits « Je viens » dans le fil de l'annonce : **seule
  mention autorisée** (`allowed_mentions` limité à ces membres).

**Salon vocal temporaire**
- Créé **30 min avant** le début dans une catégorie « Événements » réglable ; sans catégorie,
  pas d'événement créable (comme les salons loués).
- Ouvert à tous les membres qui voient l'annonce, inscrits ou non.
- Droits : les membres ne reçoivent que `view_channel` et `connect` (règle du salon loué : une
  permission de membre passe outre le rôle `mute`, donc le rôle `mute` garde ses refus et aucun
  membre ne reçoit de permission individuelle). L'organisateur est du staff et a déjà ses droits.
- À la fin de la plage : avertissement dans le salon « Fermeture dans 10 min », puis
  suppression. L'organisateur peut **prolonger de 30 min** (bouton), sans dépasser le plafond.
- Le salon est supprimé même après un redémarrage (échéance en base, rattrapée au démarrage).

**Compte rendu**
- Le bot note entrées et sorties du vocal pendant l'événement (table de présences).
- Est **venu** quiconque a cumulé **au moins 10 min** dans le salon.
- À la fermeture : l'annonce est modifiée et un compte rendu publié — nombre de venus et liste,
  nombre d'inscrits « Je viens » et combien d'entre eux sont venus, pic de présence simultanée,
  durée réelle.
- Le compte rendu reste consultable sur le site (page de l'événement et admin).
- Aucun message écrit du salon n'est conservé : seule la présence.

### Comportement attendu dans les cas limites

- Annulation : MP aux inscrits, annonce modifiée « Annulé », salon supprimé s'il existe.
- Modification de l'horaire : rappels déjà envoyés non rejoués, rappels restants recalculés ;
  MP « horaire modifié » aux inscrits.
- Salon supprimé à la main sur Discord avant la fin : l'événement est clos avec le compte rendu
  des présences notées jusque-là.
- Présences ouvertes au moment d'un redémarrage : refermées à l'heure du redémarrage ou de la
  fermeture, au plus tard la fin de plage.

### Laissé au builder

Schéma exact (événements, inscriptions, rappels envoyés, présences), noms des routes web-api et
bot, présentation des pages du site (à vérifier en grand écran et à 320 px, comme chaque
livraison), texte des MP et du compte rendu, réutilisation éventuelle du code des salons loués
(`utils/voice_rooms.py`) et des vues persistantes de la tombola.

---

## Précisions après relecture (choix de Claude, à valider avec le document)

- **Rôles d'ancienneté** : un rôle par palier (4 règles `role_rules`), même `exclusive_group`
  (`anciennete`) pour ne garder que le palier le plus haut. Les 4 rôles sont créés par Claude au
  déploiement avec l'accord du propriétaire (noms proposés : « 🥉 1 an », « 🥈 2 ans »,
  « 🥇 3 ans », « 💎 5 ans »), puis réglés sur le site comme les autres règles.
- **Déploiement de l'ancienneté** : les paliers déjà franchis avant le déploiement sont
  attribués **sans annonce** (marqués « annoncés » dès le premier passage) ; seuls les paliers
  franchis ensuite sont félicités.
- **Droits du salon d'événement** : mêmes recouvrements que les salons loués
  (`perms.base_overwrites(guild, category, mute_role)` dans `utils/voice_rooms.py`) ; aucune
  permission individuelle de membre. Le salon n'existe pas avant l'ouverture (30 min avant).
- **Places limitées** : contrôle sous verrou de ligne (`SELECT … FOR UPDATE` sur l'événement)
  pour que site et Discord ne dépassent jamais la capacité. **Pas de liste d'attente** : une
  place libérée est au premier qui clique.
- **Identité sur le site** : session BetterAuth existante (compte Discord) ; poussées
  navigateur via l'existant (`push_subscriptions`, `push_preferences`).
- **Heures** : saisie et affichage en heure de Paris, stockage en `TIMESTAMPTZ`. « La veille »
  = **24 h avant** le début ; « 1 h avant » = 60 min avant.
- **Cadeau d'anniversaire** : nouvelle fonction SQL dédiée (ex. `birthday_gift(user, year)`),
  écriture `wafi_ledger` de type `birthday`, hors plafonds journalier et hebdomadaire de
  `wafi_move`.
- **Présence** : sourdine et micro coupé comptent comme présents. Plusieurs événements peuvent
  se chevaucher, chacun avec son salon ; les présences sont rattachées au salon de l'événement.

## Contraintes communes

- Async partout ; l'API interne du bot partage sa boucle d'événements.
- web-api lit la base et relaie les actions Discord au bot (`http://bot:8001`) ; jamais exposé.
- Migrations idempotentes, appliquées par `db/migrate.sh` ; reflétées dans `db/init.sql`.
- Messages et pages en français ; formes harmonisées (dates, durées « 3 h 05 »).
- Tests : `bot` pytest, `web-api` pytest, `web` vitest + ESLint ; essais réels sur Discord après
  chaque déploiement.
