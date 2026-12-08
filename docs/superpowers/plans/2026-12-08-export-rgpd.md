# Export RGPD Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** un membre connecté télécharge ses données (ZIP) depuis `/profil`.

**Architecture:** paquet `web-api/rgpd/` : une liste explicite de requêtes (`registry.py`), des filtres purs qui retirent les tiers (`mask.py`), un assembleur (`export.py`). Une route `GET /me/export`, un script `python -m rgpd`, un bouton sur le site. Un test sur base réelle garantit que chaque colonne est classée. Aucune migration, rien dans le bot.

**Tech Stack:** FastAPI, asyncpg, `zipfile` (bibliothèque standard), Next.js 16, vitest, PostgreSQL 15.

**Spec:** `docs/superpowers/specs/2026-12-08-export-rgpd-design.md` (à lire avant toute tâche).

## Global Constraints

- Branche `feat/export-rgpd`. Aucun `push` sans accord. Messages de commit terminés par la ligne `Co-Authored-By` de la session.
- Rien d'écrit sur disque ni conservé par web-api. Code asynchrone ; compression dans `asyncio.to_thread`.
- Jamais dans l'export : `session.token` ; `account.accessToken`, `refreshToken`, `idToken`, `password` ; `user_sessions.access_token`, `refresh_token` ; `push_subscriptions.endpoint`, `p256dh`, `auth` ; table `verification` ; `site_requests.body`.
- Ne pas réutiliser le masquage de `web-api/routes/audit.py` (fait pour l'équipe).
- Une requête qui échoue fait échouer tout l'export.
- 3 exports par 24 h et par membre, un seul à la fois. Archive : `mes-donnees-AAAA-MM-JJ.zip` (date de Paris). `Cache-Control: no-store`.
- Textes affichés et clés JSON en français ; dates ISO 8601 ; identifiants Discord en chaînes.
- Tests web-api : `cd web-api && pytest` ; site : `cd web && npm test && npm run lint`.

## Review Focus

- Membre sans aucune ligne en base (connecté pour la première fois) : archive valide, listes vides.
- `details` ou `answers` nuls, JSON inattendu (chaîne au lieu d'objet) : la ligne sort sans le champ, pas d'erreur 500.
- Pseudo d'un autre membre qui est un mot courant : le texte libre reste intact.
- Message du membre supprimé par un modérateur : `deleted_by` n'apparaît pas.
- Formulaire de l'équipe sur une sanction dont l'identifiant de bouton ne désigne pas la cible : à relire à la main sur l'export d'un modérateur avant la mise en ligne (limite connue).

## Environnement local

Python : `python -m venv <scratchpad>/v && <scratchpad>/v/Scripts/pip install -r web-api/requirements.txt -r web-api/requirements-dev.txt`.

Base jetable pour `test_rgpd_schema.py` (Git Bash, Docker Desktop lancé), depuis la racine :

```bash
export MSYS_NO_PATHCONV=1
docker run -d --rm --name rgpd-pg -p 5439:5432 -e POSTGRES_PASSWORD=x -e PGPASSWORD=x -e PGUSER=postgres -e PGDATABASE=postgres postgres:15-alpine
tar cf - db | docker exec -i rgpd-pg sh -c 'mkdir -p /r && tar xf - -C /r'
docker exec rgpd-pg sh -c 'until pg_isready -q -h 127.0.0.1; do sleep 1; done; cd /r && psql -q -v ON_ERROR_STOP=1 -f db/init.sql && MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh'
cd web-api && HERMES_TEST_DB=1 PG_HOST=localhost PG_PORT=5439 PG_USER=postgres PG_PASSWORD=x PG_DB=postgres pytest tests/test_rgpd_schema.py -v
```

Les noms de colonnes se lisent sur cette base (`information_schema.columns`), jamais dans les fichiers SQL : une migration supprime puis recrée `tickets`.

---

### Task 1 : la liste (`registry.py`) et son garde-fou

**Files:**
- Create: `web-api/rgpd/__init__.py`, `web-api/rgpd/registry.py`, `web-api/tests/test_rgpd_schema.py`, `ci/test-export.sh`
- Modify: `.gitlab/ci/quality.yml`

**Interfaces (Produces):**

```python
@dataclass(frozen=True)
class Source:
    file: str            # "compte" | "activite" | "boutique" | "moderation" | "tickets" | "contributions" | "journaux"
    key: str             # clé dans le JSON, unique par fichier
    table: str           # table principale
    columns: tuple[str, ...]   # colonnes de `table` lues (sorties ou servant au filtre)
    sql: str             # un seul paramètre : $1 = identifiant Discord (bigint) ; $1::bigint::text pour les colonnes texte
    json_columns: tuple[str, ...] = ()   # alias à décoder
    transform: str | None = None         # nom d'un filtre de mask.py (Task 2)

SOURCES: tuple[Source, ...]
EXCLUDED_TABLES: dict[str, str]               # table -> raison
IGNORED_COLUMNS: dict[str, dict[str, str]]    # table -> colonne -> raison
FORBIDDEN: frozenset[tuple[str, str]]         # les secrets de « Global Constraints »
def unclassified(columns: dict[str, set[str]]) -> list[str]   # "table" ou "table.colonne" non classées
```

**Classement à écrire** (alias SQL en français ; les colonnes d'une table non listées ci-dessous vont dans `IGNORED_COLUMNS` avec leur raison : « technique », « secret », « identité d'un tiers », « interne au bot ») :

| Fichier | Table (filtre) : contenu |
|---|---|
| compte | `user` (`"discordId"`) : name, image, discordId, createdAt, updatedAt, isAdmin, isRedacteur, sitePermissions · `account` (jointure `user`) : providerId, accountId, scope, accessTokenExpiresAt, refreshTokenExpiresAt, createdAt, updatedAt · `session` (jointure) : createdAt, updatedAt, expiresAt, ipAddress, userAgent · `user_sessions` : created_at, expires_at · `user_voice_data` : username, nickname, discord_avatar, is_member, last_seen, created_at, updated_at · `member_tenure`, `birthdays`, `birthday_changes`, `push_preferences`, `bump_reminder_subscribers`, `staff_profiles` (`user_id`) : tout sauf `user_id` · `push_subscriptions` : user_agent, created_at |
| activite | `user_voice_data` : les compteurs · `activity_daily`, `user_message_stats`, `user_voice_channels`, `user_command_stats`, `user_bump_stats`, `user_invite_stats`, `user_streaks`, `user_message_streaks`, `user_xp`, `quest_payouts`, `leaderboard_snapshots`, `tenure_milestones`, `user_reputation` : tout · `user_achievements` + nom et description de `achievements` · `user_quest_progress` + titre de `weekly_quests` · `user_notifications` : type, title, description, read, created_at |
| boutique | `wallets` : balance, infinite · `wafi_ledger` (`user_id`) : delta, kind, reason, created_at, `actor` (un **pseudo**, pas un identifiant) → NULL ou 'l''équipe' · `shop_purchases` : kind, name, price, status, granted, expires_at, created_at, prize · `wafi_stakes` + titre et genre de `wafi_events` · `wafi_events` (`winner_id`) : « gagnés » · `voice_rentals` : paid, status, end_reason, expires_at, abandoned, created_at, ended_at · `voice_rental_bans` (`user_id`) : created_at, par 'l''équipe' · `birthday_payouts` : year, amount, paid_at, role_until |
| moderation | `warn` : reason, create_time, par 'l''équipe' · `automod_logs` : action, reason, channel_id, created_at · `automod_cases` : status, opened_at, decided_at, decision · `member_checks` : reasons, status, created_at, decided_at · `appeals` : reason, status, opened_at, decided_at · `admin_logs` (`target_id`) : action_type, created_at, `details->>'reason'` seul |
| tickets | `tickets` (`user_id`) : id, ticket_number, subject, status, created_at, closed_at, channel_deleted_at, last_activity_at, answers, libellé de `ticket_types`, `transcript_html` (alias `transcript`) |
| contributions | `articles` (`author_id`), `article_comments`, `article_votes` (+ titre de l'article) · `media` (`uploaded_by`) : filename, original_name, url, size, created_at · `gallery_items` (`author_id`) : kind, file_name, clip_url, caption, hidden, created_at · `lfg_posts`, `lfg_joins` (+ jeu et date) · `community_events` (`organizer_id`) : title, description, game_key, starts_at, ends_at, capacity, status, created_at · `community_events` (tous les `transcript` non nuls) : titre, transcript, `transform="event_transcript"` · `community_event_signups`, `…_presence`, `…_reminders` (+ titre) · `suggestions` : content, status, staff_note, created_at, decided_at · `suggestion_votes` · `ad_requests` : body, link, price, status, created_at, decided_at · `endorsements` : deux sources, données (`from_user_id`) et reçues (`to_user_id`), category et created_at seulement · `voice_rental_messages` (`author_id`) : original_content, content, attachments, created_at, edited_at, deleted_at · `invite_codes` (`inviter_id`) : code, uses, max_uses, expires_at, is_active, created_at · `invite_uses` : invitations faites (`inviter_id`) : invite_code, joined_at ; arrivée (`invitee_id`) : joined_at seul |
| journaux | `audit_events` (`actor_id = $1`) : occurred_at, kind, action, source, channel_name, success, target_id, details, `transform="audit_actor"` · `audit_events` (`target_id = $1` et `actor_id IS DISTINCT FROM $1`) : occurred_at, action, success, details, `transform="audit_target"` · `audit_events` (`kind='message' AND action='bulk_delete'` et `details->'messages'` contenant l'auteur) : occurred_at, channel_name, details, `transform="bulk_delete"` · `site_requests` (`user_id`) : occurred_at, method, path, route, query, status, duration_ms, ip, user_agent, `transform="site_request"` · `admin_logs` (`actor_id`) : action_type, created_at |
| journaux (clé `actions_equipe`, une source par colonne : **quoi et quand, jamais sur qui**) | `warn.moderator_id`, `ad_requests.decided_by`, `suggestions.decided_by`, `gallery_items.approved_by`, `wafi_events.created_by`, `role_rules.created_by`, `bot_settings.updated_by` (key et updated_at, jamais value), `site_pages.updated_by` (slug), `site_permissions.granted_by` (permission), `channel_templates.applied_by` (template), `live_sources.created_by` et `updated_by` (platform, display_name) |

`EXCLUDED_TABLES` (« catalogue » ou « réglage, sans donnée de membre ») : achievements, ad_config, article_tags, automod_config, bot_heartbeats, bump_reminder_state, command_permissions, command_status, community_event_config, grades, guild_stats_snapshots, live_announced, moderation_reports, push_state, quest_templates, schema_migrations, shop_items, site_games, tags, ticket_panels, ticket_types, verification, voice_room_config, weekly_quests. `command_status.disabled_by_name` est un nom, pas un identifiant : table exclue, le dire dans la raison.

`user.email` et `emailVerified` : ignorées (valeur technique `…@discord.invalid` depuis la migration 062).

**Colonnes qui contiennent un pseudo** (`wafi_ledger.actor`, `automod_cases.decided_by`, `appeals.decided_by`, `member_checks.decided_by`, `voice_rental_bans.banned_by`) : impossibles à rattacher à un compte. Pas de source `actions_equipe` ; ces actions figurent dans le journal (`audit_events`, par identifiant, 365 jours). Raison à écrire dans `IGNORED_COLUMNS` pour les colonnes non lues. Toutes les autres colonnes « qui a fait » du tableau sont des `BIGINT`.

- [ ] **Step 1 : écrire `tests/test_rgpd_schema.py`** (ignoré sans `HERMES_TEST_DB=1` ; fixture qui appelle `database.init_pool()` / `close_pool()`) :

```python
async def test_toutes_les_colonnes_sont_classees(pool):
    assert registry.unclassified(await live_columns()) == []

async def test_chaque_requete_s_execute(pool):
    for source in registry.SOURCES:
        await database.fetch(source.sql, 1)

def test_aucun_secret_dans_les_sources():
    for s in registry.SOURCES:
        for column in s.columns:
            assert (s.table, column) not in registry.FORBIDDEN

def test_cles_uniques():
    keys = [(s.file, s.key) for s in registry.SOURCES if s.key != "actions_equipe"]
    assert len(keys) == len(set(keys))
```

Les deux derniers tournent toujours (sans base). `live_columns()` lit `information_schema.columns` du schéma `public`.

- [ ] **Step 2 : lancer sur la base jetable.** Attendu : échec, `rgpd` introuvable.
- [ ] **Step 3 : écrire `registry.py`** selon le tableau. Les `columns` doivent correspondre exactement à ce que lit le `sql`.
- [ ] **Step 4 : relancer.** Attendu : 4 tests PASS.
- [ ] **Step 5 : CI.** `ci/test-export.sh` (POSIX sh) : installe `postgresql-client`, attend la base, applique `db/init.sql` puis `MIGRATE_ALLOW_REPLAY=1 sh db/migrate.sh`, puis `cd web-api && pip install -q -r requirements.txt -r requirements-dev.txt && HERMES_TEST_DB=1 PG_HOST=db PG_USER="$PGUSER" PG_PASSWORD="$PGPASSWORD" PG_DB="$PGDATABASE" python -m pytest -q -p no:cacheprovider tests/test_rgpd_schema.py`. Job `db:export` : `extends: .python`, stage `test`, mêmes `services` et `variables` que `db:schema`.
- [ ] **Step 6 : `cd web-api && pytest` (suite entière, vert) puis commit** `feat(rgpd): liste des données exportées et garde-fou sur le schéma`.

---

### Task 2 : retirer les tiers (`mask.py`)

**Files:** Create `web-api/rgpd/mask.py`, `web-api/tests/test_rgpd_mask.py`.

**Interfaces (Produces):**

```python
@dataclass(frozen=True)
class Others:
    me: int
    names: frozenset[str]     # username et nickname des autres (user_voice_data), en minuscules ; sans ceux de `me`

TRANSFORMS: dict[str, Callable[[dict, Others], list[dict]]]
# clés : "audit_actor", "audit_target", "bulk_delete", "site_request", "event_transcript"
# chaque filtre reçoit une ligne (JSON déjà décodé) et rend 0 à n lignes
def designates_other(details: object, others: Others) -> bool
```

Règles :
- **Un « identifiant tiers » est tout nombre de 17 à 20 chiffres différent de `me`**, connu ou non (on perd des options de salon ou de rôle : accepté).
- `designates_other` : vrai si une valeur de `details["options"]` ou un élément de `details["choix"]` est entier `nom (identifiant tiers)` ou un identifiant tiers, ou est entier un nom de `names` ; ou si `details["custom_id"]` contient un identifiant tiers. `details["champs"]` et tout texte libre ne sont jamais examinés ni modifiés.
- Menus : `details["choix"]` ne contient que des noms affichés (souvent absents de `user_voice_data`), et les menus de choix de membre (`ticket_manager.AddMemberView`, `voice_room_handlers.MemberPick`) ont un `custom_id` aléatoire. `choix` est donc **retiré**, sauf si `custom_id` ∈ `SAFE_MENUS = {"ticket_panel_select"}` (ajouter un menu seulement après avoir vérifié qu'il ne liste jamais de membres).
- `audit_actor` : `details` gardés seulement si `kind` ∈ {command, interaction, message, voice, member}, `target_id` absent ou égal à `me`, et pas `designates_other` ; toujours retirer `deleted_by`, `deleted_by_name`, `inviter_id`, `inviter_name`, `invite_code`. `target_id` n'apparaît jamais en sortie.
- `audit_target` : sortie = date, action, résultat, `motif` = `details["reason"]` s'il existe. Rien d'autre.
- `bulk_delete` : une ligne par élément de `details["messages"]` dont `author_id == me` (entier), sans les champs d'auteur.
- `event_transcript` : une ligne par entrée dont `author_id == str(me)` : titre de l'événement, `at`, `content`, `attachments`.
- `site_request` : dans `path` et `query`, un identifiant tiers devient `[membre]` ; une valeur de paramètre entière présente dans `names` aussi.

- [ ] **Step 1 : écrire les tests** (`others = Others(me=1111111111111111111, names=frozenset({"bob", "pizza"}))`) :

```python
def test_warn_d_autrui_sans_detail():
    row = {"kind": "command", "action": "/warn", "target_id": None,
           "details": {"options": {"user": "bob (2222222222222222222)", "reason": "insultes"}}}
    [out] = TRANSFORMS["audit_actor"](row, others)
    assert "details" not in out and "target_id" not in out

def test_changement_de_pseudo_d_autrui_sans_detail():  # kind member, target_id = autre
    ...assert "details" not in out

def test_confession_et_formulaire_intacts():
    # options {"message": "j'aime la pizza avec bob"} et champs {"Membre concerné": "bob"} : sortis tels quels

def test_menu_sans_choix():           # custom_id aléatoire, choix ["Nom Affiché"] -> pas de clé "choix"
def test_menu_du_panneau():           # custom_id "ticket_panel_select" : choix conservé
def test_identifiant_inconnu():       # option "x (3333333333333333333)" absente de la base -> pas de details

def test_message_supprime_sans_deleted_by():
    # details {"content": "x", "deleted_by": "Mod"} -> {"content": "x"}

def test_arrivee_sans_inviteur_ni_code():

def test_cible_ne_garde_que_le_motif():
    # details {"reason": "spam", "duration_minutes": 5, "nom": "Mod"} -> motif "spam", aucune autre clé de details

def test_suppression_groupee_ne_garde_que_les_siens():
def test_transcription_ne_garde_que_les_siens():      # author_id en chaîne
def test_chemin_masque():
    # "/admin/users/2222222222222222222" -> "/admin/users/[membre]"
def test_details_nuls_ou_inattendus():                # None, "texte", [] : pas d'exception
```

Écrire chaque test avec ses assertions complètes, selon les règles ci-dessus.

- [ ] **Step 2 : `pytest tests/test_rgpd_mask.py`**, attendu : échec à l'import.
- [ ] **Step 3 : implémenter `mask.py`** (fonctions pures, aucun accès base).
- [ ] **Step 4 : tests verts.**
- [ ] **Step 5 : commit** `feat(rgpd): retirer les tiers des journaux et transcriptions`.

---

### Task 3 : assembler l'archive (`export.py`, script)

**Files:** Create `web-api/rgpd/export.py`, `web-api/rgpd/lisezmoi.py`, `web-api/rgpd/__main__.py`, `web-api/tests/test_rgpd_export.py` ; Modify `web-api/tests/test_rgpd_schema.py`.

**Interfaces:**
- Consumes: `registry.SOURCES`, `mask.Others`, `mask.TRANSFORMS`.
- Produces: `async def build_export(discord_id: int, now: datetime) -> bytes` ; `def archive_name(now: datetime) -> str` (date `Europe/Paris`).

Comportement :
- Les sources s'exécutent via `database.fetch`, l'une après l'autre. Aucune exception rattrapée.
- JSON : `ensure_ascii=False`, indenté ; `datetime`/`date` en ISO ; `Decimal` en nombre ; tout entier de valeur absolue > 2**53 en chaîne ; les `json_columns` décodées (valeur illisible : laissée en chaîne). `actions_equipe` concatène ses sources, chaque ligne portant `quoi` et `quand`.
- Fichiers : `LISEZ-MOI.txt`, les sept `.json` (toujours présents, même vides), et `tickets/ticket-{id}.html` pour chaque ticket à transcription ; la clé `transcript` est remplacée par `transcription: "tickets/ticket-{id}.html"`.
- Chaque HTML est préfixé par exactement :
  `<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">`
- Compression `ZIP_DEFLATED` dans `asyncio.to_thread`.
- `__main__.py` : `python -m rgpd <identifiant>` écrit l'archive sur la sortie standard (init et fermeture du pool, `load_dotenv`) ; `python -m rgpd --check` affiche `registry.unclassified` de la base courante et sort en 1 s'il n'est pas vide.

`lisezmoi.py` contient `TEXT`, à copier tel quel :

```
Tes données SaucisseLand, au {date}.

Contenu
- compte.json : connexion au site, sessions, anniversaire, notifications, ancienneté.
- activite.json : messages, vocal, XP, séries, succès, quêtes, commandes.
- boutique.json : solde, mouvements, achats, mises, locations.
- moderation.json : avertissements, automod, vérifications, contestations.
- tickets.json et tickets/ : tes tickets, tes réponses et leurs transcriptions.
- contributions.json : ce que tu as publié ou fait (commentaires, événements, suggestions...).
- journaux.json : journal Discord et du site, requêtes au site, actions comme membre de l'équipe
  (certaines décisions ne figurent que dans le journal, conservé 365 jours).

Ce qui n'y est pas
- Les données des autres personnes : leur nom est retiré ou remplacé par « l'équipe ».
- Les jetons et secrets de connexion.
- Ce qui n'existe que sur Discord : tes messages, le salon des transcriptions, le journal des
  confessions, les salons de l'équipe. Discord propose son propre export (Paramètres, Données et
  confidentialité).
- Tes messages dans les tickets d'autres membres.
- Les fichiers eux-mêmes (images) : seuls leur nom et leur adresse figurent.
- Les copies de sauvegarde, conservées environ six mois.

Une question, une rectification, un effacement : contact@saucisse-land.fr
```

- [ ] **Step 1 : tests** avec `fake_db` (`tests/conftest.py`) :

```python
async def test_membre_sans_donnee(fake_db):
    names = zipfile.ZipFile(io.BytesIO(await build_export(1, NOW))).namelist()
    assert sorted(names) == ["LISEZ-MOI.txt", "activite.json", "boutique.json", "compte.json",
                             "contributions.json", "journaux.json", "moderation.json", "tickets.json"]

async def test_transcription_isolee(fake_db):     # un ticket id 7 : "tickets/ticket-7.html" commence par le préfixe CSP
async def test_identifiants_en_chaines(fake_db):  # 2**60 sort en chaîne
async def test_requete_en_echec(fake_db):         # une règle qui lève RuntimeError : build_export lève
def test_nom_a_la_date_de_paris():                # 2026-12-07T23:30Z -> "mes-donnees-2026-12-08.zip"
```

- [ ] **Step 2 : ajouter au test sur base réelle** `test_secrets_et_tiers_absents` : insérer un membre (`user`, `account`, `session`, `user_voice_data`, `user_sessions`, `push_subscriptions` avec des jetons `SECRET-…`), un second membre `TIERS-pseudo`, un `warn` du second sur le premier, une recommandation reçue ; appeler `build_export` ; assurer qu'aucun fichier ne contient `SECRET-`, `TIERS-pseudo` ni l'identifiant du second, et que le motif du warn y figure. Ajouter `test_actions_de_l_equipe_retrouvees` : un membre de l'équipe avec une ligne au format réel pour chaque source `actions_equipe` (`warn.moderator_id`, `ad_requests.decided_by`, … ; identifiant entier) ; chaque `quoi` attendu ressort. Une requête qui s'exécute sans jamais rien trouver ne doit pas passer. Nettoyer ensuite.
- [ ] **Step 3 : lancer, constater l'échec ; implémenter ; tests verts** (avec et sans base).
- [ ] **Step 4 : `python -m rgpd --check` sur la base jetable** : sortie vide, code 0.
- [ ] **Step 5 : commit** `feat(rgpd): fabriquer l'archive des données d'un membre`.

---

### Task 4 : la route

**Files:** Create `web-api/routes/me_export.py`, `web-api/tests/test_rgpd_route.py` ; Modify `web-api/main.py` (import et `include_router`).

**Interfaces:**
- Consumes: `build_export`, `archive_name`, `get_current_user`.
- Produces: `GET /me/export` → 200 `application/zip`, `Content-Disposition: attachment; filename="…"`, `Cache-Control: no-store` ; 401 sans session ; 429 `"Limite de 3 exports par 24 h atteinte."` ; 409 `"Un export est déjà en préparation."` ; 504 `"La préparation a pris trop de temps."` au-delà de 60 s (`asyncio.wait_for`).

Compteur en mémoire par `sub` (horodatages des exports **réussis** sur 24 h glissantes) et ensemble des `sub` en cours, libéré dans un `finally`. Exposer `reset_limits()` pour les tests. Aucun paramètre d'identité.

- [ ] **Step 1 : tests** (`build_export` remplacé par `monkeypatch`) : 401 sans session ; en-têtes et corps ; l'identifiant passé est celui de la session même avec `?user_id=999` ; 4e appel → 429 ; un échec ne compte pas ; deux appels simultanés → 409 ; dépassement → 504 et le suivant n'est pas bloqué en 409.
- [ ] **Step 2 : échec constaté ; implémenter ; `pytest` entier vert.**
- [ ] **Step 3 : commit** `feat(rgpd): route GET /me/export`.

---

### Task 5 : le bouton

**Files:** Create `web/src/components/account/data-export.tsx`, `web/src/components/account/__tests__/data-export.test.tsx` ; Modify `web/src/app/[locale]/profil/page.tsx` (après `BirthdaySettings`, même enveloppe), `web/src/lib/api/forward.ts`, `web/src/lib/api/__tests__/forward.test.ts`. Lire `birthday-settings.tsx` pour les composants et les rôles ARIA.

**Interfaces:** `export function DataExport()` ; `proxyTimeoutFor(null, "me/export", "GET") === GAMES_TIMEOUT_MS`.

Textes exacts :
- titre « Mes données » ;
- « Reçois une copie de tes données dans un fichier ZIP. Si tu n’arrives pas à te connecter, la demande se fait par e-mail à contact@saucisse-land.fr. » ;
- bouton « Télécharger mes données », pendant l'attente « Préparation… » (désactivé) ;
- lien « Mentions légales » vers `/mentions-legales` ;
- succès (`role="status"`) « Fichier téléchargé. » ;
- 429 (`role="alert"`) « Limite de 3 exports par jour atteinte, réessaie demain. » ; 409 « Un export est déjà en préparation. » ; autre « Préparation impossible, réessaie plus tard. »

Appel : `fetch("/api/proxy/me/export")`, puis `blob()` et lien `download` portant le nom lu dans `Content-Disposition`, `URL.revokeObjectURL` ensuite. Jamais de navigation vers l'adresse (une erreur afficherait du JSON brut).

- [ ] **Step 1 : tests** (fetch simulé) : succès (un clic sur un lien `download="mes-donnees-2026-12-08.zip"`), 429, 500, réseau coupé, bouton désactivé pendant l'attente ; délai du proxy.
- [ ] **Step 2 : échec constaté ; implémenter ; `npm test && npm run lint` verts.**
- [ ] **Step 3 : commit** `feat(rgpd): bouton « Télécharger mes données » sur le profil`.

---

### Task 6 : documentation

**Files:** Modify `docs/ops/mentions-legales.md` (section « Vos droits »), `docs/ops/registre-traitements.md` (section « Demandes de droits »), `CLAUDE.md` (nouvelle section « Export RGPD »).

- [ ] **Step 1 :** mentions légales : ajouter après la première phrase de « Vos droits » : « Pour la copie, le bouton « Télécharger mes données » de votre [profil](/profil) la fournit tout de suite. Si vous n'arrivez pas à vous connecter, la demande se fait par e-mail à [contact@saucisse-land.fr](mailto:contact@saucisse-land.fr). » Ajuster la phrase suivante pour que l'e-mail ou le ticket ne concerne que les autres droits.
- [ ] **Step 2 :** registre, procédure « accès sans connexion » : 1) demande reçue par e-mail ; 2) faire confirmer par message privé depuis le compte Discord concerné (à défaut, preuve raisonnable au cas par cas) ; 3) `docker compose exec -T web-api python -m rgpd <identifiant> > export.zip` ; 4) envoyer en réponse puis supprimer le fichier ; 5) noter la demande.
- [ ] **Step 3 :** `CLAUDE.md` : emplacement, route, et la règle « toute nouvelle table ou colonne se classe dans `web-api/rgpd/registry.py` (job `db:export`) ; au déploiement, `python -m rgpd --check` ».
- [ ] **Step 4 : commit** `docs(rgpd): export des données et procédure de demande`.

---

## Après les tâches (avec le propriétaire)

Relecture (`relecteur` : web et web-api, plus un pour la CI), puis, avec son accord : fusion, déploiement, `python -m rgpd --check` sur la production (tables héritées possibles), un export réel d'un compte ordinaire et d'un compte de l'équipe relus fichier par fichier, republication de `/mentions-legales`.
