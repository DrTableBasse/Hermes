# Fermer un ticket depuis le site — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** fermer un ticket depuis `/tickets/[id]` avec le même effet que le bouton Discord.

**Architecture:** la fermeture quitte le cog pour `bot/utils/ticket_close.py`, appelée par Discord et par une route interne du bot ; web-api vérifie les droits et relaie ; le site ajoute un bouton avec confirmation.

**Tech Stack:** discord.py, FastAPI, Next.js 16 / vitest.

**Spec:** `docs/superpowers/specs/2026-12-07-fermer-ticket-site-design.md`

## Global Constraints
- Qui : propriétaire du ticket ou `tickets.manage` (contrôlé par web-api).
- Confirmation dans la page, jamais de boîte du navigateur.
- Journal : fermeture par le staff seulement (`ticket_staff_close`).
- Textes en français.

## Review Focus
- Deux fermetures simultanées : une seule transcription (tâche 1).
- Salon supprimé à la main : fermeture sans transcription, bouton visible même si la discussion ne charge pas (tâches 1 et 3).
- Envoi de la transcription refusé par Discord : le ticket reste ouvert et une nouvelle tentative est possible (tâche 1).
- Ticket fermé dont le salon a été purgé : la page dit « fermé », sans bouton (tâche 2).
- Publicité en attente : refus avec le message, ticket ouvert (tâches 1 et 2).

### Tâche 1 : bot
**Files:** créer `bot/utils/ticket_close.py`, `bot/tests/test_ticket_close.py` ; modifier `bot/cogs/system/ticket_manager.py`, `bot/api.py`, `bot/tests/test_ticket_activity.py`.

**Produces:**
- `ticket_close.close(guild, channel_id: int, *, closed_by: str, footer: str) -> str` : `"closed"`, `"not_open"` (inconnu, déjà fermé ou en cours), `"ad_pending"`.
- Route interne `POST /tickets/channel/{channel_id}/close`, corps `{author_id: int, author_name: str (1..80)}`, réponse `{"status": …}` ; 502 sur `discord.HTTPException`. `closed_by="<@id> (via le site)"`, `footer="Fermé par <author_name> (via le site)"`.

- [ ] Tests : fermeture normale (transcription envoyée, `status='closed'`, salon renommé `✅`, embed) ; deux appels concurrents → un `closed`, un `not_open`, un seul envoi ; `fetch_channel` lève `NotFound` → `closed`, sans transcription, `channel_deleted_at` posé ; envoi de la transcription en échec → exception, aucun UPDATE, second appel réussit ; `ads.pending_in` vrai → `ad_pending`, rien n'est écrit.
- [ ] Les voir échouer (`pytest tests/test_ticket_close.py`).
- [ ] Déplacer `_html_transcript`, `_slug` (réexporté dans le cog) et `TICKET_TRANSCRIPT_ID` dans le module ; garde `_closing: set[int]` posée avant le premier `await`. Le cog garde ses contrôles et la confirmation, puis appelle `close` et répond en éphémère si le résultat n'est pas `closed`.
- [ ] Adapter `test_ticket_activity.py` (invalidation du cache : ouverture dans le cog, fermeture dans le module). `pytest` complet vert, commit.

### Tâche 2 : web-api
**Files:** modifier `web-api/routes/tickets.py`, `web-api/routes/admin.py` (`"ticket_staff_close": "content"`), `web-api/journal_registry.py` (classe `membre`), tests `test_ticket_chat_routes.py`, `test_journal_staff_on_member.py`, `test_journal_registry.py`, `web/src/lib/audit.ts` (« fermeture d'un ticket par le staff »).

**Produces:** `POST /tickets/{ticket_id}/close` (5/minute) → `{"ok": true}` ; 409 « Ce ticket est déjà fermé. » (statut en base ou `not_open`) ; 409 « La publicité de ce ticket attend la décision du staff : « Publier » ou « Refuser » d'abord. » ; 502 « La fermeture a échoué, réessaie. »
`GET /tickets/{id}/messages` : bot sans réponse **et** ticket fermé → 200 avec `messages: []` (ouvert : 502 comme avant).

- [ ] Tests : propriétaire et staff ferment ; autre membre 403 sans appel au bot ; les trois refus ; journal `ticket_staff_close` pour le staff seul, échec journalisé ; lecture d'un ticket fermé purgé.
- [ ] Les voir échouer, implémenter, `pytest` complet vert, commit.

### Tâche 3 : site
**Files:** modifier `web/src/lib/api/client.ts`, `web/src/components/tickets/ticket-conversation.tsx` et son test.

**Produces:** `api.tickets.close(id)`.

- [ ] Tests : « Fermer le ticket » ouvre la confirmation sans appeler l'API ; « Annuler » la referme ; « Confirmer la fermeture » appelle `close(3)` puis affiche « Ce ticket est fermé » ; erreur 409 affichée en `role="alert"` ; aucun bouton sur un ticket fermé ; bouton présent quand la discussion est injoignable (502), absent sur 403/404.
- [ ] Les voir échouer, implémenter, `npm test && npm run lint` verts, commit.
- [ ] Ajouter dans `CLAUDE.md` (section discussion des tickets) deux phrases sur la fermeture depuis le site, commit.
