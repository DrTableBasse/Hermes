# Anniversaires (chantier 4, livraison 2) Implementation Plan

**Goal:** chaque anniversaire déclaré est fêté une fois par an (annonce, rôle 24 h, 100 WafiPiece, notification).

**Architecture:** la base porte les règles (fonctions SQL `birthday_set`, `birthday_gift`), le bot fête (cog + `utils/birthdays.py`), le site laisse le membre saisir sa date (web-api écrit via `birthday_set`).

**Spec:** `docs/superpowers/specs/2026-12-05-evenements-anniversaires-anciennete-design.md`, section « Livraison 2 ».

## Global Constraints
- Jour et mois seulement, jamais l'année. Heures et jours : Europe/Paris (`utils.tenure.PARIS`).
- 100 WafiPiece, hors plafonds, une fois par année civile et par membre ; portefeuille infini : aucune pièce créée.
- Seule mention autorisée : le membre fêté (`allowed_mentions` limité à lui). Tout autre message sans mention.
- Date modifiable une fois tous les 30 jours. Saisie du jour même : pas fêtée cette année. 29/02 fêté le 28/02 les années non bissextiles.
- Absent du serveur le jour J : ni annoncé ni payé. Rattrapage le même jour seulement.
- Sans salon réglé : pas d'annonce, rôle et pièces quand même.
- Async partout ; migration idempotente reflétée dans `db/init.sql` ; textes en français ; toute commande a `@command_enabled()`.

## Review Focus
- Deux passages simultanés (09:00, 10 min, redémarrage) : un seul versement, une seule annonce.
- Membre sans ligne `user_voice_data` : la notification est ignorée sans faire échouer le reste.
- Rôle supprimé, au-dessus du bot ou doté de pouvoirs : pièces et annonce quand même, rôle sauté.
- Date impossible (31/04, 30/02, mois 13) refusée partout avec un message clair.
- Discord refuse l'annonce : réessai le même jour, sans repayer.

### Task 1 : migration 050
**Files:** Create `db/migrations/050_birthdays.sql`, `ci/test-birthdays.sql` ; Modify `db/init.sql` (même contenu, à la fin), `ci/db-schema.sh` (ajouter `psql -q -v ON_ERROR_STOP=1 -f ci/test-birthdays.sql` après les autres tests).
**Produces:**
- `birthdays(user_id BIGINT PK, day SMALLINT NOT NULL, month SMALLINT NOT NULL, set_at TIMESTAMPTZ DEFAULT now(), updated_at TIMESTAMPTZ DEFAULT now())`, CHECK date valide (29/02 permis).
- `birthday_payouts(user_id BIGINT, year SMALLINT, amount INTEGER NOT NULL, paid_at TIMESTAMPTZ DEFAULT now(), role_id BIGINT, role_until TIMESTAMPTZ, role_removed BOOLEAN NOT NULL DEFAULT FALSE, announced BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(user_id, year))`.
- `birthday_set(p_user BIGINT, p_day INT, p_month INT) RETURNS TABLE(status TEXT, next_change TIMESTAMPTZ)` : `invalid` ; `unchanged` (même date, rien n'est touché) ; `too_soon` (updated_at < 30 jours) ; `ok`. Concurrence : `INSERT … ON CONFLICT DO NOTHING` puis `SELECT … FOR UPDATE`.
- `birthday_gift(p_user BIGINT, p_year INT, p_amount INT DEFAULT 100) RETURNS TABLE(status TEXT, amount INTEGER)` : insère la ligne `ON CONFLICT DO NOTHING` ; `already` si elle existait ; sinon, dans la même transaction, crédite `wallets` et écrit `wafi_ledger` (kind `birthday`, reason `Anniversaire <année>`) sauf `wallets.infinite` (amount 0) ; `paid`.
- [ ] Test SQL (`DO $$ … ASSERT`, dans une transaction annulée, modèle `ci/test-voice-rooms.sql`) : 31/04 → invalid ; 29/02 → ok ; même date → unchanged ; autre date → too_soon ; après `updated_at - 31 jours` → ok ; gift → 100 et solde 100 ; second gift même année → already, solde 100 ; année suivante → 200 ; infini → amount 0, solde inchangé ; gift de 100 non limité après 300 pièces `earn` dans la semaine.
- [ ] Vérifier avec un Postgres jetable : `docker run` d'une image postgres (même version majeure que `compose.yml`), appliquer `init.sql`, la migration deux fois, le test. Commit.

### Task 2 : réglages
**Files:** Modify `bot/utils/settings_registry.py` et `web-api/settings_registry.py` (identiques) ; tests existants.
**Produces:** `birthday_channel` (« Salon des anniversaires », G_CHANNELS, kind `channel`, SANS `channel_name`), `birthday_role` (« Rôle d'anniversaire », G_ROLES, kind `role`). Vérifier que la page `/admin/reglages` les affiche sans autre changement. Un salon vide = pas d'annonce ; ne pas utiliser `settings.configured_channel` (il exige `channel_name`) mais `guild.get_channel(int(settings.get("birthday_channel")))`.

### Task 3 : bot
**Files:** Create `bot/utils/birthdays.py`, `bot/cogs/system/birthdays.py`, `bot/tests/test_birthdays.py`.
**Produces (`utils/birthdays.py`):**
- `celebrated_on(day: int, month: int, today: date) -> bool` (29/02 → 28/02 hors bissextile).
- `parse_status_message(status: str, next_change: datetime | None) -> str` (texte FR partagé par les commandes).
- `async def run_day(guild, now: datetime) -> None` : rien avant 09:00 Paris ; sélectionne `birthdays` dont la date tombe aujourd'hui et `(updated_at AT TIME ZONE 'Europe/Paris')::date < aujourd'hui` ; ignore absents et bots ; `birthday_gift` ; si `paid` : rôle puis notification (`user_notifications` type `birthday`, `INSERT … SELECT … WHERE EXISTS (SELECT 1 FROM user_voice_data …)`) ; puis annonce toutes les lignes de l'année du jour avec `announced = FALSE` (membre fêté aujourd'hui) si un salon est réglé, et marque `announced` après envoi. Le montant 0 n'annonce pas de pièces.
- `async def remove_expired_roles(guild) -> None` : lignes `role_until <= now() AND NOT role_removed` ; retire le rôle (membre parti ou rôle disparu : marquer quand même) ; échec HTTP : réessai plus tard.
- Rôle : réglage `birthday_role` ; absent ou supprimé → créer « 🎂 Anniversaire » (sans permission) et enregistrer le réglage comme `settings.ensure_channel` le fait ; refuser un rôle ayant un droit de `utils.shop.POWERS`, managé ou ≥ rôle du bot. `role_id`/`role_until = now+24h` écrits AVANT/avec l'attribution pour que le retrait survive à un redémarrage. Si le membre avait déjà le rôle, ne rien changer à la règle : retiré à l'échéance.
**Cog:** groupe `/anniversaire` : `definir jour:int mois:int` (Range 1-31 / 1-12), `retirer`, `voir` ; réponses éphémères, `@command_enabled()` sur chacune. Boucles `tasks.loop(time=time(9,0,tzinfo=PARIS))` et `tasks.loop(minutes=10)` (rattrapage + retraits), verrou `asyncio.Lock`, attendre `wait_until_ready` et `settings.ready`. Serveur : `GUILD_ID`, ignorer si non chunké (modèle `cogs/system/tenure.py`). `retirer` : `DELETE FROM birthdays` ; `birthday_payouts` reste.
- [ ] TDD : `celebrated_on` (29/02 en 2027 → 28/02 ; en 2028 → 29/02), rien à 08:59, `already` → ni rôle ni annonce, salon vide → rôle sans annonce, échec d'envoi → `announced` reste faux puis envoyé au passage suivant sans second `birthday_gift` payé, membre absent ignoré, rôle à pouvoirs sauté, `allowed_mentions` limité au membre. `cd bot && pytest`. Commit.

### Task 4 : web-api et site
**Files:** Create `web-api/routes/birthdays.py`, `web-api/tests/test_birthdays.py`, `web/src/components/account/birthday-settings.tsx` + test ; Modify `web-api/main.py`, `web/src/app/[locale]/profil/page.tsx`, et le proxy/typage selon les usages existants (modèle : `push-settings.tsx`).
**Produces:** `GET /birthday/me` → `{"birthday": {"day", "month", "next_change"} | null}` ; `PUT /birthday/me` body `{day: 1..31, month: 1..12}` → `{"status": "ok"|"unchanged"}`, 422 date impossible, 409 trop tôt (message avec la date de prochain changement) ; `DELETE /birthday/me` → `{"ok": true}`. Session obligatoire, identité = `user["sub"]`, écritures limitées à 5/minute. web-api appelle seulement `birthday_set` / DELETE.
**Site :** section « Anniversaire » sur `/profil` : deux listes (jour, mois), boutons « Enregistrer » et « Retirer », mention « Jour et mois seulement, jamais l'année. En l'enregistrant, tu acceptes qu'il soit annoncé sur Discord. » ; tient à 320 px ; labels associés aux champs.
- [ ] TDD des deux côtés ; `cd web-api && pytest` ; `cd web && npm test && npm run lint && npm run build`. Commit.

### Task 5 : documentation
**Files:** Modify `CLAUDE.md` : section « ## Anniversaires » (5 à 8 lignes : tables, fonctions SQL, cog, réglages, effacement RGPD). Commit.
