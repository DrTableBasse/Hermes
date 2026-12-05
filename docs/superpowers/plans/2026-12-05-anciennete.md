# Ancienneté — plan d'implémentation (livraison 1 du chantier 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** enregistrer en base la date d'arrivée de chaque membre (jamais écrasée), en tirer des
rôles automatiques d'ancienneté (1, 2, 3, 5 ans), féliciter les paliers franchis et afficher
« Membre depuis … » sur le profil du site et dans `/stats`.

**Architecture:** une table `member_tenure` remplie par un nouveau cog (`on_member_join` +
parcours au démarrage et chaque nuit) ; une condition `seniority_years` ajoutée au moteur de
règles de rôles (bot, web-api, site) ; une table `tenure_milestones` qui garantit une seule
félicitation par membre et par palier, avec un premier passage silencieux.

**Tech Stack:** discord.py, asyncpg, PostgreSQL, FastAPI, Next.js 16 / React 19, vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-evenements-anniversaires-anciennete-design.md`
(sections « Livraison 1 » et « Précisions après relecture »).

## Global Constraints

- Référence : `member.joined_at` de Discord (dernière arrivée) au premier enregistrement ; ensuite la date **ne bouge plus** (`INSERT … ON CONFLICT DO NOTHING`, jamais d'`UPDATE`).
- Bots Discord ignorés partout.
- Paliers annoncés : **1, 2, 3 et 5 ans**. Années pleines calculées sur le **jour de Paris** (`Europe/Paris`).
- Paliers déjà franchis au premier passage : **enregistrés sans annonce**.
- Félicitations dans le salon du réglage `achievements_channel` (« Salon des succès »), **aucun ping** (`discord.AllowedMentions.none()`). Sans salon réglé : palier enregistré, pas de message.
- Async uniquement ; l'API interne partage la boucle du bot.
- Migration `db/migrations/049_member_tenure.sql`, idempotente, reflétée dans `db/init.sql`.
- Forme d'affichage harmonisée bot/site : « Membre depuis le 12/03/2022 (2 ans) » ; « 1 an » au singulier ; « moins d'un an » sous un an.

## Review Focus

1. Membre parti puis revenu : sa ligne `member_tenure` garde l'ancienne date (pas de mise à jour au retour). → test dans la tâche 4.
2. Bot redémarré plusieurs fois le même jour : aucune félicitation en double. → test dans la tâche 4.
3. Premier déploiement avec des membres de 3 ans : rôles attribuables, zéro message envoyé. → test dans la tâche 4.
4. Arrivée un 29 février : l'anniversaire d'ancienneté tombe le 1er mars les années non bissextiles (années pleines). → test dans la tâche 2.
5. Membre sans ligne `member_tenure` (rare : entre l'arrivée et le parcours) : condition à 0 an, profil sans « Membre depuis » plutôt qu'une erreur. → tests dans les tâches 3 et 5.

---

### Task 1: Migration 049

**Files:**
- Create: `db/migrations/049_member_tenure.sql`
- Modify: `db/init.sql` (en fin de fichier, même contenu)
- Test: `bot/tests/test_tenure_migration.py`

**Interfaces:**
- Produces: tables `member_tenure (user_id BIGINT PRIMARY KEY, joined_at TIMESTAMPTZ NOT NULL, source TEXT NOT NULL CHECK (source IN ('discord_backfill','join_event')), recorded_at TIMESTAMPTZ NOT NULL DEFAULT now())` et `tenure_milestones (user_id BIGINT NOT NULL, years SMALLINT NOT NULL CHECK (years > 0), recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(), announced BOOLEAN NOT NULL, PRIMARY KEY (user_id, years))`. Commentaire SQL en tête : « effaçable sur demande (RGPD) : DELETE FROM member_tenure / tenure_milestones WHERE user_id = … ».

- [ ] **Step 1: test** `test_migration_049_idempotent_and_in_init` : le fichier existe, ne contient que des `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`, et `db/init.sql` contient `CREATE TABLE IF NOT EXISTS member_tenure` et `CREATE TABLE IF NOT EXISTS tenure_milestones` (s'inspirer de `bot/tests/test_ticket_migration.py`).
- [ ] **Step 2:** `cd bot && pytest tests/test_tenure_migration.py -v` → FAIL.
- [ ] **Step 3:** écrire la migration et le bloc d'`init.sql`.
- [ ] **Step 4:** `cd bot && pytest tests/test_tenure_migration.py -v` → PASS ; si Docker est disponible, `sh ci/db-schema.sh` → OK.
- [ ] **Step 5:** commit `feat(anciennete): migration 049 member_tenure et tenure_milestones`.

### Task 2: Calculs purs

**Files:**
- Create: `bot/utils/tenure.py`
- Test: `bot/tests/test_tenure.py`

**Interfaces:**
- Produces:
  - `MILESTONES: tuple[int, ...] = (1, 2, 3, 5)`
  - `paris_today() -> date`
  - `full_years(joined_at: datetime, today: date) -> int` — années pleines entre la date de Paris de `joined_at` et `today` ; jamais négatif.
  - `reached_milestones(years: int) -> list[int]` — paliers de `MILESTONES` ≤ `years`, croissants.
  - `tenure_label(years: int) -> str` — `"moins d'un an"` / `"1 an"` / `"N ans"`.
  - `member_since_text(joined_at: datetime, today: date) -> str` — `"Membre depuis le 12/03/2022 (2 ans)"`.

- [ ] **Step 1: tests**
  - `full_years(datetime(2022,3,12,10,tzinfo=UTC), date(2024,3,11)) == 1` ; `…date(2024,3,12) == 2`.
  - Bascule de jour à Paris : `datetime(2022,3,11,23,30,tzinfo=UTC)` (= 12/03 à Paris) → `full_years(…, date(2023,3,12)) == 1`.
  - 29 février : `full_years(datetime(2020,2,29,12,tzinfo=UTC), date(2021,2,28)) == 0` et `date(2021,3,1) == 1`.
  - Futur : `full_years(datetime(2030,1,1,tzinfo=UTC), date(2026,1,1)) == 0`.
  - `reached_milestones(0) == []`, `reached_milestones(4) == [1,2,3]`, `reached_milestones(9) == [1,2,3,5]`.
  - `tenure_label(0) == "moins d'un an"`, `(1) == "1 an"`, `(2) == "2 ans"`.
  - `member_since_text(datetime(2022,3,12,10,tzinfo=UTC), date(2024,6,1)) == "Membre depuis le 12/03/2022 (2 ans)"`.
- [ ] **Step 2:** `cd bot && pytest tests/test_tenure.py -v` → FAIL.
- [ ] **Step 3:** implémenter (zoneinfo `Europe/Paris`).
- [ ] **Step 4:** → PASS.
- [ ] **Step 5:** commit `feat(anciennete): calculs d'années pleines et libellés`.

### Task 3: Condition `seniority_years` dans le moteur de rôles (bot, web-api, site)

**Files:**
- Modify: `bot/utils/role_rules.py` (`CONDITIONS`, `MemberStats.seniority_years: int = 0`)
- Modify: `bot/cogs/system/role_engine.py` (`STATS_SQL` : `LEFT JOIN member_tenure t ON t.user_id = u.id`, colonne `t.joined_at` ; `_stats_from_row` : `seniority_years = full_years(row["joined_at"], paris_today()) if row["joined_at"] else 0`)
- Modify: `web-api/routes/roles.py:28` (liste des conditions)
- Modify: `web/src/lib/role-rules.ts` (entrée `{ key: "seniority_years", label: "Ancienneté (années)" }`, texte `Ancienneté ≥ ${v} an(s)` : « 1 an », « N ans »)
- Modify: `web/src/lib/api/types.ts:1184` (union `RoleRuleCondition`)
- Test: `bot/tests/test_role_rules.py`, `bot/tests/test_role_engine.py`, test web-api des règles (fichier existant qui couvre `_validate_condition`), `web/src/lib/__tests__/` (test existant de `role-rules`, sinon le créer)

**Interfaces:**
- Consumes: `full_years`, `paris_today` (tâche 2).
- Produces: condition `seniority_years`, valeur entière d'années (validation web-api existante : entier ≥ 0).

- [ ] **Step 1: tests**
  - `test_conditions_closed_list` : ajouter `"seniority_years"`.
  - `test_matches_numeric_conditions_threshold` : cas `("seniority_years", "2", {"seniority_years": 2}, {"seniority_years": 1})`.
  - Groupe exclusif : règles 1/2/3/5 ans même `exclusive_group="anciennete"`, membre à 4 ans possédant le rôle 2 ans → ajoute le rôle 3 ans, retire le rôle 2 ans.
  - role_engine : `_stats_from_row` avec `joined_at=None` → `seniority_years == 0`.
  - web-api : création d'une règle `seniority_years` valeur `"1"` acceptée, `"1.5"` refusée (422).
  - web : `conditionText({condition_type:"seniority_years", condition_value:"1"})` → `"Ancienneté ≥ 1 an"`, valeur `"3"` → `"Ancienneté ≥ 3 ans"`.
- [ ] **Step 2:** lancer les trois suites ciblées → FAIL.
- [ ] **Step 3:** implémenter.
- [ ] **Step 4:** `cd bot && pytest tests/test_role_rules.py tests/test_role_engine.py -v`, `cd web-api && pytest -k roles -v`, `cd web && npx vitest run src/lib && npm run lint` → PASS.
- [ ] **Step 5:** commit `feat(anciennete): condition de règle de rôle seniority_years`.

### Task 4: Cog d'ancienneté (enregistrement, paliers, félicitations)

**Files:**
- Create: `bot/cogs/system/tenure.py`
- Modify: liste de chargement des cogs si elle est explicite (`bot/main.py`), sinon rien
- Test: `bot/tests/test_tenure_cog.py` (fausse base et faux Discord, comme `test_bump_rule.py` / `test_role_engine.py`)

**Interfaces:**
- Consumes: tâche 1 (tables), tâche 2 (`full_years`, `reached_milestones`, `tenure_label`, `paris_today`), `settings.get('achievements_channel')`, cog `RoleEngine.evaluate_member(member)`.
- Produces (méthodes du cog `Tenure`, testées directement) :
  - `async record_join(member: discord.Member) -> None` — `INSERT … ('join_event') ON CONFLICT DO NOTHING` ; ignore les bots.
  - `async backfill(guild: discord.Guild) -> int` — insère en un ordre SQL (tableaux `unnest`) les membres non-bots absents, `source='discord_backfill'`, date `member.joined_at` (membres sans `joined_at` ignorés) ; renvoie le nombre inséré.
  - `async process_milestones(guild: discord.Guild) -> list[tuple[int, int]]` — pour chaque membre présent ayant une ligne, insère ses paliers atteints dans `tenure_milestones` (`ON CONFLICT DO NOTHING RETURNING user_id, years`) ; **premier passage** (marqueur `bot_settings` clé `tenure_milestones_seeded`, posé dans la même transaction que les insertions) : `announced = FALSE`, aucun message ; ensuite `announced = TRUE` et pour chaque palier nouveau, un message dans le salon des succès puis `evaluate_member`. Si un membre franchit plusieurs paliers d'un coup, un seul message (le plus haut). Renvoie les couples nouvellement insérés.
  - Boucle `tasks.loop(time=time(0, 5, tzinfo=ZoneInfo("Europe/Paris")))` + un passage après `wait_until_ready` : `backfill` puis `process_milestones`. Erreurs journalisées, jamais propagées.
- Message (copie fixée) : `🎉 **{display_name}** fête ses **{tenure_label(years)}** sur SaucisseLand !`, `allowed_mentions=discord.AllowedMentions.none()`.

- [ ] **Step 1: tests**
  - `test_record_join_never_overwrites` : ligne existante 2021 ; `record_join` d'un membre revenu (`joined_at` 2026) → la date stockée reste 2021.
  - `test_record_join_ignores_bots`.
  - `test_backfill_inserts_missing_only` : 3 membres dont 1 déjà en base, 1 bot → renvoie 1.
  - `test_first_pass_is_silent` : membre à 3 ans, pas de marqueur → 3 lignes `announced=False`, aucun `send`, marqueur posé.
  - `test_later_pass_announces_once` : marqueur posé, membre qui vient d'avoir 2 ans (palier 1 déjà présent) → un `send` contenant « 2 ans », `allowed_mentions` sans ping, `evaluate_member` appelé ; second appel le même jour → aucun `send`.
  - `test_no_channel_records_without_message` : salon non réglé → palier inséré, aucun `send`, pas d'exception.
- [ ] **Step 2:** `cd bot && pytest tests/test_tenure_cog.py -v` → FAIL.
- [ ] **Step 3:** implémenter le cog.
- [ ] **Step 4:** → PASS ; puis `cd bot && pytest -q` (suite complète, sortie filtrée sur le résumé) → vert.
- [ ] **Step 5:** commit `feat(anciennete): enregistrement des arrivées et félicitations de palier`.

### Task 5: Affichage « Membre depuis » (`/stats`, profil du site)

**Files:**
- Modify: `bot/cogs/gamification/stats.py:125` (pied de l'embed : `member_since_text` à partir de `member_tenure`, repli sur `target.joined_at` si pas de ligne)
- Modify: `web-api/routes/users.py` route `/{user_id}/public` (lecture `SELECT joined_at FROM member_tenure WHERE user_id = $1` dans le `gather`, champ `stats.member_since: str | null` ISO)
- Modify: `web/src/lib/api/types.ts` (`PublicUserStats.stats.member_since: string | null`)
- Modify: `web/src/lib/format.ts` (`formatMemberSince(iso: string, now: Date): string` → même texte que `member_since_text`, années pleines en heure de Paris)
- Modify: `web/src/app/[locale]/u/[userId]/page.tsx` (ligne sous le grade, absente si `member_since` est `null`)
- Test: `bot/tests/test_harmonie.py` ou test de `stats.py`, test web-api de la route publique, `web/src/lib/__tests__/format.test.ts`, `web/src/app/[locale]/u/[userId]/__tests__/page.test.tsx`

**Interfaces:**
- Consumes: `member_since_text` (tâche 2), table `member_tenure` (tâche 1).

- [ ] **Step 1: tests**
  - web-api : profil avec ligne `member_tenure` → `stats.member_since` ISO ; sans ligne → `null`.
  - web : `formatMemberSince("2022-03-12T10:00:00Z", new Date("2024-06-01T12:00:00Z")) === "Membre depuis le 12/03/2022 (2 ans)"` ; `"2026-01-01T10:00:00Z"` au 2026-06-01 → `"… (moins d'un an)"`.
  - page profil : texte affiché quand `member_since` est présent, absent quand `null`.
  - bot : pied de `/stats` = `member_since_text(...)` quand la ligne existe.
- [ ] **Step 2:** lancer les suites ciblées → FAIL.
- [ ] **Step 3:** implémenter.
- [ ] **Step 4:** `cd bot && pytest -q`, `cd web-api && pytest -q`, `cd web && npm test && npm run lint` → vert. Vérifier la page profil en grand écran et à 320 px (aucun débordement).
- [ ] **Step 5:** commit `feat(anciennete): « Membre depuis » sur le profil et dans /stats`.

### Task 6: Documentation et déploiement

**Files:**
- Modify: `CLAUDE.md` (section « Ancienneté » : table, règle « jamais écrasée », premier passage silencieux, salon des succès, effacement RGPD par `DELETE`, condition `seniority_years`)

- [ ] **Step 1:** écrire la section (8 lignes au plus).
- [ ] **Step 2:** commit `docs(anciennete): section CLAUDE.md`.
- [ ] **Step 3 (avec le propriétaire, après relecture et fusion) :** sauvegarde (`~/hermes-avant-049.sql.gz`), `git pull`, `PSQL=… sh db/migrate.sh`, `docker compose up -d --build`. Vérifier en base que `member_tenure` contient ≈ le nombre de membres et que `tenure_milestones` est rempli avec `announced = false` et aucun message posté.
- [ ] **Step 4 (avec accord explicite) :** créer les rôles « 🥉 1 an », « 🥈 2 ans », « 🥇 3 ans », « 💎 5 ans » sous le rôle du bot ; sur la page des règles de rôles du site, 4 règles `seniority_years` 1/2/3/5, groupe exclusif `anciennete`, réconciliation activée ; aperçu, puis « Appliquer ».
