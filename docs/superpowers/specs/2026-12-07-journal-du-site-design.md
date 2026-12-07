# Journal du site : requêtes et actions de gestion

Date : 2026-12-07. Demandé par le propriétaire avant tout autre chantier.

## Pourquoi

Tout ce que le staff fait sur Discord **au travers du site** doit laisser une trace : création, modification,
suppression. Aujourd'hui, 40 actions de gestion écrivent dans le journal (`audit_events`, source `site`) et 37 n'y
laissent rien (automod, contestations, vérification des nouveaux, réglages, boutique et pièces, salons vocaux,
tickets, pages, grades, staff, articles, tags, médias, galerie, clés Twitch et YouTube). Un échec d'écriture du
journal passe en silence (`admin._log` avale l'erreur).

## Ce qu'on veut

Deux couches, consultables sur une page dédiée du site avec recherche :

1. **Journal des requêtes** : les « logs classiques d'un site ». Chaque requête reçue par web-api est enregistrée,
   automatiquement, y compris pour toute route ajoutée plus tard.
2. **Journal des actions** : chaque action de gestion, en phrase lisible, avec l'avant/après d'une modification.

## Hors chantier

- Les commandes Discord du bot (`/pieces`, `/tombola`, `/suggestion statut`…) : chantier suivant si demandé.
- Les pages rendues par Next (affichages de pages) : seules les requêtes qui passent par web-api (`/api/proxy/…`)
  sont journalisées ; c'est par là que passe toute action.
- Le journal de modération existant (`/admin/moderation`) ne change pas ; il continue d'afficher aussi les lignes
  `site`.

## Approches envisagées

- **A. Appels `_log` route par route seulement** : lisible, mais une route oubliée ne laisse rien.
- **B. Enregistrement automatique des requêtes seulement** : rien n'échappe, mais « PUT /shop/admin/items/12 » ne dit
  ni le nom de l'article ni ce qui a changé.
- **C. Les deux (retenue par le propriétaire)** : B comme filet et journal brut, A pour la lecture, un test qui
  interdit qu'une route de gestion échappe à A. Une action renvoie à la requête qui l'a produite.

## Décisions

### 1. Journal des requêtes (nouvelle table `site_requests`, migration `060_site_journal.sql`)

- Middleware ASGI pur dans web-api (pas `BaseHTTPMiddleware`, pour ne pas casser le flux des réponses en streaming
  ni le corps des envois de fichiers). Tout sauf `/health`.
- Colonnes : `id` (UUID, aussi exposé à la route dans `request.state.request_id`), `occurred_at`, `method`, `path`,
  `query` (paramètres sensibles masqués), `status`, `duration_ms`, `user_id` (NULL si anonyme), `ip` (en-tête
  `x-client-ip` posé par le proxy Next), `user_agent` (tronqué à 255), `body` (JSONB, voir plus bas), `route`
  (gabarit de la route FastAPI, par ex. `/admin/items/{item_id}`, pour filtrer).
- Identité : `get_current_user`/`get_optional_user` posent l'utilisateur dans `request.state` ; le middleware le lit
  après la réponse. Pas de seconde lecture de session.
- Toutes les requêtes reçues par web-api, quelle que soit leur origine (navigateur via le proxy, rendu serveur de
  Next) ; une requête sans session a `user_id` NULL. Le bot n'appelle pas web-api (c'est l'inverse).
- **Corps enregistré** seulement si la route est classée `gestion` dans le registre (voir 3), donc jamais pour un
  GET ni pour une route de membre. Les routes de membre ordinaire (anniversaire, messages de ticket, achats…) gardent méthode,
  adresse et statut, jamais le contenu : ce sont des données personnelles que le journal n'a pas à copier.
- Masquage : toute clé dont le nom contient `secret`, `password`, `token`, `key`, `client_secret`, `api_key`
  (insensible à la casse, à toute profondeur) vaut `"***"`. JSON tronqué à 4 Ko (marqueur `"_tronque": true`).
  Fichier (multipart) : seulement nom, type et taille, jamais les octets.
- Écriture **hors du chemin de la requête** : file en mémoire vidée par lots (toutes les 2 s ou 200 lignes) par une
  tâche de fond de web-api. La requête n'attend jamais le journal. File bornée (10 000) : au-delà, lignes perdues et
  comptées.
- Conservation : **90 jours** (IP = donnée personnelle, volume des GET). Purge quotidienne par la même tâche.
  Voir 5 (RGPD).

### 2. Journal des actions (`audit_events`, existant)

- Les 37 routes de gestion non journalisées appellent `_log` (liste : rapport d'inventaire ci-dessous).
- S'y ajoutent les cas où le staff agit sur ce qui appartient à un membre : `PATCH /community-events/{id}` et
  `POST /community-events/{id}/cancel` quand l'auteur n'est pas l'organisateur ; message de ticket (texte ou image)
  posté par le staff dans le ticket d'un autre (journalisé **sans le texte** : ticket, auteur, longueur).
- Chaque action a un nom (`shop_item_update`, `automod_case_lift`…), un `kind` dans `KIND_OF_ACTION`, une cible
  lisible (`target_name` : nom de l'article, du type de ticket, du salon…) et, pour une modification, les seuls
  champs changés : `details = {"avant": {...}, "après": {...}}`. Une échec côté bot écrit `success=false` avec
  l'erreur, comme `_sanction`.
- Secrets jamais écrits : les clés Twitch/YouTube donnent « clés enregistrées » / « effacées », rien d'autre.
- Nouvelle colonne `audit_events.request_id UUID` (même migration, NULL pour les lignes anciennes et celles du
  bot) : lien vers la requête. Une requête peut produire plusieurs actions (ex. `/automod/audit/fix`) :
  `request_id` n'est pas unique, la page montre toutes les actions d'une requête.
- Les lectures de données de membres par le staff (GET) ne deviennent pas des actions : le journal des requêtes
  les garde déjà (choix de Claude).
- Échec d'écriture : `_log` ne bloque toujours pas l'action, mais compte l'échec ; alerte dans le salon d'alertes
  (même mécanisme que `health_watch._emit`), au plus une par 15 min, avec le nombre d'échecs depuis la dernière. Même alerte
  si la file des requêtes déborde ou si un lot ne s'écrit pas.

### 3. Garde-fou

Un registre unique dans web-api (`journal_registry.py`) classe **chaque** route qui modifie en `gestion` ou
`membre` (et quelques `apercu` qui ne modifient rien, ex. `…/preview`). Tests :
- toute route POST/PUT/PATCH/DELETE de l'application est classée, sinon échec (une route nouvelle doit être rangée) ;
- chaque route `gestion` a un test qui l'appelle et vérifie la ligne `audit_events` produite (action, acteur,
  cible, `request_id`) ;
- le middleware se sert du même registre pour décider d'enregistrer le corps.

### 4. Page « Journal du site » (`/admin/journal`)

- Nouveau droit `journal.view` « Voir le journal du site » (catalogue `permissions.py` ↔ `permissions.ts`, groupe
  Administration) ; propriétaire et administrateurs l'ont toujours. Section admin dédiée.
- Deux onglets :
  - **Actions** : lignes `audit_events` de source `site`. Phrase lisible (`audit.ts`), section (Boutique, Automod,
    Réglages…, déduite de l'action), auteur, cible, date (heure de Paris), avant/après dépliable, lien « requête ».
  - **Requêtes** : `site_requests`. Méthode, adresse (gabarit), statut coloré (2xx/4xx/5xx), durée, auteur, IP,
    corps masqué dépliable.
- Filtres des deux onglets : recherche libre, auteur (nom ou ID), section ou route, action ou méthode, statut ou
  échecs seulement, dates du/au. Pagination 50, export CSV (même protection contre les formules que `audit.py`).
- web-api : `GET /admin/journal/actions` (+ `…/facets`, `….csv`) pour `journal.view` ;
  `GET /admin/journal/requests` (+ `.csv`) pour les administrateurs seulement (voir 5).
  Valeurs utilisateur toujours en paramètres SQL, listes fermées validées (comme `build_audit_filters`).
- Index : `site_requests(occurred_at DESC)`, `(user_id)`, `(route)`, `(status)`.

### 5. RGPD (exigence du propriétaire : décision prise « RGPD compliant »)

- **Finalité** : sécurité du site et contrôle des actions du staff. Base légale : intérêt légitime. Rien d'autre
  (pas de statistiques de visite, pas de profilage).
- **Accès en deux niveaux** : `journal.view` donne l'onglet **Actions** seulement (auteurs = staff, cibles =
  membres). L'onglet **Requêtes** (IP, navigateur, corps) est réservé aux **administrateurs** (`is_admin`) ;
  web-api le refuse aux autres, même avec `journal.view`. Pour un non-administrateur, le lien « requête » d'une
  action n'apparaît pas.
- **Minimisation** : corps seulement pour les routes `gestion` ; secrets masqués ; textes des tickets jamais
  copiés ; fichiers réduits à nom, type, taille ; user-agent tronqué ; paramètres d'adresse sensibles masqués.
- **Conservation** : requêtes (IP comprise) 90 jours ; actions 365 jours (déjà la règle de `audit_events`).
  Purge automatique quotidienne ; l'export CSV hérite des mêmes accès.
- **Traçabilité des consultations** : toute lecture du journal (`GET /admin/journal/...`, export compris) est
  elle-même enregistrée dans `site_requests`, donc visible des administrateurs.
- **Information des membres** : paragraphe à ajouter à la page des mentions légales (contenu éditable sur le
  site, `content.edit`) : quelles données (IP, navigateur, actions), pourquoi, combien de temps, qui y accède,
  comment exercer ses droits. Texte fourni par le constructeur ; publication par le propriétaire.
- **Droits des personnes** : accès sur demande (export filtré sur le `user_id`) ; effacement : refusable tant que
  la conservation de sécurité court (90 / 365 jours), à indiquer au demandeur ; documenté dans `CLAUDE.md`
  comme les autres effacements RGPD.

## Laissé au constructeur

Noms exacts des actions et libellés, découpage des sections, forme des composants (réutiliser `audit-journal.tsx`
là où c'est possible), réglage des lots de la file, structure des tests.

## Inventaire des 37 routes à journaliser

Relevé du 2026-12-07 ; le constructeur le revérifie dans le code (le test du registre fait foi).

admin.py : PATCH/DELETE `/gallery/{id}`. automod.py : PUT `/config`, POST `/cases/{id}/lift`, `/cases/{id}/kick`,
`/audit/fix`. articles.py : POST, PUT, DELETE. tags.py : POST, PUT, DELETE. media.py : POST `/upload`.
community_events.py : PUT `/admin/config`, POST `/admin/announce-channel`. content.py : PUT `/admin/pages/{slug}`.
grades.py : PUT `/admin/grades/{slug}`. modsuite.py : POST `/appeals/{id}/{accept|reject}`,
`/checks/{id}/{approve|kick}`. settings.py : PUT `/admin/settings/{key}`, POST `…/create-channel`.
shop.py : POST/PUT/DELETE `/admin/items`, POST `/admin/pieces`, PUT `/admin/ads`. staff.py : PUT
`/admin/staff/{user_id}`. stream_alerts.py : PUT/DELETE `/admin/integrations/twitch` et `/youtube`. tickets.py :
POST/PUT/DELETE `/admin/types`, POST `/admin/panel/refresh`. voice_rooms.py : PUT `/admin/config`, POST
`/admin/{rental_id}/end`, PUT/DELETE `/admin/bans/{user_id}`.
