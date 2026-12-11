# Streamers : annonces dédiées réglées sur le site — design

Date : 2026-12-07. Suite du chantier 7 (alertes live, migration 058, `bot/utils/live_alerts.py`).

## Intention

Le staff veut gérer les streamers de la communauté (Twitch et YouTube) depuis le site : une fiche par streamer,
avec **son propre message d'annonce**, le **rôle à mentionner** et l'**aperçu classique** du live (ou la miniature
YouTube). On voit la liste des streamers configurés et on modifie une fiche sans la supprimer puis la recréer.
Demande du propriétaire : « seules les personnes ayant les droits sur le site pourront éditer la partie streamers ».

## Existant (ne change pas)

- `live_sources` : une ligne par (plateforme, chaîne, salon) ; `live_announced` : une annonce par diffusion/vidéo
  (réservée avant l'envoi, rendue si Discord refuse). Passages : Twitch 2 min, YouTube 10 min (premier passage muet).
- Seul le rôle choisi peut être mentionné (`allowed_mentions`), jamais @everyone ni un rôle administrateur.
- Clés Twitch/YouTube : saisies sur `/admin/reglages`, administrateurs seulement, chiffrées en base. **Elles restent
  là et restent réservées aux administrateurs** (secrets).

## Ce qui change

1. **Droit de site `streamers.manage`** (« Gérer les streamers »), attribuable sur `/admin/acces` ; propriétaire et
   `admin_role` l'ont toujours. Remplace le contrôle « administrateurs seulement » pour les alertes (pas pour les clés).
   Ajouté partout où vit le catalogue des droits (`web-api/permissions.py`, `web/src/lib/permissions.ts`,
   `bot/utils/permission_catalog.py`, `discord_permissions` si concerné) et à `DISCORD_LIST_RIGHTS` (listes de
   salons et de rôles pour les menus).
2. **Page `/admin/streamers`** (section d'administration « Streamers », droit `streamers.manage`) :
   - liste des fiches : plateforme, nom, salon, rôle, message (début), état actif / en pause ;
   - ajout (plateforme, chaîne, salon, rôle, message) ;
   - modification d'une fiche : salon, rôle, message, actif / en pause (la chaîne ne se modifie pas : on retire et
     on ajoute) ;
   - suppression (confirmation) ;
   - **aperçu** de l'annonce sur la page (rendu local, valeurs d'exemple pour titre et jeu) : rien n'est envoyé
     sur Discord pour un aperçu ;
   - si les clés Twitch manquent : note « clés à saisir par un administrateur dans Réglages ».
   Le bloc de `/admin/reglages` ne garde que les clés (administrateurs) et un lien vers `/admin/streamers`.
3. **Message dédié** : texte libre, 0 à 1000 caractères, variables `{streamer}`, `{titre}`, `{jeu}`, `{lien}`
   (remplacement littéral, jamais `str.format` ; une accolade inconnue reste telle quelle). `{streamer}`, `{titre}`
   et `{jeu}` sont échappés (`discord.utils.escape_markdown`) ; `{lien}` est rendu `<url>` (Discord ne déplie pas
   un second aperçu). Vide = message par défaut, sans lien (le titre de l'embed en est un) : Twitch
   « 🔴 **{streamer}** est en live sur Twitch ! » ; YouTube « 📺 **{streamer}** a publié une vidéo ou un live sur
   YouTube. ». Pour YouTube, `{jeu}` vaut vide.
   **Rôle mentionnable** (choix de Claude, à confirmer) : un administrateur choisit tout rôle non administrateur
   (comme aujourd'hui) ; un détenteur du seul droit `streamers.manage` ne choisit qu'un rôle strictement sous son
   rôle le plus haut (`actor_rank` / `outranks`, contrôle dans web-api), pour qu'il ne puisse pas faire pinguer
   un rôle large au-dessus de lui.
4. **Forme de l'annonce** : contenu = mention du rôle (si réglé) + message rendu ; embed inchangé (titre lié,
   jeu, spectateurs, aperçu / miniature) mais **sans la phrase fixe** dans la description (elle passe dans le
   message). Contenu tronqué à 2000 caractères. Mentions : seul le rôle réglé, comme aujourd'hui ; une mention
   tapée dans le message (@everyone, <@…>, <@&…>) ne notifie personne.
5. **Pause** : une fiche en pause n'est pas annoncée ; à la reprise, un live en cours est annoncé (Twitch), une
   vidéo de moins de 24 h aussi (YouTube), sans doublon grâce à `live_announced`.

## Données

Migration `059_streamers.sql` (et `db/init.sql`) : `live_sources` + `message TEXT` (NULL = défaut),
`enabled BOOLEAN NOT NULL DEFAULT TRUE`, `updated_by BIGINT`, `updated_at TIMESTAMPTZ`. Idempotente.

## Contrat d'API

Bot (interne, jeton) :
- `GET /live-alerts` : `alerts[]` = `{id, platform, name, channel_id, role_id, message, enabled}` (ids Discord en
  texte) + statut des clés (inchangé).
- `POST /live-alerts` : + `message: str | null` (≤ 1000).
- `POST /live-alerts/{id}/update` (nouveau, même style que `/remove`) : corps **complet** à chaque fois `{discord_channel_id, role_id (null =
  aucun), message (null ou "" = défaut), enabled, actor_id}` (pas de champ partiel) ; mêmes contrôles de salon et
  de rôle qu'à l'ajout ; renvoie `{"status": "ok"}`, `not_found`, `bad_channel`, `bad_role`, `bad_message`,
  `duplicate` (le nouveau salon suit déjà cette chaîne : contrainte d'unicité).
- Ajout : un échec réseau de la plateforme renvoie `unreachable` (et non `not_found`) : corrige le défaut connu
  « plateforme en panne → Chaîne introuvable ».

web-api (relais, droit `streamers.manage`, clés toujours `is_admin`) :
- `GET /admin/stream-alerts` : alertes + `twitch.configured`, `youtube.configured` ; `client_id` seulement pour un
  administrateur.
- `POST /admin/stream-alerts` (+ `message`), `PATCH /admin/stream-alerts/{id}`, `DELETE /admin/stream-alerts/{id}`.
- Chaque écriture est notée au journal d'administration comme les autres actions du site.
- Refus : `bad_message` → 422 « Message trop long (1000 caractères au plus) ».

## Non-buts

- ~~Pas d'envoi d'essai sur Discord (il pinguerait le rôle) ; l'aperçu est local.~~ Remplacé par
  `2026-12-10-admin-tests-design.md` : essai possible dans un salon réservé au staff, sans aucune mention.
- Pas de rôle « En live » automatique, pas de modification de l'annonce à la fin du live (idées pour plus tard).
- Pas de lien entre un streamer et un compte Discord de membre.
- Pas de multi-serveur.

## Approches envisagées

- **Étendre `live_sources` (retenue)** : une colonne de message et une de pause ; le moteur d'annonce et ses
  garanties ne bougent pas.
- Table `streamers` séparée (une fiche par personne, plusieurs alertes) : plus lourd, sans besoin exprimé.
- Modèles d'annonce partagés entre streamers : non demandé (« message dédié »).

## Laissé au constructeur

Mise en page de la page, texte d'aide des variables, ordre de la liste (plateforme puis nom).
