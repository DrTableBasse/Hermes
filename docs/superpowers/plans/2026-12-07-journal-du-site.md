# Journal du site — plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** chaque requête reçue par web-api est enregistrée (journal brut), chaque action de gestion écrit une
ligne lisible dans `audit_events`, et une page `/admin/journal` permet de chercher dans les deux, dans le respect
du RGPD.

**Architecture:** un middleware ASGI pur met dans une `ContextVar` un porteur mutable `{request_id, user_id}`,
mesure la requête et pousse une ligne dans une file en mémoire, écrite par lots dans `site_requests` par une tâche
de fond. `admin._log` lit `request_id` dans ce porteur. Un registre classe chaque route qui modifie
(`gestion` / `membre` / `apercu`) ; des tests forcent la couverture. Lecture par de nouvelles routes
`/admin/journal/*` et une page Next à deux onglets.

**Tech Stack:** FastAPI 0.136 / Starlette 1.2, asyncpg, PostgreSQL ; Next 16, React 19, vitest.

**Spec:** `docs/superpowers/specs/2026-12-07-journal-du-site-design.md`

## Global Constraints

- Migration `db/migrations/060_site_journal.sql`, idempotente, reflétée dans `db/init.sql`.
- Requêtes conservées **90 jours**, actions **365 jours** (purge des actions déjà faite par le bot :
  `bot/cogs/system/audit_journal.py`, `RETENTION_DAYS = 365` ; ne rien ajouter côté actions).
- Rien n'est journalisé pour `/health`.
- Corps enregistré **seulement** pour les routes classées `gestion` ; jamais pour GET ni pour `membre`.
- Masquage : clé contenant (insensible à la casse) `secret`, `password`, `token`, `key` → `"***"`, à toute
  profondeur, aussi dans la chaîne de requête. JSON stocké tronqué à 4 Ko (`"_tronque": true`). Multipart :
  `{"_fichier": true, "content_type": ..., "taille": ...}`, jamais les octets.
- File en mémoire : vidage toutes les 2 s ou à 200 lignes, borne 10 000 (au-delà : perdu et compté).
- Alerte d'échec du journal (écriture `_log`, lot de requêtes, débordement) : au plus **une par 15 min**, avec le
  nombre d'échecs depuis la dernière, via `health_watch._emit`.
- Droit `journal.view` « Voir le journal du site » ajouté **en dernier** du catalogue, identique dans
  `web-api/permissions.py` et `web/src/lib/permissions.ts`.
- Onglet Requêtes (IP, user-agent, corps) et lien « requête » : **administrateurs seulement** (`is_admin`), refusé
  par web-api (403) à tout autre, même avec `journal.view`.
- Textes de tickets jamais copiés (ni corps ni `details`).
- Valeurs utilisateur toujours en paramètres SQL ; listes fermées validées ; CSV protégé contre les formules
  (`audit.csv_cell`).
- Français dans les libellés, accents compris ; dates affichées en heure de Paris.

## Review Focus

- Une requête qui lève une exception non gérée (500) doit quand même produire sa ligne `site_requests`
  (statut 500) : test dans la tâche 3.
- Une réponse en streaming (export CSV, médias) ne doit pas être bufferisée ni cassée par le middleware : test
  dans la tâche 3 (export CSV toujours servi en entier).
- Un corps JSON invalide ou non-UTF-8 sur une route `gestion` ne doit pas faire échouer la requête : stocké
  `{"_brut": "<illisible>"}` (tâche 2).
- Une valeur secrète dans une liste d'objets (`[{"api_key": ...}]`) est masquée : test de `mask` (tâche 2).
- Un modérateur avec `journal.view` mais sans `is_admin` n'obtient jamais d'IP : 403 sur `/requests` et champ
  `request_id` absent des actions qui lui sont servies (tâche 6).

---

### Task 1: Migration 060

**Files:**
- Create: `db/migrations/060_site_journal.sql`
- Modify: `db/init.sql` (après la table `audit_events`)

**Interfaces:**
- Produces: table `site_requests(id UUID PK, occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), method VARCHAR(8) NOT
  NULL, path TEXT NOT NULL, route TEXT, query TEXT, status SMALLINT NOT NULL, duration_ms INTEGER NOT NULL,
  user_id BIGINT, ip VARCHAR(64), user_agent VARCHAR(255), body JSONB)` ; index `occurred_at DESC`, `user_id`,
  `route`, `status` ; colonne `audit_events.request_id UUID` + index.

- [ ] **Step 1: Écrire la migration** (`CREATE TABLE IF NOT EXISTS`, `ADD COLUMN IF NOT EXISTS`,
  `CREATE INDEX IF NOT EXISTS`) et la recopier dans `init.sql`.
- [ ] **Step 2: Vérifier deux passages sur une base jetable** du serveur (comme pour 059 : créer `essai060`,
  y jouer `init.sql` d'avant puis la migration deux fois, `\d site_requests`, supprimer la base).
  Attendu : aucun échec au second passage.
- [ ] **Step 3: Commit** `feat(journal): migration 060 site_requests et request_id`

### Task 2: Noyau du journal (`web-api/journal.py`)

**Files:**
- Create: `web-api/journal.py`, `web-api/tests/test_journal_core.py`
- Modify: `web-api/routes/admin.py` (`_log`)

**Interfaces:**
- Produces:
  - `current: ContextVar[dict | None]` — porteur `{"request_id": uuid.UUID, "user_id": int | None}`.
  - `mask(value: Any) -> Any` — copie masquée (dict, list, scalaires).
  - `mask_query(query: str) -> str`.
  - `body_for_log(content_type: str | None, raw: bytes, declared_length: int | None) -> dict` — JSON masqué
    tronqué, ou fichier, ou `{"_brut": "<illisible>"}`.
  - `changes(before: dict, after: dict) -> dict | None` — `{"avant": {...}, "après": {...}}` avec les seules clés
    changées (masquées) ; `None` si rien ne change.
  - `enqueue(row: dict) -> None` ; `async flush_once() -> int` ; `async purge_once() -> int` (DELETE > 90 jours) ;
    `async journal_loop() -> None` (vidage 2 s, purge toutes les 24 h).
  - `async report_failure(source: str) -> None` — compte et alerte (une par 15 min).
  - `_log` : ajoute `request_id` (depuis `current`) à l'INSERT ; en cas d'exception appelle
    `report_failure("actions")`.

- [ ] **Step 1: Tests qui échouent**

```python
def test_mask_nested():
    assert journal.mask({"a": 1, "Client_Secret": "x", "l": [{"api_key": "k"}]}) == \
        {"a": 1, "Client_Secret": "***", "l": [{"api_key": "***"}]}

def test_mask_query():
    assert journal.mask_query("page=2&token=abc") == "page=2&token=***"

def test_body_truncated():
    b = journal.body_for_log("application/json", json.dumps({"t": "x" * 10000}).encode(), None)
    assert b["_tronque"] is True and len(json.dumps(b)) <= 4200

def test_body_multipart():
    assert journal.body_for_log("multipart/form-data; boundary=z", b"...", 1234) == \
        {"_fichier": True, "content_type": "multipart/form-data", "taille": 1234}

def test_body_invalid_json():
    assert journal.body_for_log("application/json", b"\xff{", None) == {"_brut": "<illisible>"}

def test_changes_only_changed():
    assert journal.changes({"p": 1, "n": "a"}, {"p": 2, "n": "a"}) == {"avant": {"p": 1}, "après": {"p": 2}}
    assert journal.changes({"p": 1}, {"p": 1}) is None

def test_queue_bounded(): ...       # 10 001 enqueue → 10 000 en file, 1 perdu compté
def test_flush_batches(fake_db): ...  # une seule requête INSERT … (executemany ou unnest) pour N lignes
def test_flush_failure_alerts_once(fake_db, monkeypatch): ...  # deux échecs en < 15 min → un seul _emit
def test_log_carries_request_id(fake_db): ...  # current = {"request_id": U} → args de l'INSERT contiennent U
def test_log_failure_reports(fake_db, monkeypatch): ...  # INSERT lève → report_failure("actions") appelé
```

- [ ] **Step 2: Lancer** `cd web-api && pytest tests/test_journal_core.py -q` → échecs (module absent).
- [ ] **Step 3: Implémenter** `journal.py` et la modification de `_log`. Écriture par lot : `database` n'a pas
  d'`executemany` ; ajouter `database.executemany(sql, rows)` (pool `acquire` + `executemany`) et le doubler dans
  `FakeDB` de `tests/conftest.py`.
- [ ] **Step 4: Lancer** les tests de la tâche + `tests/test_audit_log_write.py` → PASS.
- [ ] **Step 5: Commit** `feat(journal): noyau (masquage, file, purge, alertes, request_id)`

### Task 3: Middleware, identité, registre

**Files:**
- Create: `web-api/journal_middleware.py`, `web-api/journal_registry.py`, `web-api/tests/test_journal_middleware.py`,
  `web-api/tests/test_journal_registry.py`
- Modify: `web-api/main.py`, `web-api/middleware/auth_middleware.py`

**Interfaces:**
- Consumes: tâche 2 (`current`, `enqueue`, `body_for_log`, `mask_query`, `journal_loop`).
- Produces:
  - `class RequestJournal` (ASGI pur : `__init__(self, app)`, `async __call__(scope, receive, send)`), ajouté
    **en dernier** dans `main.py` (donc le plus externe : il voit aussi les 429 et les 500).
  - `journal_registry.CLASSES: dict[tuple[str, str], Literal["gestion", "membre", "apercu"]]`, clé
    `(méthode, gabarit complet de route)` ex. `("PUT", "/shop/admin/items/{item_id}")`.
  - `journal_registry.is_gestion(method: str, route: str | None) -> bool`.
  - `_fetch_session` / `get_current_user` / `get_optional_user` écrivent `user_id` (int de `discordId`) dans le
    porteur `journal.current.get()` s'il existe.
  - `lifespan` lance `journal.journal_loop()` avec les autres tâches de fond, et un dernier `flush_once()` à
    l'arrêt.

Le middleware : crée le porteur et le pose dans `current` ; enveloppe `receive` pour garder le corps (jusqu'à
64 Ko, au-delà seulement la taille) **uniquement si** la route est `gestion` — la route n'est connue qu'après
routage : garder les morceaux reçus en mémoire bornée et décider à la fin ; enveloppe `send` pour lire le statut
sans retenir le corps de la réponse ; dans un `finally`, `enqueue` la ligne (statut 500 si aucune réponse n'est
partie). Gabarit de route : `scope.get("route").path` s'il existe, sinon `None`. IP : en-tête `x-client-ip`.

- [ ] **Step 1: Tests qui échouent**

```python
def test_get_logged_without_body(client, fake_db): ...        # GET /leaderboard… → 1 ligne, body None
def test_health_not_logged(client): ...
def test_gestion_body_masked(client, fake_db): ...  # PUT /admin/integrations/twitch (admin) → body {"client_id": ..., "client_secret": "***"}
def test_member_route_no_body(client, fake_db): ...  # PUT /birthday/me → body None, user_id posé
def test_unhandled_error_logged_500(client): ...     # route de test qui lève → ligne status 500
def test_streaming_csv_intact(client, fake_db): ...  # GET /admin/audit.csv → contenu complet, ligne journalisée
def test_identity_recorded(client, fake_db): ...     # session valide → user_id = discordId
def test_request_id_shared_with_log(client, fake_db): ...  # action gestion → audit_events.request_id == site_requests.id
```

```python
# test_journal_registry.py
def test_every_mutating_route_classified():
    from main import app
    mutating = {(m, r.path) for r in app.routes if isinstance(r, APIRoute)
                for m in r.methods if m in {"POST", "PUT", "PATCH", "DELETE"}}
    assert mutating - CLASSES.keys() == set()
    assert CLASSES.keys() - mutating == set()   # pas d'entrée morte
```

- [ ] **Step 2: Lancer** → échecs.
- [ ] **Step 3: Implémenter** ; remplir `CLASSES` avec l'inventaire de la spec (40 déjà journalisées + 37 +
  routes de membre ; `apercu` : `channels …/preview`). Les routes du staff sur un bien de membre
  (`PATCH /community-events/{id}`, `POST /community-events/{id}/cancel`, `POST /tickets/{id}/messages`,
  `POST /tickets/{id}/messages/image`) sont `membre` (pas de corps), leur action est écrite par la tâche 4d.
- [ ] **Step 4: Lancer** `pytest -q` (tout web-api) → PASS.
- [ ] **Step 5: Commit** `feat(journal): middleware des requêtes, identité, registre des routes`

### Task 4: Actions manquantes (quatre lots indépendants, parallélisables)

Commun aux lots :
- `await _log(action, actor_id, target_id=None, details=None, success=True, target_name=None)` (import depuis
  `routes.admin`), après le succès ; si le bot refuse, `success=False` + `details["error"]` puis on relève
  l'erreur (forme `_sanction`).
- Modification : lire la ligne avant, écrire, `details = journal.changes(avant, après)` (si `None`, pas de ligne).
- Chaque action ajoutée à `KIND_OF_ACTION` (valeurs dans la liste fermée `audit.KINDS`, pas de nouveau `kind`).
- Fichier de test unique partagé `web-api/tests/test_journal_actions.py` : un dict
  `CASES: dict[tuple[str, str], Callable]` (une fonction par route qui appelle la route et vérifie la ligne :
  action, `actor_id`, cible) ; chaque lot ajoute ses entrées dans son propre fichier
  `tests/journal_cases_<lot>.py` importé par `test_journal_actions.py`.
- Garde : `test_gestion_routes_covered` — `{k for k, v in CLASSES.items() if v == "gestion"} == CASES.keys() |
  ALREADY_LOGGED`, où `ALREADY_LOGGED` liste les 40 routes déjà journalisées (couvertes par leurs tests existants).
  Ce test est ajouté par le lot 4a ; les autres lots doivent le faire passer pour leurs routes.

Actions (nom → kind) :

**4a Modération** (`automod.py`, `modsuite.py`) : `automod_config_update`→setting ; `automod_case_lift`,
`automod_case_kick`→sanction ; `automod_audit_fix`→permission ; `appeal_accept`, `appeal_reject`→sanction ;
`member_check_approve`→member, `member_check_kick`→sanction.

**4b Réglages et boutique** (`settings.py`, `shop.py`, `voice_rooms.py`, `community_events.py` config,
`tickets.py` admin, `stream_alerts.py` clés) : `setting_update`→setting (cible = clé, avant/après) ;
`setting_create_channel`→channel ; `shop_item_create|update|delete`→setting ; `wafi_adjust`→member (cible = membre,
montant, motif) ; `ads_channel_update`→setting ; `voice_config_update`→setting ; `voice_rental_end`→member ;
`voice_ban_add|remove`→sanction ; `event_config_update`→setting ; `event_announce_channel`→channel ;
`ticket_type_create|update|delete`→setting ; `ticket_panel_refresh`→setting ;
`twitch_keys_set|clear`, `youtube_key_set|clear`→setting, **details vides** (jamais de valeur de clé).

**4c Contenu** (`articles.py`, `tags.py`, `media.py`, `content.py` pages, `grades.py`, `staff.py` admin, `admin.py`
galerie) : `article_create|update|delete`, `tag_create|update|delete`, `media_upload` (nom, type, taille),
`page_update`, `grade_update`, `staff_update`, `gallery_update|delete` → content. Pour un article ou une page,
`changes` porte sur titre, statut, slug ; le texte long n'est pas copié, seulement `"contenu modifié": true`.

**4d Staff sur un bien de membre** (`community_events.py`, `tickets.py`) : `community_event_update`,
`community_event_cancel`→content, écrites **seulement** si l'acteur n'est pas l'organisateur ;
`ticket_staff_reply`→content, **seulement** si l'auteur n'est pas le propriétaire du ticket, `details =
{"longueur": n}` ou `{"image": true}`, jamais le texte.

Pour chaque lot :
- [ ] **Step 1: Écrire les cas** dans `tests/journal_cases_<lot>.py` (un par route, plus pour 4d un cas « le
  propriétaire lui-même → aucune ligne »).
- [ ] **Step 2: Lancer** `pytest tests/test_journal_actions.py -q` → les cas du lot échouent.
- [ ] **Step 3: Ajouter les `_log`** dans les routes du lot.
- [ ] **Step 4: Lancer** tout web-api `pytest -q` → PASS.
- [ ] **Step 5: Commit** `feat(journal): actions <lot>`

### Task 5: Droit `journal.view` et lecture du journal (web-api)

**Files:**
- Modify: `web-api/permissions.py`, `web/src/lib/permissions.ts` (+ groupe « Administration » de
  `PERMISSION_GROUPS`), comptes des tests (`test_permissions_catalog.py` 20, `web` : `acces.test.tsx`,
  `site-permissions.test.ts`)
- Create: `web-api/routes/journal.py`, `web-api/tests/test_journal_read.py` ; inclure le routeur dans `main.py`

**Interfaces:**
- Produces (préfixe `/admin/journal`) :
  - `GET /actions?page&q&actor&action&kind&success&from&to` → `{events: [...], total, page, pages}` ; lignes
    `source='site'` ; chaque ligne = format `audit._event` + `request_id` **seulement si `is_admin`**.
    Droit `journal.view`. Réutiliser `audit.build_audit_filters` (en forçant `source=site`).
  - `GET /actions/facets` → `{actions: [str], actors: [{id, name}]}` (cache 60 s).
  - `GET /actions.csv` (même filtres, 10 000 lignes, `csv_cell`).
  - `GET /requests?page&q&user&method&route&status&from&to&request_id` → `{requests: [...], total, page, pages}` ;
    `status` ∈ {`2xx`,`3xx`,`4xx`,`5xx`} ; **admin seulement** (403 sinon).
  - `GET /requests.csv` (admin seulement).

- [ ] **Step 1: Tests qui échouent** : `test_actions_requires_journal_view` (403 sans droit),
  `test_actions_hide_request_id_for_non_admin`, `test_requests_admin_only` (403 avec `journal.view` seul),
  `test_requests_filters_in_params` (aucune valeur dans le SQL), `test_requests_status_class_validated` (422 sur
  `6xx`), `test_csv_formula_escaped`, `test_catalog_has_journal_view_last`.
- [ ] **Step 2: Lancer** → échecs. **Step 3: Implémenter.** **Step 4:** `pytest -q` → PASS.
- [ ] **Step 5: Commit** `feat(journal): droit journal.view et routes de lecture`

### Task 6: Page « Journal du site » (web)

**Files:**
- Modify: `web/src/lib/admin-sections.ts` (`{ href: "/admin/journal", label: "Journal du site", permission:
  "journal.view" }` en dernier), `web/src/lib/api/types.ts`, `web/src/lib/api/client.ts`, `web/src/lib/audit.ts`
  (libellés des actions de la tâche 4 + fonction `sectionOf(action: string): string` : Modération, Réglages,
  Boutique, Salons vocaux, Événements, Tickets, Streamers, Contenu, Rôles, Salons, Jeux, Accès, Quêtes),
  `web/src/components/admin/__tests__/access.test.tsx` (pages et nombre d'entrées)
- Create: `web/src/app/[locale]/admin/journal/page.tsx`, `web/src/components/admin/site-journal.tsx`,
  `web/src/components/admin/__tests__/site-journal.test.tsx`

**Interfaces:**
- Consumes: routes de la tâche 5. La page serveur suit `admin/reglages/page.tsx` (`gate.isAdmin`) et passe
  `isAdmin` au composant.
- Produces: `SiteJournal({ isAdmin }: { isAdmin: boolean })` — onglets « Actions » et « Requêtes » (ce dernier
  absent si `!isAdmin`) ; filtres : recherche, auteur, section/action (Actions) ou méthode/route/statut
  (Requêtes), dates du/au, « échecs seulement » ; pagination 50 ; export CSV ; ligne dépliable (avant/après ou
  corps masqué) ; lien « requête » (admin) qui ouvre l'onglet Requêtes filtré sur `request_id`. Reprendre les
  styles de `audit-journal.tsx`.

- [ ] **Step 1: Tests qui échouent** : onglet Requêtes absent pour un non-admin ; filtres envoyés en paramètres ;
  avant/après rendu (« prix : 500 → 750 ») ; lien requête bascule d'onglet avec le filtre ; statut 5xx en orange.
- [ ] **Step 2: Lancer** `cd web && npx vitest run src/components/admin/__tests__/site-journal.test.tsx` → échecs.
- [ ] **Step 3: Implémenter.** **Step 4:** `npm test && npm run lint && npx tsc --noEmit` → PASS.
- [ ] **Step 5: Commit** `feat(journal): page Journal du site`

### Task 7: Documentation, relecture, mise en production

**Files:** `CLAUDE.md` (section « Journal du site » : tables, droits, durées, RGPD — accès d'un membre = export
filtré `user_id`, effacement refusable pendant la conservation ; ajout aux procédures d'effacement),
`docs/ops/journal-mentions-legales.md` (paragraphe prêt à coller dans la page des mentions : données, finalité,
durées 90/365 j, qui y accède, droits), `RESUME-SESSION.md`.

- [ ] **Step 1:** écrire la doc. **Step 2:** relecture `relecteur` (sonnet) par zone : SQL ; web-api ; web.
  Corriger. **Step 3:** suites complètes bot/web-api/web vertes. **Step 4:** fusion sur `main`, déploiement
  (sauvegarde `pg_dump`, `db/migrate.sh`, rebuild `web-api web`). **Step 5:** essai réel : modifier un réglage
  sans effet, vérifier la ligne dans les deux onglets et le lien requête ; vérifier qu'un compte non-admin avec
  `journal.view` n'a pas l'onglet Requêtes (ou le simuler par test si aucun compte d'essai).
