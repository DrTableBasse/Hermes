# Panneau de tickets (types, formulaires, site) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, in a worktree). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un panneau Discord (liste déroulante + formulaire par type) et les mêmes types sur le site, avec édition des types depuis `/admin/tickets`.

**Architecture:** Types et champs en base (`ticket_types`, étendue par la migration 033). Une seule fonction de création (`utils/ticket_types.create_ticket_from_type`) appelée par le formulaire Discord et par l'API interne du bot ; `web-api` valide, limite, puis relaie au bot ; le site génère le formulaire depuis les champs.

**Tech Stack:** discord.py (vues persistantes, `Select`, `Modal` dynamique), asyncpg, FastAPI + slowapi, Next.js 16 (App Router, vitest).

**Spec:** `docs/superpowers/specs/2026-12-03-ticket-panel-design.md`

## Global Constraints

- Un seul serveur Discord ; id de serveur par `web-api/routes/automod._guild_id()` / `GUILD_ID` côté bot.
- Formulaire : 1 à 5 champs par type ; libellé de champ ≤ 45 caractères ; titre du formulaire = libellé du type ≤ 45 ; réponse courte ≤ 100 caractères, longue ≤ 1000 (une valeur d'embed Discord tient dans 1024) ; liste déroulante ≤ 25 types.
- Forme d'un champ en base : `{"label": str, "required": bool, "long": bool, "placeholder": str | null}` dans `ticket_types.fields` (JSONB). Les colonnes `field1_*`…`field5_*` historiques ne sont plus lues.
- Préfixe de salon : `^[a-z0-9-]{1,20}$`. Slug de type : `^[a-z0-9-]{1,30}$`, unique.
- Un seul ticket **de panneau** ouvert par membre : on ne compte que les tickets avec `type_id IS NOT NULL` (les tickets d'automod et de contestation, sans type, ne bloquent pas ; `/newticket` ne change pas).
- Droits : `tickets.manage` pour toute écriture sur les types et le rafraîchissement ; lecture des types actifs et ouverture d'un ticket pour tout membre connecté ; l'identité du demandeur vient de la session (`user["sub"]`), jamais du corps de la requête.
- Tout texte en français avec accents ; migrations idempotentes, reflétées dans `db/init.sql`, appliquées par `db/migrate.sh`.
- Async uniquement ; aucune écriture bloquante dans les routes de l'API interne du bot.
- Tests : `cd bot && pytest`, `cd web-api && pytest`, `cd web && npm test && npm run lint`.

## Review Focus

- Un membre en cours de mute ou avec un ticket d'automod/contestation ouvert peut quand même ouvrir un ticket de panneau (et inversement) : seul `type_id IS NOT NULL` compte.
- Deux clics ou deux requêtes simultanées du même membre ne créent qu'un seul ticket de panneau.
- Un type désactivé ou supprimé entre l'affichage de la liste et l'envoi du formulaire : réponse claire, aucun salon créé.
- Un type modifié (champs changés) pendant qu'un formulaire est ouvert : les réponses sont validées contre la définition **actuelle**, pas celle affichée.
- Réponses hostiles : mentions `@everyone`, liens, caractères de contrôle, longueurs limites ; l'embed d'accueil n'ouvre aucune mention (`allowed_mentions` vide pour le contenu des réponses).

---

### Task 1: Migration 033 et schéma

**Files:**
- Create: `db/migrations/033_ticket_types.sql`
- Modify: `db/init.sql` (ajouter les tables de tickets absentes si besoin et les colonnes de 033)
- Test: `bot/tests/test_ticket_migration.py`

**Interfaces:**
- Produces: colonnes `ticket_types.slug TEXT UNIQUE NOT NULL`, `prefix TEXT NOT NULL DEFAULT 'ticket'`, `position INT NOT NULL DEFAULT 0`, `enabled BOOLEAN NOT NULL DEFAULT TRUE`, `fields JSONB NOT NULL DEFAULT '[]'`, `tickets.answers JSONB`; une ligne `ticket_panels` pour le serveur (`guild_id` = celui de `automod_config`, `category_id` = réglage `ticket_category` sinon 777139814599491584, titre « Support SaucisseLand ») ; les 5 types de la conception (Support, Partenariat, Signalement, Candidature staff, Autre) avec leurs champs et préfixes.

- [ ] **Step 1: Écrire le test** `test_ticket_migration.py` : lit `033_ticket_types.sql` et `init.sql` en texte et vérifie (a) les 5 slugs `support`, `partenariat`, `signalement`, `candidature`, `autre` y figurent avec leurs préfixes ; (b) chaque `fields` est un JSON valide de 1 à 5 champs respectant les contraintes (parse du JSON extrait des `INSERT`) ; (c) la migration utilise `IF NOT EXISTS` / `ON CONFLICT (slug) DO NOTHING` (idempotence) ; (d) `init.sql` contient les mêmes colonnes.
- [ ] **Step 2: Lancer** `cd bot && pytest tests/test_ticket_migration.py -v`. Expected: FAIL (fichier absent).
- [ ] **Step 3: Écrire la migration** (`ALTER TABLE … ADD COLUMN IF NOT EXISTS`, `slug` rempli pour les lignes existantes avant la contrainte `UNIQUE`, insertion de la ligne de panneau puis des 5 types avec `ON CONFLICT (slug) DO NOTHING`) et mettre `db/init.sql` d'équerre. Utiliser l'outil Write (pas de heredoc shell avec `$$`).
- [ ] **Step 4: Lancer** le test. Expected: PASS ; puis `sh db/migrate.sh --dry-run` en prod plus tard.
- [ ] **Step 5: Commit** `feat(tickets): migration 033, types de tickets en base`.

---

### Task 2: Types, validation et création unique (bot)

**Files:**
- Create: `bot/utils/ticket_types.py`
- Modify: `bot/cogs/system/ticket_manager.py` (`create_ticket_channel` : paramètres `type_id: int | None = None`, `answers: list[tuple[str, str]] | None = None`)
- Test: `bot/tests/test_ticket_types.py`

**Interfaces:**
- Produces:
  - `@dataclass TicketField(label: str, required: bool, long: bool, placeholder: str | None)`
  - `@dataclass TicketType(id: int, slug: str, label: str, emoji: str, description: str, prefix: str, position: int, enabled: bool, fields: list[TicketField])`
  - `async load_types(guild_id: int, *, only_enabled: bool = True) -> list[TicketType]` (ordre `position, id`)
  - `async get_type(type_id: int) -> TicketType | None`
  - `validate_answers(ticket_type: TicketType, answers: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]` — renvoie `(paires libellé/réponse nettoyées, erreurs)` ; coupe les espaces, refuse un champ requis vide, une réponse trop longue (100 courte / 1000 longue), un nombre de réponses ≠ nombre de champs, retire les caractères de contrôle.
  - `async has_open_panel_ticket(guild_id: int, user_id: int) -> bool` (`status = 'open' AND type_id IS NOT NULL`)
  - `@dataclass OpenResult(status: Literal["opened","already","invalid","unavailable","failed"], channel: discord.TextChannel | None = None, errors: list[str] = [])`
  - `async create_ticket_from_type(bot, guild, member, type_id: int, answers: Sequence[str]) -> OpenResult` — seule voie de création : type absent ou désactivé → `unavailable` ; réponses invalides → `invalid` ; déjà un ticket de panneau → `already` ; sinon `Tickets.create_ticket_channel(guild, member, subject, description, prefix=type.prefix, type_id=…, answers=…)`. Le sujet = libellé du type + première réponse tronquée à 80.
- Consumes (Task 1): colonnes `slug`, `prefix`, `position`, `enabled`, `fields`, `tickets.answers`.

- [ ] **Step 1: Tests** : `validate_answers` (requis vide, trop long court/long, mauvais nombre, espaces et caractères de contrôle nettoyés, `@everyone` conservé tel quel dans le texte) ; `load_types` ne renvoie que les actifs, triés ; `create_ticket_from_type` : `unavailable` pour un type désactivé, `invalid` sans création, `already` sans création, `opened` appelle `create_ticket_channel` une seule fois avec `prefix`, `type_id`, `answers` ; la création concurrente de deux appels du même membre ne produit qu'un salon (verrou `asyncio.Lock` par membre) ; l'embed d'accueil de `create_ticket_channel` reçoit un champ par réponse et un `allowed_mentions` vide pour l'envoi.
- [ ] **Step 2: Lancer** `pytest tests/test_ticket_types.py -v`. Expected: FAIL.
- [ ] **Step 3: Implémenter** le module (`db_manager`, parse du JSONB en `TicketField`) ; étendre `create_ticket_channel` (INSERT avec `type_id` et `answers` en JSON ; si `answers` fourni, l'embed d'accueil contient un champ par réponse au lieu de « Sujet/Description » ; `channel.send(..., allowed_mentions=discord.AllowedMentions(users=[member]))` pour le ping du membre seulement).
- [ ] **Step 4: Lancer** `pytest` (suite bot complète). Expected: PASS.
- [ ] **Step 5: Commit** `feat(tickets): types de tickets et création unique`.

---

### Task 3: Panneau Discord (liste déroulante, formulaire, commande)

**Files:**
- Create: `bot/cogs/system/ticket_panel.py`
- Test: `bot/tests/test_ticket_panel.py`

**Interfaces:**
- Consumes (Task 2): `load_types`, `get_type`, `create_ticket_from_type`, `OpenResult`.
- Produces:
  - `class TicketPanelView(discord.ui.View)` : `timeout=None`, une `Select` de `custom_id="ticket_panel_select"` ; `build_options(types) -> list[discord.SelectOption]` (emoji, libellé, description tronquée à 100).
  - `class TicketTypeModal(discord.ui.Modal)` construit depuis un `TicketType` (un `TextInput` par champ, `custom_id` `f0`…`f4`, `paragraph` si `long`, `required`, `placeholder`) ; `on_submit` répond en `defer(ephemeral=True)`, appelle `create_ticket_from_type` et répond selon `OpenResult.status` (messages en français : ouvert avec lien du salon / déjà un ticket / formulaire invalide avec les erreurs / type indisponible / échec).
  - `async publish_panel(bot, guild, channel: discord.TextChannel | None = None) -> discord.Message | None` : poste ou met à jour (édite le message `ticket_panels.message_id` si existant, sinon en crée un dans `channel`) l'embed du panneau avec `TicketPanelView` et les options à jour ; enregistre `channel_id` et `message_id` ; renvoie `None` si aucun salon connu.
  - Commande `/tickets panneau [salon]` (`@command_enabled()`, `@administration_only()`) ; le groupe `tickets` ne doit pas entrer en conflit avec `/ticket` ni `/newticket`.
  - `TicketPanelCog.cog_load` appelle `bot.add_view(TicketPanelView(bot))`.

- [ ] **Step 1: Tests** : options construites dans l'ordre avec emoji/description ; choisir un type ouvre un modal dont les champs correspondent (nombre, style, requis) ; soumission appelle `create_ticket_from_type` avec les réponses dans l'ordre ; chaque statut produit le message attendu et aucune exception ; type supprimé entre-temps → message « indisponible » ; `publish_panel` édite si `message_id` connu, crée sinon, renvoie `None` sans salon ; la commande refuse un non-administrateur (comme les autres commandes protégées).
- [ ] **Step 2: Lancer** `pytest tests/test_ticket_panel.py -v`. Expected: FAIL.
- [ ] **Step 3: Implémenter** le cog (l'interaction de la liste déroulante charge le type par id, jamais depuis un état en mémoire).
- [ ] **Step 4: Lancer** la suite bot. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tickets): panneau Discord à liste déroulante`.

---

### Task 4: Routes de l'API interne du bot

**Files:**
- Modify: `bot/api.py`
- Test: `bot/tests/test_api_tickets_panel.py`

**Interfaces:**
- Consumes: `create_ticket_from_type`, `publish_panel`, `load_types`.
- Produces :
  - `POST /tickets/open` (corps `{user_id: int, type_id: int, answers: list[str]}`) → `{"status": "opened"|"already"|"invalid"|"unavailable"|"not_member"|"failed", "channel_id": str|null, "guild_id": str, "errors": [str]}` ; membre absent du serveur → `not_member`.
  - `POST /tickets/panel/refresh` → `{"ok": bool, "updated": bool}`.
  - Les deux sous `Depends(_require_token)`, comme les routes `/moderation/*`.

- [ ] **Step 1: Tests** (modèle `test_api_moderation_suite.py`) : jeton exigé ; chaque statut de `OpenResult` est relayé ; `user_id` inconnu → `not_member` sans création ; `answers` de mauvaise taille → `invalid` ; `refresh` sans salon connu → `updated: false`.
- [ ] **Step 2: Lancer** `pytest tests/test_api_tickets_panel.py -v`. Expected: FAIL.
- [ ] **Step 3: Implémenter** les deux routes.
- [ ] **Step 4: Lancer** la suite bot. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tickets): routes du bot pour ouvrir un ticket et rafraîchir le panneau`.

---

### Task 5: Routes web-api (types, ouverture, administration)

**Files:**
- Modify: `web-api/routes/tickets.py`
- Test: `web-api/tests/test_ticket_types_routes.py`

**Interfaces:**
- Consumes (Task 4): routes du bot `/tickets/open`, `/tickets/panel/refresh` via `bot_client` (voir `_relay` de `routes/modsuite.py` pour l'appel POST et la gestion `None` → 502).
- Produces (toutes sous le préfixe existant `/tickets`) :
  - `GET /tickets/types` (membre connecté) → `{"types": [{id, slug, label, emoji, description, fields:[{label, required, long, placeholder}]}]}` actifs seulement, triés.
  - `POST /tickets/open` (`@limiter.limit("3/minute")`, corps `{type_id: int, answers: list[str]}`) → relaie avec `user_id=int(user["sub"])` ; `opened` → 200 `{"channel_id","guild_id"}` ; `already` → 409 ; `invalid` → 422 avec `errors` ; `unavailable` → 404 ; `not_member` → 403 « Rejoins d'abord le serveur Discord » ; `failed` ou bot injoignable → 502.
  - Administration (droit `tickets.manage`) : `GET /tickets/admin/types` (tous, dont désactivés, avec `prefix`, `position`, `enabled`) ; `POST /tickets/admin/types` ; `PUT /tickets/admin/types/{id}` ; `DELETE /tickets/admin/types/{id}`. Validation (modèle Pydantic) : mêmes bornes que les Global Constraints, 1 à 5 champs, slug et préfixe au bon format, slug unique (409). `DELETE` refuse (409, « Désactive-le plutôt ») si un ticket référence le type. Après chaque écriture, appel best-effort de `/tickets/panel/refresh` ; la réponse contient `"panel_refreshed": bool`.
  - `POST /tickets/admin/panel/refresh` (droit `tickets.manage`) relaie au bot.
  - Les routes `/tickets/types`, `/tickets/open`, `/tickets/admin/*` sont déclarées **avant** `/{ticket_id}/transcript` pour ne pas être masquées.

- [ ] **Step 1: Tests** (`fake_db.on(...)`) : sans session 401 ; types désactivés absents de `GET /tickets/types` ; `POST /tickets/open` utilise `user["sub"]` même si le corps contient un `user_id` ; chaque statut du bot donne le bon code ; limite 3/min ; admin refusé sans `tickets.manage` ; validation (6 champs, libellé de 46 caractères, slug invalide, préfixe invalide) → 422 ; doublon de slug → 409 ; `DELETE` d'un type référencé → 409 ; une écriture appelle le rafraîchissement et signale `panel_refreshed: false` si le bot est injoignable sans échouer.
- [ ] **Step 2: Lancer** `cd web-api && pytest tests/test_ticket_types_routes.py -v`. Expected: FAIL.
- [ ] **Step 3: Implémenter** les routes.
- [ ] **Step 4: Lancer** la suite web-api complète. Expected: PASS.
- [ ] **Step 5: Commit** `feat(tickets): API web des types de tickets`.

---

### Task 6: Site — client API et ouverture d'un ticket

**Files:**
- Modify: `web/src/lib/api/types.ts`, `web/src/lib/api/client.ts`, `web/src/lib/api/server.ts`, `web/src/app/[locale]/tickets/page.tsx`
- Create: `web/src/components/tickets/new-ticket-form.tsx`
- Test: `web/src/components/tickets/__tests__/new-ticket-form.test.tsx`, mise à jour de `web/src/app/[locale]/tickets/__tests__/`

**Interfaces:**
- Consumes (Task 5): `GET /tickets/types`, `POST /tickets/open`.
- Produces : types `TicketTypeField`, `PublicTicketType`, `AdminTicketType` ; `getTicketTypes(token)` (serveur) ; `api.openTicket(typeId, answers)` et `api.ticketTypes()` (client) ; composant `NewTicketForm({ types })` : choix du type (liste déroulante), champs générés (`textarea` si `long`, `required`, `maxLength` 100/1000), envoi, message de succès avec lien `https://discord.com/channels/<guild_id>/<channel_id>`, messages d'erreur métier affichés tels quels (`setError` direct : `adminErrorText` masque les erreurs simples).

- [ ] **Step 1: Tests** : le formulaire affiche les champs du type choisi et change quand on change de type ; un champ requis vide bloque l'envoi ; succès affiche le lien ; 409 affiche « Tu as déjà un ticket ouvert » ; 422 affiche les erreurs ; 403 invite à rejoindre le serveur ; la page `/tickets` affiche le formulaire pour un membre connecté et rien de plus pour un visiteur.
- [ ] **Step 2: Lancer** `cd web && npx vitest run src/components/tickets` . Expected: FAIL.
- [ ] **Step 3: Implémenter** types, client, serveur, composant, intégration à la page (au-dessus de l'historique).
- [ ] **Step 4: Lancer** `npm test && npm run lint`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(site): ouvrir un ticket depuis le site`.

---

### Task 7: Site — éditeur des types dans /admin/tickets

**Files:**
- Create: `web/src/components/admin/ticket-types-editor.tsx`
- Modify: `web/src/app/[locale]/admin/tickets/page.tsx`, `web/src/lib/api/{types,client,server}.ts`
- Test: `web/src/components/admin/__tests__/ticket-types-editor.test.tsx`

**Interfaces:**
- Consumes (Task 5) : `GET/POST/PUT/DELETE /tickets/admin/types`, `POST /tickets/admin/panel/refresh`.
- Produces : `TicketTypesEditor({ initial, canManage })` : liste des types (activer/désactiver, position, supprimer avec `ConfirmButton`), formulaire de création et de modification (libellé, emoji, description, préfixe, slug à la création seulement, 1 à 5 champs ajoutables et supprimables avec libellé, « long », « requis », exemple), bouton « Mettre à jour le panneau Discord », message indiquant `panel_refreshed: false` sans bloquer.

- [ ] **Step 1: Tests** : la liste affiche les 5 types ; ajouter un champ jusqu'à 5 puis le bouton s'efface ; créer un type envoie le bon corps ; une 409 « Désactive-le plutôt » s'affiche ; le bouton de suppression demande confirmation ; sans `canManage` tout est en lecture seule ; la parité des 5 types de départ est vérifiée contre un jeu de données de test aligné sur la migration.
- [ ] **Step 2: Lancer** `npx vitest run src/components/admin/__tests__/ticket-types-editor.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implémenter** le composant et l'intégrer à la page admin (rendu serveur des types avec le jeton de session).
- [ ] **Step 4: Lancer** `npm test && npm run lint`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(site): éditeur des types de tickets`.

---

### Task 8: Commandes, documentation, déploiement

**Files:**
- Modify: `web/src/content/commands.ts` (ajout de `/tickets panneau`, test de parité), `CLAUDE.md` (section « Panneau de tickets »), mémoire du projet.

- [ ] **Step 1:** ajouter `/tickets panneau` à la page des commandes ; lancer `cd web && npm test` (le test de parité doit passer).
- [ ] **Step 2:** lancer les trois suites complètes (`bot`, `web-api`, `web` avec lint). Expected: tout vert.
- [ ] **Step 3:** documenter dans `CLAUDE.md` (types en base, un seul point de création, ticket de panneau = `type_id IS NOT NULL`, migration 033).
- [ ] **Step 4:** fusionner dans `main`, pousser, puis en production : `git pull`, `PSQL="docker compose exec -T db psql -q -v ON_ERROR_STOP=1 -U hermes -d hermes" sh db/migrate.sh --dry-run` puis sans option, `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build bot web-api web`, vérification des logs (« Commandes slash synchronisées »).
- [ ] **Step 5:** publier le panneau (`/tickets panneau` dans `#ouvrir-un-ticket`, créé en lecture seule si demandé), puis vérifier dans Chrome : page `/tickets` et `/admin/tickets` (lecture seule, aucune suppression), et essai réel avec le compte test (ouvrir un ticket de chaque type, vérifier un seul ticket par membre).
- [ ] **Step 6: Commit** `docs(tickets): panneau de tickets`.

---

### Task 9: Retirer `/newticket`

**Files:**
- Modify: `bot/cogs/system/ticket_manager.py` (supprimer la commande `newticket`, `NewTicketModal` et `_create_ticket` s'ils ne sont plus utilisés ; mettre à jour la docstring du fichier), tests qui les couvrent, `CLAUDE.md` si elle les cite.
- Interfaces: Consumes — le panneau (Task 3) est le seul point d'entrée ; `create_ticket_channel` reste utilisé par le panneau, l'automod et les contestations.

- [ ] **Step 1:** rechercher les usages (`grep -rn "newticket\|NewTicketModal\|_create_ticket"` hors `docs/` et `.superpowers/`) ; écrire un test qui vérifie que le cog `Tickets` n'expose plus de commande `newticket`.
- [ ] **Step 2:** lancer ce test. Expected: FAIL.
- [ ] **Step 3:** supprimer la commande, le modal et la méthode devenus inutiles ; garder `/ticket close|add|remove|list`, `TicketControlView` et `create_ticket_channel`.
- [ ] **Step 4:** lancer les trois suites. Expected: PASS ; la synchronisation des commandes retire `/newticket` au prochain démarrage.
- [ ] **Step 5: Commit** `refactor(tickets): retirer /newticket au profit du panneau`.
