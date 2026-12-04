# Rôles à louer et Super-Membre — plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** vendre ⭐ Super-Membre malgré son salon, prévenir avant la fin d'un rôle loué, et permettre au staff de rendre un rôle loué définitif.

**Architecture:** tout dans le bot (`utils/shop.py`, `cogs/system/shop.py`) et une migration. Le site appelle déjà `role_problem` via le bot : rien à changer côté web.

**Spec:** `docs/superpowers/specs/2026-12-04-roles-temporaires-design.md`

## Global Constraints
- Super-Membre `1336395680209698997` : 10 000 pièces ; rôle décoratif : 5 000 ; durée 30 jours (réglages d'articles, pas de code).
- Pour un rôle listé, seul le refus « voir le salon » est levé.
- Les détenteurs actuels de Super-Membre ne sont jamais touchés. Aucun lien entre argent réel et WafiPièces.

## Review Focus
- Membre sans MP ouverts : le rappel est noté comme fait, la boucle continue.
- Achat prolongé (lot de tombola) après un rappel : un nouveau rappel pour la nouvelle échéance.
- Durée de 2 jours ou moins : aucun rappel.
- `/role-definitif` sur un membre sans rôle loué actif : message clair, rien ne change.
- Rôle rendu définitif : `expire_due` ne le retire jamais.

### Task 1 : exception « ouvre un salon »
**Files:** Modify `bot/utils/shop.py` ; Test `bot/tests/test_roles_loues.py` (nouveau).
**Produces:** `CHANNEL_ROLE_IDS: frozenset[int] = frozenset({1336395680209698997})`.
- [ ] Tests sur `role_problem` (guild factice, `db_manager.fetchval` renvoyant None) : rôle listé avec `view_channel` autorisé dans un salon → `None` ; même rôle non listé → « Ce rôle ouvre un salon ou y donne des pouvoirs. » ; rôle listé avec `manage_messages` en droit de salon → refusé ; rôle listé avec un pouvoir serveur → refusé.
- [ ] `pytest tests/test_roles_loues.py` : le premier échoue.
- [ ] Dans la boucle des salons, ignorer `allow.view_channel` seulement si `role_id in CHANNEL_ROLE_IDS`.
- [ ] Tests verts, commit `feat(boutique): Super-Membre vendable malgré son salon`.

### Task 2 : rappel 48 h avant la fin
**Files:** Create `db/migrations/046_rappel_role.sql` ; Modify `db/init.sql` (table `shop_purchases`), `bot/utils/shop.py`, `bot/cogs/system/shop.py:62`.
**Produces:** colonne `shop_purchases.reminded_for TIMESTAMPTZ` ; `async def remind_expiring(guild) -> None`.
- [ ] Tests : un MP par ligne rendue, contenant le nom du rôle et l'échéance (`discord.utils.format_dt`) ; MP refusé (`discord.HTTPException`) → pas d'exception, la ligne suivante est traitée ; membre parti → ignoré.
- [ ] Vérifier l'échec.
- [ ] Migration : `ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS reminded_for TIMESTAMPTZ;`
- [ ] Réservation en une instruction, avant l'envoi :
```sql
UPDATE shop_purchases SET reminded_for = expires_at
WHERE kind = 'role' AND status = 'active' AND granted
  AND expires_at > NOW() AND expires_at <= NOW() + INTERVAL '48 hours'
  AND expires_at - created_at > INTERVAL '48 hours'
  AND reminded_for IS DISTINCT FROM expires_at
RETURNING user_id, name, expires_at
```
Texte : `⏳ Ton rôle « {name} » se termine {format_dt(expires_at, 'R')}. Tu pourras le racheter à la /boutique après l’échéance.`
- [ ] Appeler `remind_expiring` dans `expire_loop` après `expire_due`.
- [ ] La requête et la condition de durée sont vérifiées sur une base jetable (`ci/db-schema.sh`, `ci/test-wafi.sql` : ajouter les cas 48 h, déjà rappelé, échéance prolongée, durée de 2 jours).
- [ ] Tests verts, commit `feat(boutique): rappel avant la fin d'un rôle loué`.

### Task 3 : `/role-definitif`
**Files:** Modify `bot/utils/shop.py`, `bot/cogs/system/shop.py`, `CLAUDE.md` (section WafiPiece).
**Produces:** `async def make_permanent(user_id: int) -> list[str]` (noms des rôles rendus définitifs).
- [ ] Tests : `make_permanent` rend les noms ; commande : liste vide → « Aucun rôle loué en cours pour {membre}. », sinon « ✅ Définitif pour {membre} : {noms}. Les pièces ne sont pas rendues. »
- [ ] Vérifier l'échec.
- [ ] `UPDATE shop_purchases SET expires_at = NULL WHERE user_id = $1 AND kind = 'role' AND status = 'active' AND expires_at > NOW() RETURNING name`
- [ ] Commande `role-definitif(membre: discord.Member)`, mêmes décorateurs que `pieces` (`command_enabled`, `administration_only`), réponse différée éphémère, `AllowedMentions.none()`.
- [ ] `cd bot && pytest` entier vert, commit `feat(boutique): rôle loué rendu définitif par le staff`.

### Mise en ligne (après relecture et accord)
- [ ] Créer sur Discord, sans permission ni salon : 🌭 Saucisse Dorée, 👑 Baron de la Merguez, 🎩 Duc de la Chipolata, 🥓 Marquis du Saucisson, 🔥 Seigneur du Barbecue, 🌶️ Comtesse du Chorizo (sous le rôle Hermes).
- [ ] Sauvegarde, `db/migrate.sh`, `docker compose up -d --build`.
- [ ] Ajouter les 9 articles sur `/admin/boutique` : Super-Membre, Princesse, le prince et les 6 nouveaux.
