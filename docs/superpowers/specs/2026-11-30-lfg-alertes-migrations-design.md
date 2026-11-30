# Qui joue ce soir, alertes de santé, migrations, notifications push

Date : 2026-11-30. Quatre chantiers, livrés dans cet ordre : 8, 5, 1, puis 6 (le 8 sert à appliquer
les migrations des autres sans geste manuel ; le 6 s'appuie sur les annonces du 1 et sur les alertes
du 5).

## Intention

- **Qui joue ce soir (1)** : aider les membres à se retrouver pour jouer, depuis le site, sans bruit
  sur Discord. Aujourd'hui un membre doit aller dans le fil « recherche joueurs » du forum du jeu et
  taper `/<jeu>`, qui ping tout le rôle du jeu. Le propriétaire veut au maximum limiter les pings :
  ce serait trop bruyant.
- **Alertes de santé (5)** : être prévenu quand le bot ou `web-api` tombe ou produit des erreurs, au
  lieu de le découvrir par hasard. Le bot publie déjà un pouls chaque minute (`bot_heartbeats`) et des
  métriques Prometheus (port 9101), mais aucune règle d'alerte n'existe.
- **Migrations (8)** : les fichiers de `db/migrations/` sont appliqués à la main, un par un, sur le
  serveur. Une migration oubliée ou rejouée par erreur n'est visible nulle part.

- **Notifications push (6)** : prévenir un membre sans passer par un ping Discord. Chaque membre
  choisit ce qu'il reçoit ; par défaut, seulement les nouvelles annonces de ses jeux.

## Objectifs, non-objectifs, anti-objectifs

Objectifs : tout est lisible sur le site (1) ; une alerte arrive dans Discord en moins de 4 minutes
après une panne (5) ; une commande unique applique les migrations en attente et dit lesquelles (8).

Non-objectifs : aucun ping ni message Discord pour une annonce (pas même un écho silencieux) ;
aucune liste nominative des membres en ligne ; pas de calendrier ni de rappel ; pas de push vers
un membre qui ne l'a pas activé ; pas de retour en
arrière des migrations ; pas de supervision externe quand le serveur entier est éteint.

Anti-objectifs : une annonce qui notifie quelqu'un sur Discord ; une alerte répétée en boucle ; une
migration rejouée sur la base de production sans que personne le sache.

## Approches considérées pour le 1

- **A. Tableau d'annonces seul** : simple, mais ne montre pas qui est disponible.
- **B. Liste automatique des membres disponibles** (rôle du jeu et en ligne) : pratique, mais expose
  la présence de chacun sans son accord.
- **C. A et un compteur par jeu** (choisie par le propriétaire) : annonces plus un bandeau « 12
  joueurs de Dead by Daylight en ligne », sans noms. On profite de la présence sans exposer personne.

Pour le 5, un guetteur dans le bot et un dans `web-api` se surveillent l'un l'autre ; un seul guetteur
ne verrait pas sa propre panne. Pour le 8, un script shell sur le serveur plutôt qu'un outil externe
(Flyway, Alembic) : les migrations sont déjà des fichiers SQL idempotents et la CI les rejoue.

## Chantier 8 : exécuteur de migrations

- Script POSIX `db/migrate.sh`, lançable depuis le dépôt sur le serveur (via `docker compose exec -T
  db psql`) ou avec une connexion directe (CI). Options : sans argument (applique), `--status`,
  `--dry-run`.
- Table `schema_migrations(version TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ
  DEFAULT now())`, créée par le script lui-même.
- Parcourt `db/migrations/*.sql` par ordre de nom ; chaque migration non enregistrée est jouée dans
  une transaction (`psql -v ON_ERROR_STOP=1 -1`), puis enregistrée avec la somme SHA-256 du fichier.
  Une erreur arrête tout et laisse la base comme avant cette migration.
- Première exécution sur une base existante : rejoue tout. C'est sans danger : `ci/db-schema.sh`
  garantit déjà que chaque migration se rejoue sans erreur sur un schéma complet.
- Un fichier déjà enregistré dont la somme a changé : avertissement, pas de rejeu, sortie 0.
- La CI (`ci/db-schema.sh`) lance le script deux fois sur la base jetable : la seconde ne doit rien
  appliquer. `CLAUDE.md` (section migrations) et la note de déploiement sont mises à jour.

## Chantier 5 : alertes de santé

- Réglage `alert_channel` (salon ; vide : repli sur `admin_log_channel`). Variable d'environnement
  facultative `ALERT_WEBHOOK_URL` pour `web-api` (secret).
- **Guetteur du bot** (toutes les 60 s) : appelle `GET http://web-api:8000/health`. Trois échecs
  de suite : message « web-api ne répond plus » dans le salon d'alerte ; au premier succès suivant,
  message « rétabli ».
- **Guetteur de `web-api`** (toutes les 60 s) : dernière minute de `bot_heartbeats` plus vieille que
  3 minutes, ou API interne du bot injoignable trois fois de suite : webhook « le bot ne répond plus » ;
  message « rétabli » au retour. Sans `ALERT_WEBHOOK_URL`, il n'écrit que dans les logs.
- **Erreurs qui montent** : `web-api` compte les réponses 5xx (fenêtre glissante de 5 minutes, seuil
  10) ; le bot compte les enregistrements de log de niveau ERROR (même fenêtre, seuil 20). Au
  dépassement : une alerte, puis au plus une nouvelle toutes les 30 minutes tant que ça dure.
- Messages en français, sans mention (`allowed_mentions` vide), avec l'heure de Paris. Un message
  par changement d'état, jamais par vérification.
- Limite connue : si les deux services tombent ensemble, personne n'alerte. Une vérification externe
  est à prévoir plus tard, avec le domaine public.

## Chantier 1 : « Qui joue ce soir ? » (`/jouer`)

**Données** (migration 026, aussi dans `db/init.sql`) :
- `lfg_posts(id BIGSERIAL PK, game_key TEXT REFERENCES site_games(key) ON DELETE CASCADE, user_id
  BIGINT NOT NULL, starts_at TIMESTAMPTZ NOT NULL, slots SMALLINT NOT NULL CHECK (slots BETWEEN 1
  AND 9), note TEXT CHECK (char_length(note) <= 140), created_at TIMESTAMPTZ DEFAULT now(),
  cancelled_at TIMESTAMPTZ)`.
- `lfg_joins(post_id BIGINT REFERENCES lfg_posts(id) ON DELETE CASCADE, user_id BIGINT, joined_at
  TIMESTAMPTZ DEFAULT now(), PRIMARY KEY (post_id, user_id))`.
- Annonce active : `cancelled_at IS NULL` et `starts_at + 2 h > now()`.

**Règles** : connexion Discord obligatoire ; il faut détenir le rôle du jeu ; départ entre 15 minutes
dans le passé et 24 heures dans le futur ; une seule annonce active par membre et par jeu ; note de
140 caractères au plus ; l'auteur ou un administrateur (`games.manage`) peut annuler ; « Je viens »
est refusé sur sa propre annonce ou si les places sont prises, et se retire. Limite `slowapi` de
10 écritures par minute et par IP. Aucun message vers Discord.

**API `web-api`** (`routes/lfg.py`) : `GET /lfg` (public : annonces actives, nombre de joueurs en
ligne par jeu), `POST /lfg`, `DELETE /lfg/{id}`, `POST` et `DELETE /lfg/{id}/join`. Le rôle du
membre et les compteurs viennent de deux nouvelles routes internes du bot :
`GET /discord/members/{user_id}/games` (clés des jeux dont il a le rôle) et
`GET /discord/games/presence` (par jeu : membres ayant le rôle, dont en ligne). `web-api` met le
compteur en cache 60 secondes ; bot injoignable : le bandeau est masqué, les annonces restent.

**Site** : page publique `/jouer`, avec filtre par jeu, bandeau de présence, cartes d'annonces
(auteur, heure, places restantes, note, noms de ceux qui viennent) et formulaire « Lancer une
partie » ; lien depuis la section des jeux de l'accueil. Un visiteur non connecté voit tout et est
invité à se connecter pour agir. Pas de changement de la navigation.

## Chantier 6 : notifications push

**Contrainte** : les navigateurs n'enregistrent un service worker que sur une page sécurisée (HTTPS ou
`localhost`). Le site est aujourd'hui en HTTP sur une adresse locale : tout est construit et testé
ici, mais les membres ne pourront s'abonner qu'une fois le site derrière un domaine en HTTPS. Sur
iPhone, le site doit en plus être ajouté à l'écran d'accueil. Sans HTTPS ni clés, la page de réglages
l'explique et ne propose rien d'inutile.

**Choix du membre** (page « Notifications » du profil), tout en acceptation volontaire :
- activer ou couper le push sur cet appareil (une ligne d'abonnement par navigateur) ;
- **Nouvelles annonces** : activé par défaut à l'activation, pour la liste des jeux cochés (préremplie
  avec les jeux dont il détient le rôle) ;
- **Notifications de la cloche** (succès, niveau, quête, remerciement, commentaire) : désactivé par
  défaut, à ajouter si le membre le veut ;
- **Alertes d'administration** : visible et désactivé par défaut, réservé aux administrateurs.

**Données** (dans la migration 027, aussi dans `db/init.sql`) :
- `push_subscriptions(id BIGSERIAL PK, user_id BIGINT NOT NULL, endpoint TEXT UNIQUE NOT NULL, p256dh
  TEXT NOT NULL, auth TEXT NOT NULL, user_agent TEXT, created_at TIMESTAMPTZ DEFAULT now())`.
- `push_preferences(user_id BIGINT PRIMARY KEY, lfg BOOLEAN NOT NULL DEFAULT TRUE, lfg_games TEXT[]
  NOT NULL DEFAULT '{}', bell BOOLEAN NOT NULL DEFAULT FALSE, alerts BOOLEAN NOT NULL DEFAULT FALSE)`.
- `push_state(key TEXT PRIMARY KEY, value BIGINT)` : curseur de la dernière notification de cloche
  envoyée.

**Envoi** (`web-api`, bibliothèque `pywebpush`, clés VAPID dans l'environnement) :
- nouvelle annonce : à la création, tâche de fond vers les abonnés dont `lfg` est vrai et dont
  `lfg_games` contient le jeu, auteur exclu ;
- cloche : une tâche de `web-api` lit toutes les 15 secondes les lignes de `user_notifications` plus
  récentes que le curseur et les pousse aux membres dont `bell` est vrai (au premier lancement, le
  curseur démarre à la dernière ligne existante : aucune rafale) ; le bot n'est pas modifié ;
- alertes d'administration : seules celles que `web-api` détecte lui-même (bot muet, erreurs 5xx)
  partent en push ; une panne de `web-api` ne peut pas se pousser elle-même.
- abonnement refusé par le service de push (404 ou 410) : la ligne est supprimée.

**Sécurité** : `web-api` contacte l'URL d'abonnement fournie par le navigateur, donc elle est restreinte
à HTTPS et à des services de push connus (Google FCM, Mozilla, Apple, Microsoft) pour éviter qu'un
membre fasse appeler une adresse interne. Contenu des notifications limité à un titre, une ligne et un
lien du site. Écritures limitées par `slowapi`, accès réservé au membre connecté pour ses seuls
abonnements.

**Site** : `web/public/sw.js` (réception et clic qui ouvre `/jouer` ou la page concernée), manifeste
d'application, page `/profil/notifications`, clé publique lue à l'exécution sur `GET /push/config`
(pas de reconstruction du site pour la changer).

**À toi** : rien de plus que le HTTPS. Les clés VAPID sont générées sur le serveur et écrites dans le
`.env` sans jamais être affichées.

## Ce que j'ai décidé (à vérifier)

`/jouer` en page séparée ; 2 h de grâce après l'heure de départ ; 24 h d'avance maximum ; 140
caractères ; 1 à 9 places ; une annonce active par membre et par jeu ; seuil de panne de 3 minutes ;
seuils d'erreurs 10 (5xx) et 20 (ERROR) sur 5 minutes ; changement de somme d'une migration :
avertissement seulement ; push de la cloche par interrogation toutes les 15 s plutôt que par
modification du bot ; liste des services de push autorisés ; alertes d'administration en option
réservée aux administrateurs.

## À toi

Créer un webhook dans le salon d'alerte et placer son URL dans le `.env` du serveur sous
`ALERT_WEBHOOK_URL` : seul `web-api` en a besoin, et c'est le seul moyen pour lui d'écrire dans
Discord sans le jeton du bot. Sans lui, l'alerte « le bot ne répond plus » n'existe que dans les logs.

## Laissé au constructeur

Noms des tables de test, mise en page exacte des cartes, textes des messages d'alerte, structure
interne des guetteurs (tâches `asyncio` au démarrage de chaque service).
