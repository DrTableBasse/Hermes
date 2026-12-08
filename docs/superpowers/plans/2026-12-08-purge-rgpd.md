# Purge RGPD des anciennes données — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** effacer chaque jour ce qui désigne un membre parti depuis 2 ans (sanctions : 3 ans), sans jamais toucher un membre présent.

**Architecture :** le bot pose `user_voice_data.left_at` et répond à `POST /members/present`. web-api porte les règles (`web-api/rgpd/purge_rules.py`, à côté du registre d'export) et le moteur (`web-api/rgpd/purge.py`), lancé par une boucle quotidienne de son `lifespan` et par `python -m rgpd --purge-apercu`. Les pièces passent par une fonction SQL `wafi_forget`.

**Tech stack :** PostgreSQL 15, asyncpg (`web-api/database.py`), FastAPI, discord.py, pytest (bot, web-api), job CI `db:export` (base jetable).

**Spec :** `docs/superpowers/specs/2026-12-08-purge-rgpd-design.md` (approuvée le 2026-12-08). La lire avant chaque tâche.

## Global Constraints

- Délais : étape 1 à `left_at < now() - interval '2 years'`, étape 2 à `left_at < now() - interval '3 years'`.
- Étape 2 suspendue tant que le membre est banni sur Discord.
- Jamais de purge si le bot refuse, ne répond pas, ou si `MAX(bot_heartbeats.minute)` a plus de 5 minutes.
- Une transaction par membre, qui commence par `SELECT … FROM user_voice_data WHERE user_id = $1 FOR UPDATE` et revérifie `is_member = FALSE` et `left_at`.
- `RGPD_PURGE` : `essai` (défaut, n'efface rien) | `actif` ; toute autre valeur : la boucle ne fait rien.
- Passage quotidien à 04:30 Europe/Paris.
- Rapport : `audit_events` (source `site`, kind `rgpd`, action `purge`), avec des **nombres seulement**, jamais un identifiant.
- Toute nouvelle colonne entre dans `init.sql` et `web-api/rgpd/registry.py` (sinon `db:export` échoue).
- Migration `063_rgpd_purge.sql`, idempotente, appliquée avec `db/migrate.sh`.
- Async seulement ; aucun appel bloquant dans une route du bot (même boucle que le bot).

## Review Focus

1. Le bot redémarre pendant un passage : `is_member` est faux pour tous. Le 503 de `/members/present` et le verrou par membre doivent empêcher toute purge. → test Tâche 4 `test_bot_qui_redemarre_n_efface_rien`.
2. Un membre revient entre l'aperçu des candidats et sa transaction : il est épargné. → test Tâche 4 `test_retour_pendant_le_passage`.
3. Premier passage en production avec des centaines de candidats : une erreur sur un membre n'arrête pas les autres et ne laisse pas de membre à moitié purgé. → test Tâche 4 `test_une_erreur_n_arrete_pas_les_autres`.
4. Un fichier de galerie déjà absent du disque : la purge continue. → test Tâche 4 `test_fichier_de_galerie_absent`.
5. Un orphelin qui n'a qu'un compte BetterAuth (`user`) : il est purgé d'après la date de sa dernière session. → test Tâche 4 `test_orphelin_compte_du_site_seul`.

---

### Task 1 : migration 063 (date de départ, clés, `wafi_forget`)

**Files :**
- Create : `db/migrations/063_rgpd_purge.sql`
- Modify : `db/init.sql`, `web-api/rgpd/registry.py`
- Test : `ci/test-rgpd-purge.sql` (ajouté à `ci/db-schema.sh` après les autres `ci/test-*.sql`), `web-api/tests/test_rgpd_schema.py` (existant, doit rester vert)

**Interfaces :**
- Produces : colonnes `user_voice_data.left_at TIMESTAMPTZ`, `user_voice_data.purged_at TIMESTAMPTZ` ; fonction `wafi_forget(p_user BIGINT) RETURNS TEXT` (`'ok'`, `'open_stake'` ou `'pending_ad'`) ; clés étrangères vers `user_voice_data` en `CASCADE` (données du membre) ou `SET NULL` (contenu d'autrui : `articles.author_id`, `media.uploaded_by`, et toute autre de cette nature trouvée en lisant le schéma).

- [ ] **Step 1 : écrire `ci/test-rgpd-purge.sql`.** Il crée un membre avec un portefeuille, 3 lignes `wafi_ledger`, une mise sur un événement clos, une mise sur un événement ouvert, un `birthday_payouts`, et un `wafi_events` gagné. Il vérifie : `wafi_forget` renvoie `'open_stake'` et ne change rien ; après clôture de l'événement, `'ok'`, plus aucune ligne `wallets` / `wafi_ledger` / `wafi_stakes` / `birthday_payouts` du membre, et `winner_id` à NULL. Avec une `ad_requests` à l'état `pending`, il renvoie `'pending_ad'`. Il vérifie aussi que `DELETE FROM user_voice_data` sur un membre qui a un `warn`, des `user_message_stats` et un article réussit, que l'article reste avec `author_id` NULL et que le `warn` disparaît.
- [ ] **Step 2 : le lancer sur une base reconstruite (init.sql + migrations).** Échec attendu : colonne ou fonction absente.
- [ ] **Step 3 : écrire la migration**, la refléter dans `init.sql`, et classer les colonnes dans `registry.py` : `left_at` exportée sous `parti_le` dans la source `profil_discord`, `purged_at` en `technique`. Les colonnes à anonymiser deviennent nullables (au moins `articles.author_id`, `gallery_items.approved_by`, `warn.moderator_id`). `wafi_forget` est en `SECURITY INVOKER` et verrouille le portefeuille (`FOR UPDATE`).
- [ ] **Step 4 : relancer `ci/test-rgpd-purge.sql`, `ci/test-wafi.sql` et `ci/test-export.sh`.** Attendu : tout passe.
- [ ] **Step 5 : commit** `feat(rgpd): date de départ, clés étrangères et wafi_forget (migration 063)`

### Task 2 : bot, date de départ et `/members/present`

**Files :**
- Modify : `bot/utils/database.py` (`sync_member`, `mark_left`), `bot/main.py` (synchronisation de démarrage, vers la ligne 120), `bot/api.py`
- Test : `bot/tests/test_left_at.py`, `bot/tests/test_api_members_present.py`

**Interfaces :**
- Consumes : colonnes de la Tâche 1.
- Produces : `POST /members/present` (jeton `BOT_API_TOKEN`), corps `{"ids": list[int]}` (500 au plus), réponse `{"present": list[int], "banned": list[int]}` ; 503 si `guild.chunked` est faux ou si la liste des bans ne peut être lue.

- [ ] **Step 1 : tests.**
  - `test_mark_left_pose_left_at` : la requête de `mark_left` contient `left_at = NOW()`.
  - `test_sync_member_efface_left_at_et_purged_at` : la requête de `sync_member` remet les deux à NULL.
  - `test_left_at_pose_apres_synchro_reussie` : après la synchronisation de démarrage, une requête `UPDATE user_voice_data SET left_at = COALESCE(last_seen, updated_at, NOW()) WHERE is_member = FALSE AND left_at IS NULL` est jouée.
  - `test_left_at_pas_pose_si_synchro_echoue` : `guild.chunk` lève une exception → cette requête n'est pas jouée.
  - `test_present_repond_membres_et_bannis` : guilde avec les membres 1 et 2, banni 3 ; `{"ids":[1,3,4]}` → `{"present":[1],"banned":[3]}`.
  - `test_present_503_si_cache_incomplet` : `guild.chunked = False` → 503.
  - `test_present_503_si_bans_illisibles` : `guild.bans()` lève `discord.Forbidden` → 503.
  - `test_present_refuse_sans_jeton` → 401 (comme les autres routes).
- [ ] **Step 2 : `cd bot && pytest tests/test_left_at.py tests/test_api_members_present.py`.** Échec attendu.
- [ ] **Step 3 : implémenter.** Lire les bans une fois par appel (`[entry.user.id async for entry in guild.bans(limit=None)]`) ; déterminer la présence avec `guild.get_member`, sans appel réseau par identifiant.
- [ ] **Step 4 : relancer ces tests, puis `cd bot && pytest`.** Attendu : vert.
- [ ] **Step 5 : commit** `feat(rgpd): le bot note la date de départ et dit qui est présent`

### Task 3 : règles de purge et garde-fou de couverture

**Files :**
- Create : `web-api/rgpd/purge_rules.py`
- Test : `web-api/tests/test_rgpd_purge_rules.py` (unitaire), ajout d'un cas `@live` dans `web-api/tests/test_rgpd_schema.py`

**Interfaces :**
- Produces :
  - `Kind = Literal["delete", "anonymize", "staff", "name", "sanction", "custom"]`
  - `PURGE: dict[str, dict[str, str]]` : table → {colonne qui désigne un membre : kind ou `"custom:<handler>"`}. `delete` = lignes où colonne = id supprimées à l'étape 1 ; `sanction` = idem à l'étape 2 ; `anonymize` = colonne mise à NULL, à l'étape 1 ; `staff` = colonne mise à NULL dans la ligne d'un autre, à l'étape 1 ; `name` = colonne texte mise à NULL quand elle égale le pseudo connu.
  - `NO_MEMBER: dict[str, str]` : table sans colonne désignant un membre → raison.
  - `DESIGNATING = re.compile(...)` : noms de colonnes qui désignent un membre. Au moins : `user_id`, `userId`, `discordId`, suffixes `_by`, `_user_id`, préfixes `actor`, `author`, `target_`, et `winner_id`, `organizer_id`, `inviter_id`, `invitee_id`, `moderator_id`, `_name` (sauf liste blanche), `transcript`, `transcript_html`, `report`, `details`.
  - `unclassified_purge(columns: dict[str, set[str]]) -> list[str]` : tables absentes de `PURGE` et de `NO_MEMBER`, et colonnes de `PURGE` dont le nom correspond à `DESIGNATING` sans règle (format `table` / `table.colonne`, trié).
  - Handlers `custom` attendus (implémentés en Tâche 4) : `user_account` (`user` par `discordId`, puis `session`/`account` en cascade), `sanction_ticket` (tickets liés à `automod_cases.ticket_channel_id` / `appeals.ticket_channel_id` → étape 2, autres tickets du membre → étape 1), `member_check` (`kicked` → étape 2, sinon étape 1), `event_report` (retirer l'id et le pseudo des listes de `community_events.report`), `gallery` (ligne + fichier dans `/app/media`), `wallet` (appelle `wafi_forget`).
  - Exclus par conception (spec, non-objectifs) : `audit_events`, `site_requests`, `voice_rental_messages`, `community_events.transcript` reçoivent la règle `"custom:own_retention"`, qui ne fait rien.
- Consumes : rien.

- [ ] **Step 1 : tests unitaires.**
  - `test_table_inconnue_signalee` : `unclassified_purge({"nouvelle": {"id"}}) == ["nouvelle"]`.
  - `test_colonne_designante_sans_regle` : `{"warn": {"user_id", "moderator_id", "reviewer_id"}}` → `["warn.reviewer_id"]`.
  - `test_colonne_neutre_ignoree` : `{"warn": {"reason"}}` → `[]`.
  - `test_kinds_valides` : toute valeur de `PURGE` est un `Kind` ou commence par `custom:` avec un handler connu.
  - `test_registre_et_purge_coherents` : toute table lue par `registry.SOURCES` figure dans `PURGE`.
- [ ] **Step 2 : cas live** `test_toutes_les_colonnes_ont_une_regle_de_purge(pool)` : `assert purge_rules.unclassified_purge(await live_columns()) == []`.
- [ ] **Step 3 : `cd web-api && pytest tests/test_rgpd_purge_rules.py`.** Échec attendu.
- [ ] **Step 4 : remplir `PURGE` et `NO_MEMBER`** en lisant le schéma reconstruit (`init.sql` + migrations) et la table du § 4 de la spec. `command_status.disabled_by_name` reçoit `name`.
- [ ] **Step 5 : relancer les tests unitaires, puis `ci/test-export.sh` (cas live).** Attendu : vert.
- [ ] **Step 6 : commit** `feat(rgpd): règles de purge pour chaque table, garde-fou de couverture`

### Task 4 : moteur de purge

**Files :**
- Create : `web-api/rgpd/purge.py`
- Test : `web-api/tests/test_rgpd_purge.py` (unitaire, `fake_db` et bot simulé), `web-api/tests/test_rgpd_purge_live.py` (`@live`, ajouté au pytest de `ci/test-export.sh`)

**Interfaces :**
- Consumes : `purge_rules.PURGE`, `bot_client.bot_post`, `database` (pool, `acquire`/transaction comme dans le reste de web-api), `/members/present`.
- Produces :
  - `@dataclass Candidate(user_id: int, username: str | None, left_at: datetime, stage: Literal[1, 2], orphan: bool)`
  - `@dataclass Report(stage1: int, stage2: int, skipped: list[tuple[int, str]], rows: dict[str, int], aborted: str | None)`
  - `async def candidates(now: datetime) -> list[Candidate]` : membres (`is_member = FALSE`, `left_at` passé l'échéance, étape 1 si `purged_at IS NULL`, sinon étape 2 à 3 ans) et orphelins (date = plus récente trouvée dans leurs lignes, sessions du site comprises ; sans date : non candidats).
  - `async def blockers(conn, user_id: int) -> list[str]` : raisons parmi `ticket_ouvert`, `publicite_en_attente`, `mise_ouverte`, `location_en_cours`, `cas_ouvert`, `contestation_ouverte`, `evenement_a_venir`.
  - `async def purge_member(conn, c: Candidate, apply: bool) -> dict[str, int]` : lignes touchées par table. En `apply=False`, mêmes requêtes dans une transaction annulée à la fin.
  - `async def run_once(now: datetime, apply: bool) -> Report`

- [ ] **Step 1 : tests unitaires.**
  - `test_bot_injoignable_n_efface_rien` : `bot_post` renvoie `None` → `Report.aborted == "bot"`, aucun `DELETE`/`UPDATE` émis.
  - `test_battement_trop_vieux_n_efface_rien` : `MAX(minute)` d'il y a 6 min → `aborted == "battement"`.
  - `test_bot_qui_redemarre_n_efface_rien` : `/members/present` en 503 → `aborted == "bot"`.
  - `test_membre_present_epargne_et_left_at_remis_a_null` : l'id figure dans `present` → aucune purge, `UPDATE user_voice_data SET left_at = NULL`.
  - `test_banni_etape2_reportee` : candidat d'étape 2 dans `banned` → sauté avec la raison `banni`.
  - `test_banni_etape1_faite` : candidat d'étape 1 dans `banned` → purgé.
  - `test_retour_pendant_le_passage` : la relecture `FOR UPDATE` donne `is_member = TRUE` → aucune requête de purge pour lui.
  - `test_etat_non_final_saute` : `blockers` renvoie `["ticket_ouvert"]` → dans `skipped`, rien d'effacé.
  - `test_une_erreur_n_arrete_pas_les_autres` : la purge du 1er membre lève → sa transaction est annulée, le 2e est purgé, le 1er est dans `skipped` avec la raison `erreur`.
  - `test_essai_n_efface_rien` : `apply=False` → les comptes sont calculés, la transaction est annulée.
- [ ] **Step 2 : test live `ci`** (`test_rgpd_purge_live.py`, base jetable). On fixe `now` et on insère :
  - X parti à `now - 2 ans - 1 j`, avec au moins une ligne dans chaque table de `PURGE`, cité comme membre de l'équipe dans les lignes de Y, avec un fichier de galerie ;
  - Y présent ;
  - W parti à `now - 1 an` ;
  - B parti à `now - 2 ans - 1 j` avec un ticket ouvert ;
  - K banni, parti à `now - 3 ans - 1 j`.
  
  Le bot est simulé : `present=[Y]`, `banned=[K]`. Tests :
  - `test_etape1_ne_laisse_que_les_sanctions` : après `run_once`, un `pg_dump --data-only` de la base ne contient l'id ou le pseudo de X que dans les tables `sanction` et dans les exceptions de la liste `ALLOWED_AFTER_STAGE1`, écrite dans le test (lignes de sanction, `user_voice_data` réduite, transcription du ticket d'un autre).
  - `test_etape2_ne_laisse_rien` : à `now + 1 an`, l'id et le pseudo de X n'apparaissent plus nulle part, hors `ALLOWED_AFTER_STAGE2` (transcription du ticket d'un autre).
  - `test_aucune_cascade_imprevue` : le nombre de lignes par table ne baisse que des lignes de X ; l'article et le commentaire de X sont toujours là, auteur à NULL.
  - `test_les_autres_sont_intacts` : les lignes de Y, W, B sont inchangées, et K garde ses sanctions.
  - `test_fichier_de_galerie_absent` : le fichier est supprimé du disque avant le passage → purge faite sans erreur.
  - `test_orphelin_compte_du_site_seul` : un `user` sans `user_voice_data`, dernière session à `now - 2 ans - 1 j` → compte, sessions et account supprimés.
- [ ] **Step 3 : lancer les deux fichiers.** Échec attendu.
- [ ] **Step 4 : implémenter `purge.py`**, avec les handlers `custom` de la Tâche 3. Le chemin des médias se lit comme dans les routes qui servent la galerie. Ordre dans la transaction : `blockers`, puis `wallet`, puis les règles, puis la réduction (étape 1) ou la suppression (étape 2) de `user_voice_data`, puis `purged_at = now()` à l'étape 1. Le fichier de galerie n'est supprimé qu'après le commit.
- [ ] **Step 5 : relancer** `cd web-api && pytest tests/test_rgpd_purge.py` et `ci/test-export.sh`. Attendu : vert.
- [ ] **Step 6 : commit** `feat(rgpd): moteur de purge en deux étapes`

### Task 5 : boucle quotidienne, aperçu, rapport, alerte

**Files :**
- Modify : `web-api/main.py` (lifespan), `web-api/rgpd/__main__.py`, `.env.example`, `compose.yml` (passer `RGPD_PURGE` à web-api)
- Create : `web-api/rgpd/purge_loop.py`
- Test : `web-api/tests/test_rgpd_purge_loop.py`

**Interfaces :**
- Consumes : `purge.run_once`, `purge.candidates`, `purge.blockers`, `health_watch._emit` (comme `journal.report_failure`).
- Produces :
  - `def next_run(now: datetime) -> datetime` : prochain 04:30 Europe/Paris, strictement après `now`.
  - `async def purge_loop() -> None`
  - `async def run_and_report(now: datetime) -> Report`
  - CLI `python -m rgpd --purge-apercu` : une ligne par candidat (`id`, pseudo, date de départ, étape, total de lignes, raison du saut), puis la liste des orphelins sans date. Code de sortie 0.

- [ ] **Step 1 : tests.**
  - `test_next_run_heure_d_hiver` et `test_next_run_changement_d_heure` (veille du passage à l'heure d'été et à l'heure d'hiver) → 04:30 heure de Paris.
  - `test_mode_absent_vaut_essai` : `RGPD_PURGE` absente → `run_once(apply=False)`.
  - `test_mode_inconnu_ne_fait_rien` : `RGPD_PURGE=oui` → `run_once` non appelé.
  - `test_actif_ecrit_le_rapport_sans_identifiant` : une ligne `audit_events` kind `rgpd`, action `purge`, `details` = `{"etape1": n, "etape2": m, "sautes": k}`, sans `target_id` ; aucun identifiant de membre dans `details`.
  - `test_trois_jours_sans_bot_alerte` : trois `aborted == "bot"` d'affilée → `_emit` appelé une fois, sans ping ; un succès remet le compteur à zéro.
  - `test_apercu_cli` : `main(["--purge-apercu"])` sur des candidats simulés écrit une ligne par candidat et n'efface rien.
- [ ] **Step 2 : `cd web-api && pytest tests/test_rgpd_purge_loop.py`.** Échec attendu.
- [ ] **Step 3 : implémenter.** Ajouter la tâche à la liste du `lifespan`, qui est coupée par `HERMES_BACKGROUND_TASKS=0`. Dans `.env.example` : `RGPD_PURGE=essai`, avec un commentaire.
- [ ] **Step 4 : relancer, puis `cd web-api && pytest`.** Attendu : vert, y compris `test_journal_registry` (aucune route ajoutée).
- [ ] **Step 5 : commit** `feat(rgpd): purge quotidienne à 04:30, aperçu et rapport`

### Task 5b : lecteurs d'un auteur anonymisé (« Ancien membre »)

Ajoutée pendant l'exécution : la migration 063 rend nullables `articles.author_id`, `article_comments.user_id`, `suggestions.user_id`, `community_events.organizer_id`, `wafi_events.created_by`, `gallery_items.approved_by`, `voice_rental_bans.banned_by` et `warn.moderator_id`. Les lecteurs supposaient une valeur.

**Files :** les routes web-api, les écrans web et les vues du bot qui lisent ces colonnes (à trouver par recherche ; `JOIN user_voice_data` sur ces colonnes à passer en `LEFT JOIN`).
**Test :** un cas par lecteur modifié, avec la colonne à NULL : pas d'erreur, et l'auteur affiché est « Ancien membre » (constante unique par composant : `FORMER_MEMBER = "Ancien membre"` côté Python, `FORMER_MEMBER` dans `web/src/lib/format.ts` côté site).

- [ ] **Step 1 :** recenser les lecteurs (`grep` sur chaque colonne), écrire un test rouge par lecteur.
- [ ] **Step 2 :** corriger (LEFT JOIN, types `number | null` / `Optional[int]`, « Ancien membre »). Les droits fondés sur l'auteur (modifier ou supprimer son commentaire, organiser l'événement) refusent quand l'auteur est NULL, sauf pour le staff.
- [ ] **Step 3 :** `cd web && npm test && npm run lint`, `cd web-api && pytest`, `cd bot && pytest` : vert.
- [ ] **Step 4 : commit** `fix(rgpd): auteur anonymisé affiché « Ancien membre »`

### Task 6 : documents

**Files :**
- Modify : `docs/ops/mentions-legales.md`, `docs/ops/registre-traitements.md`, `CLAUDE.md`

- [ ] **Step 1 : mentions légales.** Remplacer la phrase « Le reste (…) est conservé tant que le service existe… » par : 2 ans après le départ du serveur, 3 ans pour les sanctions (tant que dure un ban), contenus publics anonymisés, sauvegardes jusqu'à 6 mois de plus, limites du § 8 de la spec.
- [ ] **Step 2 : registre.** Colonne « Durée appliquée » des traitements concernés.
- [ ] **Step 3 : CLAUDE.md.** Nouvelle section « Purge RGPD » (règles, `RGPD_PURGE`, aperçu, mise en service, nouvelle table = règle dans `purge_rules.py`). Corriger les règles renversées (§ 9 de la spec) dans les sections Ancienneté, Anniversaires, Modération et WafiPiece (exception `wafi_forget`).
- [ ] **Step 4 : commit** `docs(rgpd): durées de conservation et purge`

### Mise en service (après fusion, avec l'accord du propriétaire)

Déployer en `RGPD_PURGE=essai`, appliquer la migration 063 avec `db/migrate.sh`, lancer `docker compose exec -T web-api python -m rgpd --check` puis `python -m rgpd --purge-apercu`, et remettre l'aperçu au propriétaire. Passer en `actif` seulement avec son accord, puis republier `/mentions-legales`.
