# Salon vocal personnel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un membre loue à la semaine un salon vocal à lui en WafiPièces, avec contrôles encadrés, rappels et journal des messages.

**Architecture:** Article de boutique `voice_room` + tables dédiées ; seules des fonctions SQL débitent. Le bot crée et gère les salons ; web-api lit la base et relaie les actions au bot.

**Tech Stack:** PostgreSQL (plpgsql), discord.py, FastAPI, Next.js 16, pytest, vitest.

**Spec:** `docs/superpowers/specs/2026-12-04-salon-vocal-personnel-design.md`

## Global Constraints

- 50 pièces par semaine, 1 semaine minimum ; échéance ≤ maintenant + 28 jours ; 10 locations simultanées par défaut ; un salon par membre.
- Aucun débit sans un clic ; aucun débit hors fonctions SQL ; web-api ne débite jamais.
- Locataire et invités : au plus `view_channel` et `connect` en permissions propres. Jamais `speak`, `send_messages`, ni aucune permission de gestion.
- Rappels à 48 h, 24 h, 2 h. Journal effacé 90 jours après la fin.
- Async partout ; commandes éventuelles avec `@command_enabled()` ; tout texte Discord échappé sur le site.
- Migration `041_voice_rooms.sql`, idempotente, reportée dans `db/init.sql`.

## Review Focus

1. Locataire ou invité qui reçoit le rôle `mute` : ses permissions propres sur le salon sont retirées (Task 3).
2. Verrouiller quand un autre rôle (ex. `Membre`) autorise la connexion : le salon est réellement fermé (Task 3).
3. `/acheter` ou `wafi_buy` sur l'article `voice_room` : jamais de débit sans salon (Tasks 1 et 2).
4. Double clic sur Renouveler (MP + site) : jamais au-delà de 28 jours (Task 1).
5. Bot arrêté au moment de l'échéance ou d'un rappel : un seul rappel envoyé, salon supprimé au redémarrage (Task 4).

---

### Task 1: Migration et fonctions SQL

**Files:** Create `db/migrations/041_voice_rooms.sql`, `ci/test-voice-rooms.sql` · Modify `db/init.sql`, `ci/db-schema.sh`

**Interfaces — Produces:**
- `voice_rentals(id SERIAL, user_id BIGINT, item_id INT, paid INT, channel_id BIGINT, control_message_id BIGINT, status 'pending'|'active'|'ended', end_reason TEXT, expires_at TIMESTAMPTZ, abandoned BOOL, reminded_48 BOOL, reminded_24 BOOL, reminded_2 BOOL, created_at, ended_at)` ; index unique `(user_id) WHERE status <> 'ended'`.
- `voice_rental_bans(user_id BIGINT PK, banned_by TEXT, created_at)` ; `voice_room_config(id BOOL PK DEFAULT TRUE CHECK (id), category_id BIGINT, max_active INT NOT NULL DEFAULT 10)`.
- `voice_rental_messages(message_id BIGINT PK, rental_id INT REFERENCES voice_rentals, author_id BIGINT, author_name TEXT, original_content TEXT, content TEXT, attachments JSONB, created_at, edited_at, deleted_at)`.
- `voice_rent(p_user BIGINT, p_item INT, p_weeks INT) → (status, rental_id, new_balance)` : `rented|invalid|unavailable|banned|owned|full|funds`.
- `voice_renew(p_user BIGINT, p_rental INT, p_weeks INT) → (status, new_balance, new_expires_at)` : `renewed|invalid|not_found|banned|unavailable|too_far|funds`.
- `voice_refund(p_rental INT) → BOOL` : seulement une location `pending`, la termine et rend `paid`.
- Article : `shop_items.kind = 'voice_room'` (contrainte élargie, index unique partiel sur ce kind), semé à 50 pièces, `duration_days = 7`.

- [ ] **Step 1: Écrire `ci/test-voice-rooms.sql`** (blocs `DO` + `ASSERT`, comme `ci/test-wafi.sql`), cas : location 1 semaine débite 50 et `expires_at` ≈ +7 j ; seconde location → `owned` sans débit ; `p_weeks` 0 ou 5 → `invalid` ; renouvellement ajoute 7 j à l'échéance existante ; à +28 j → `too_far` sans débit ; `max_active = 1` → `full` ; interdit → `banned` (location et renouvellement) ; article désactivé → `unavailable` ; portefeuille infini : `rented`, `paid = 0` ; `voice_refund` deux fois ne rend qu'une ; `wafi_buy` sur l'article → `unavailable` sans débit ; registre = solde.
- [ ] **Step 2: Lancer** `ci/db-schema.sh` sur une base jetable → échec (fonction absente).
- [ ] **Step 3: Écrire la migration.** `voice_rent` prend `pg_advisory_xact_lock` avant de compter les locations non terminées, puis verrouille le portefeuille ; `voice_renew` verrouille la ligne de location (`FOR UPDATE`), accepte `expires_at + p_weeks*7 j <= NOW() + 28 j`, réarme les trois rappels et remet `abandoned = FALSE`. Registre : kinds `purchase` / `refund`. Redéfinir `wafi_buy` (version de 037) avec le refus de `voice_room`.
- [ ] **Step 4: Relancer** → succès ; appliquer la migration deux fois → pas d'erreur.
- [ ] **Step 5: Commit** `feat(salons): schéma et fonctions de location`

### Task 2: Location côté bot

**Files:** Create `bot/utils/voice_rooms.py`, `bot/tests/test_voice_rooms.py` · Modify `bot/utils/shop.py` (`buy`), `bot/cogs/system/shop.py` (`REFUSALS`)

**Interfaces — Consumes:** Task 1. **Produces:**
- `async rent(guild, user_id: int, weeks: int = 1) -> dict` : statuts SQL + `not_member`, `muted`, `no_category`, `failed`.
- `async renew(guild, user_id: int, weeks: int = 1) -> dict` ; `async abandon(user_id: int) -> dict` (`abandoned|not_found`).
- `async current(user_id: int)` → ligne non terminée ou `None`.
- `async end(guild, rental_id: int, reason: str) -> bool` : supprime le salon puis marque `ended` ; reste active si Discord refuse.
- `async repair_pending(guild)` : `pending` de plus de 2 min → création, sinon `voice_refund`.
- `async is_muted(member) -> bool` : rôle mute configuré ou cas automod ouvert.

- [ ] **Step 1: Tests** (fausses `Db`/guild comme `test_shop.py`) : `test_no_category_refused_without_debit`, `test_muted_refused_without_debit`, `test_create_failure_refunds` (→ `failed`), `test_rent_success_activates`, `test_end_keeps_active_when_discord_refuses`, `test_end_when_channel_already_gone`, `test_shop_buy_voice_room_goes_through_rent` (aucun appel `wafi_buy`), `test_renew_allowed_when_muted`.
- [ ] **Step 2:** `cd bot && pytest tests/test_voice_rooms.py` → FAIL.
- [ ] **Step 3: Implémenter.** Contrôles avant tout débit ; salon « Salon de <pseudo> » créé dans la catégorie avec la base de Task 3 (`base_overwrites`) ; même logique que `shop._grant` (ne pas rembourser si le salon existe malgré l'erreur). `shop.buy` délègue à `rent` pour `kind == "voice_room"`. Ajouter les refus en français.
- [ ] **Step 4:** tests → PASS. **Step 5: Commit** `feat(salons): location et remboursement`

### Task 3: Permissions et contrôles du salon

**Files:** Create `bot/utils/voice_room_perms.py`, `bot/cogs/system/voice_rooms.py`, `bot/tests/test_voice_room_controls.py`

**Interfaces — Consumes:** `voice_rooms.current/renew/is_muted`, `automod_actions.is_staff`. **Produces:**
- `base_overwrites(guild, category) -> dict` : celles de la catégorie + bot et rôles du staff (ceux que `is_staff` reconnaît) en voir/connecter, + rôle mute `send_messages=False, speak=False`.
- `async lock(channel, renter)`, `async unlock(channel)`, `async invite(channel, member)`, `async block(channel, member)`, `async unblock(channel, member)`, `async expel(channel, member)`.
- `async send_controls(channel, rental_id)` : message persistant (`DynamicItem`, `custom_id` `salon:<rental_id>:<action>`, comme `gambling.JoinButton`).

- [ ] **Step 1: Tests :**
  - `test_lock_denies_every_non_staff_role_that_allows_connect` (rôle `Membre` autorisé → refusé ; staff inchangé ; locataire voir/connecter) ;
  - `test_unlock_restores_category_base_and_keeps_blocks` ;
  - `test_member_overwrites_only_view_and_connect` ;
  - `test_block_and_expel_refuse_staff_and_bots` ;
  - `test_invite_refuses_muted_member` ;
  - `test_buttons_refuse_non_renter` ;
  - `test_muted_renter_refused_except_renew_abandon` ;
  - `test_gaining_mute_role_removes_member_overwrites` ;
  - `test_rename_rejects_blocked_word_mention_and_third_rename_in_10_min`.
- [ ] **Step 2:** FAIL. **Step 3: Implémenter.** Boutons : Renommer (modale, 1 à 80 caractères, `automod_rules.check_message` avec la config + refus des `@`), Places (0 à 99), Verrouiller/Ouvrir, Inviter, Expulser, Bloquer/Débloquer (`UserSelect` éphémère). Les permissions propres du locataire n'existent que salon verrouillé. `on_member_update` : rôle mute gagné → retirer ses overwrites autorisants sur les salons loués. Le message annonce : « Les messages écrits ici sont conservés et lisibles par le staff. » Vérifier dans la documentation Discord la limite de renommage ; garder 2 par 10 min par défaut.
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(salons): contrôles encadrés du locataire`

### Task 4: Rappels, échéance, départs

**Files:** Modify `bot/utils/voice_rooms.py`, `bot/cogs/system/voice_rooms.py` · Create `bot/tests/test_voice_room_expiry.py`

**Interfaces — Produces:** `async tick(bot, guild)` (rappels, échéances, `repair_pending`, purge) ; boutons MP `DynamicItem` `salondm:<rental_id>:renew|abandon`.

- [ ] **Step 1: Tests :** `test_each_reminder_sent_once` ; `test_late_tick_sends_only_closest_and_marks_others` (1 h restante → seul le 2 h) ; `test_closed_dm_still_writes_site_notification` ; `test_abandoned_gets_no_reminder` ; `test_due_rental_ends` ; `test_member_leave_ends_without_refund` ; `test_manual_channel_delete_marks_ended` ; `test_dm_button_of_ended_rental_refused`.
- [ ] **Step 2:** FAIL. **Step 3: Implémenter.** Boucle de 5 min, seulement si `guild.chunked`. Notification : `user_notifications`, `type = 'voice_room'`, `related_id` = location (la clé étrangère vise `user_voice_data` : synchroniser le membre avant). Listeners `on_member_remove`, `on_guild_channel_delete`.
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(salons): rappels et échéance`

### Task 5: Journal des messages

**Files:** Create `bot/utils/voice_room_log.py`, `bot/tests/test_voice_room_log.py` · Modify `bot/cogs/system/voice_rooms.py`

**Interfaces — Produces:** `async record(message)`, `async record_edit(message_id, content)`, `async record_delete(message_ids)`, `async purge()`.

- [ ] **Step 1: Tests :** message d'un salon loué enregistré, pas d'un autre salon ; messages de bots ignorés ; modification : `original_content` inchangé, `content` mis à jour ; suppression : `deleted_at`, contenu conservé ; suppression en masse ; pièces jointes `[{name,url}]` ; `purge` efface seulement `ended_at < NOW() - INTERVAL '90 days'`.
- [ ] **Step 2:** FAIL. **Step 3:** événements bruts (`on_raw_message_edit/delete/bulk_delete`), comme `message_logs.py` ; ignorer une édition sans `content`.
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(salons): journal des messages`

### Task 6: API interne et web-api

**Files:** Modify `bot/api.py` · Create `web-api/routes/voice_rooms.py`, `web-api/tests/test_voice_rooms_routes.py`, `bot/tests/test_api_voice_rooms.py` · Modify `web-api/main.py`, `web-api/routes/shop.py` (`ItemIn` accepte `voice_room`, force `duration_days = 7`, une seule fois : 409 ; `_REFUSALS`)

**Interfaces — Produces:**
- Bot (jeton interne) : `POST /voice-rooms/renew|abandon` `{user_id}`, `POST /voice-rooms/{id}/end`.
- web-api `/voice-rooms` : `GET /mine` ; `POST /renew` (5/min), `POST /abandon` ; `GET /admin` et `GET /admin/{id}/messages` (`moderation.view`) ; `PUT /admin/config`, `POST /admin/{id}/end`, `PUT|DELETE /admin/bans/{user_id}` (`settings.manage`). La location passe par `POST /shop/buy`. Identifiants Discord en chaînes.

- [ ] **Step 1: Tests :** 401 sans session ; identité prise de la session (un `user_id` envoyé est ignoré) ; 403 sans droit sur chaque route admin ; bot injoignable → 502 ; refus du bot traduits (`too_far` 409, `banned` 403, `funds` 409) ; messages servis en JSON avec `Cache-Control: private, no-store`.
- [ ] **Step 2:** FAIL. **Step 3:** suivre `routes/shop.py`. Le journal est renvoyé en JSON (React échappe), pas en HTML : écart assumé avec la spec, même garantie.
- [ ] **Step 4:** `cd web-api && pytest` et `cd bot && pytest` → PASS. **Step 5: Commit** `feat(salons): API`

### Task 7: Site

**Files:** Create `web/src/components/shop/voice-room-panel.tsx`, `voice-room-admin.tsx`, `__tests__/voice-room.test.tsx` · Modify `boutique/page.tsx`, `admin/boutique/page.tsx`, `shop-view.tsx`, `shop-admin.tsx`, `lib/api/{client,server,types}.ts`

- [ ] **Step 1: Tests :** panneau affiche l'échéance, Renouveler (avec confirmation) et Abandonner ; erreur de l'API affichée ; sans location, rien ; admin : liste, Terminer et Interdire avec confirmation, journal avec contenu d'origine si modifié, mention « supprimé » et « les liens Discord peuvent avoir expiré » ; liens non `https` non cliquables.
- [ ] **Step 2:** FAIL. **Step 3:** lire `node_modules/next/dist/docs/` au besoin ; reprendre `Panel`/`Button` ; vérifier à 375 px.
- [ ] **Step 4:** `cd web && npm test && npm run lint` → PASS. **Step 5: Commit** `feat(salons): boutique et administration`

### Task 8: Documentation et vérification

**Files:** Modify `CLAUDE.md` (section WafiPiece : 10 lignes), `web/src/content/commands.ts` si une commande est ajoutée

- [ ] **Step 1:** Les trois suites de tests et `ci/db-schema.sh` → PASS.
- [ ] **Step 2:** Relecture de la branche (code sensible : argent, permissions) avec `model: sonnet` ou plus.
- [ ] **Step 3: Commit** `docs(salons): conventions`
- [ ] **Step 4: Essai réel** après déploiement (avec l'accord de l'utilisateur), en salon staff : louer, chaque bouton avec un second compte, lien de rappel (en avançant `expires_at` en base), journal, suppression.
