# Alertes d'erreurs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chaque erreur du bot et de web-api part dans le salon d'alertes avec sa trace, et la personne concernée lit quoi faire.

**Architecture:** Un handler de journal `ERROR` dépose dans une file bornée ; une tâche asyncio de chaque service la vide, applique l'anti-bruit et envoie par le canal d'alertes existant. Le message à la personne est posé aux points d'erreur de `discord.py` et dans le client HTTP du site.

**Tech Stack:** Python 3.11, discord.py 2.7, FastAPI, uvicorn, Next.js 16 / vitest.

**Spec:** `docs/superpowers/specs/2026-12-08-alertes-erreurs-design.md`

## Global Constraints

- Message, exact : `Le bot s'est viandé, ouvre un ticket sur le salon {salon} pour contacter le staff !` ; salon par défaut `#nous-contacter`.
- Anti-bruit : première occurrence avec ping ; au plus un envoi par heure et par signature ; ping au plus une fois par 24 h et par signature ; 10 alertes par heure et par service, puis un seul message « trop d'erreurs ».
- Signature : type d'exception + dernière ligne de la pile située dans le service ; sans exception, logger + fichier:ligne. Jamais le message.
- Un refus normal (droits, cooldown, argument invalide, 4xx) n'est ni alerté ni suivi du message.
- Tout texte envoyé passe par `alert_format.redact` ; si le nettoyage échoue, pas de fichier joint.
- Les fichiers partagés bot / web-api (`alert_format.py`, `error_reports.py`) restent **identiques**.
- Asynchrone seulement ; aucune migration.
- Tests : `cd bot && python -m pytest -q`, `cd web-api && python -m pytest -q`, `cd web && npm test && npm run lint`.
- Commits sur la branche `feat/alertes-erreurs-e2e`, terminés par `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Rien n'est poussé.

## Review Focus

1. Base de données en panne : le message à la personne et l'alerte partent quand même (salon par défaut ; aucune dépendance obligatoire à la base).
2. Interaction déjà répondue, différée ou expirée : le message passe par `followup`, un échec ne produit ni exception ni nouvelle alerte.
3. L'envoi de l'alerte échoue (salon supprimé, webhook refusé) : aucune boucle d'alertes.
4. Rafale de 10 000 erreurs : la file reste bornée, rien ne bloque la boucle.
5. Bot redémarré par un déploiement pendant qu'on navigue sur le site : au plus une alerte « sans réponse » par adresse et par heure, aucune quand « bot en panne » est déjà annoncé.

---

### Task 1 : Message à la personne sur Discord

**Files:**
- Create: `bot/utils/crash_notice.py`, `bot/tests/test_crash_notice.py`
- Modify: `bot/main.py` (`on_app_command_error`, installation), les 7 `DynamicItem` (`cogs/system/ads.py`, `cogs/system/gambling.py`, `utils/community_events_views.py` ×2, `utils/suggestions_views.py`, `utils/voice_room_controls.py` ×2)

**Interfaces — Produces:**
- `async def crash_text(guild) -> str` : salon = `<#id>` de `ticket_panels` (`ORDER BY id LIMIT 1`), sinon `#nous-contacter` ; ne lève jamais.
- `async def tell(interaction) -> None` : éphémère, `followup` si `response.is_done()` ; ne lève jamais (échec en `WARNING`).
- `def guard(callback)` : décorateur de `DynamicItem.callback` ; sur exception : `logger.exception(...)` puis `tell` ; marque la fonction `__crash_guarded__ = True`.
- `def install() -> None` : remplace `discord.ui.View.on_error` et `discord.ui.Modal.on_error` (journalise en `ERROR` avec `exc_info`, puis `tell`) ; idempotent.
- `def is_crash(error: app_commands.AppCommandError) -> bool` : vrai pour `CommandInvokeError` ; **faux** pour `CheckFailure` (dont `CommandOnCooldown`, `MissingPermissions`), `CommandNotFound`, `TransformerError` (saisie invalide).

- [ ] **Step 1 : tests qui échouent** (`test_crash_notice.py`, interactions simulées par `AsyncMock`/`MagicMock`)
  - `test_text_uses_panel_channel` : `fetchrow` renvoie `{"channel_id": 42}` → `"Le bot s'est viandé, ouvre un ticket sur le salon <#42> pour contacter le staff !"`.
  - `test_text_falls_back_when_database_fails` : `fetchrow` lève → texte avec `#nous-contacter`.
  - `test_tell_uses_followup_when_already_answered` : `is_done() is True` → `followup.send(text, ephemeral=True)`, `send_message` jamais appelé.
  - `test_tell_never_raises` : `send_message` lève `discord.NotFound` → aucun enregistrement `ERROR` dans `caplog`.
  - `test_guard_logs_and_tells` : callback qui lève `RuntimeError` → un enregistrement `ERROR` avec `exc_info`, `tell` appelé une fois.
  - `test_every_dynamic_item_is_guarded` : importer tous les modules de `cogs/` et `utils/`, parcourir `discord.ui.DynamicItem.__subclasses__()` du dépôt, exiger `cls.callback.__crash_guarded__`.
  - `test_refusals_are_not_crashes` : `is_crash(CheckFailure()) is False`, `is_crash(CommandOnCooldown(...)) is False`, `is_crash(CommandInvokeError(cmd, ValueError())) is True`.
- [ ] **Step 2 :** `cd bot && python -m pytest tests/test_crash_notice.py -q` → FAIL (module absent).
- [ ] **Step 3 :** écrire `crash_notice.py`, poser `@guard` sur les 7 callbacks, appeler `install()` au chargement de `main.py`.
- [ ] **Step 4 :** `on_app_command_error` : `record_command` comme aujourd'hui ; si `is_crash(error)` → gestionnaire par défaut (qui journalise en `ERROR`) puis `tell` ; sinon `logger.warning` seulement (aujourd'hui un refus de droits est journalisé en `ERROR` : il alerterait).
- [ ] **Step 5 :** `grep -rnE "except .*:" -A4 bot/cogs bot/utils | grep -E "(send_message|followup\.send)\(" ` ; là où un `except Exception` répond un « erreur » générique à une personne, appeler `tell` (les refus métier gardent leur message). Lister dans le message de commit ce qui a été changé.
- [ ] **Step 6 :** suite du bot au vert, commit `feat(erreurs): message à la personne quand le bot plante`.

---

### Task 2 : Capture et anti-bruit (logique pure)

**Files:**
- Create: `bot/utils/error_reports.py`, `web-api/error_reports.py` (identiques), `bot/tests/test_error_reports.py`
- Modify: les deux `alert_format.py` (`KIND_STYLE` : ajouter `"crash": (0xE74C3C, True)`, `"crash_repeat": (0xE67E22, False)`, `"crash_overflow": (0xE67E22, True)` ; retirer `"errors"` et `"api_errors"` **en tâches 3 et 4**), `bot/tests/test_alert_format.py`

**Interfaces — Produces:**
- `@dataclass ErrorEvent(signature: str, summary: str, trace: str)` ; `summary` = première ligne du message, 200 caractères au plus ; `trace` = traceback formatée (message seul sans exception).
- `signature_of(record: logging.LogRecord, root: str) -> str` : `"ValueError cogs/system/ads.py:41"` ; `record.signature` (passé par `extra`) l'emporte ; pile sans fichier sous `root` (hors `site-packages`) → dernière ligne de la pile.
- `class ErrorCapture(logging.Handler)` : `__init__(root: str, maxsize: int = 100)`, `drain() -> list[ErrorEvent]` ; `collections.deque(maxlen=maxsize)` ; `emit` ne lève jamais ; ignore les loggers de l'envoi d'alerte (`utils.health_alerts`, `health_watch`, `discord_webhook`) et `discord.client` quand le message commence par `Attempting a reconnect`.
- `class ReportPolicy` : `decide(signature: str, now: float) -> Decision(kind: str | None, count: int)` ; `kind` ∈ `"crash"`, `"crash_repeat"`, `"crash_overflow"`, `None` ; `count` = occurrences depuis le dernier envoi, celle-ci comprise.
- `install(capture: ErrorCapture) -> None` : pose sur le logger racine, `uvicorn` et `uvicorn.error` ; idempotent.

- [ ] **Step 1 : tests qui échouent**
  - `test_signature_ignores_message` : deux `ValueError("id 1")` / `("id 2")` levées au même endroit → même signature.
  - `test_first_occurrence_pings` : `decide("a", 0).kind == "crash"`.
  - `test_repeats_are_grouped` : `decide("a", 10).kind is None` ; `decide("a", 3601)` → `kind == "crash_repeat"`, `count == 2`.
  - `test_ping_again_after_a_day` : après un envoi à 0, `decide("a", 86401).kind == "crash"`.
  - `test_hourly_cap` : 10 signatures différentes envoyées, la 11ᵉ → `"crash_overflow"`, la 12ᵉ → `None` ; après 3600 s, envois repris.
  - `test_queue_is_bounded` : 10 000 `emit` → `len(drain()) == 100`.
  - `test_alert_senders_are_ignored` : un `ERROR` de `utils.health_alerts` → `drain() == []`.
  - `test_files_are_identical` (modèle : le test existant sur `alerting.py`).
- [ ] **Step 2 :** FAIL. **Step 3 :** écrire le module, copier dans web-api. **Step 4 :** PASS.
- [ ] **Step 5 :** commit `feat(erreurs): capture et anti-bruit des erreurs`.

---

### Task 3 : Branchement du bot

**Files:**
- Modify: `bot/main.py`, `bot/cogs/system/health_watch.py`, `bot/utils/health_alerts.py` (retirer `ErrorCounterHandler`, `"errors"`), `bot/utils/alert_format.py` + `web-api/alert_format.py` (retirer `"errors"`), `bot/tests/test_health_alerts.py`
- Create: `bot/tests/test_error_wiring.py`

**Interfaces — Consumes:** `ErrorCapture`, `ReportPolicy`, `install`. **Produces:**
- `send_alert(..., trace: str = "")` : le fichier joint contient `redact(trace)`, puis `--- journaux ---`, puis la fin des journaux ; si le nettoyage échoue, embed sans fichier.
- `async def report_errors(events, policy, send, now)` dans `health_alerts.py` ; champs de l'embed : Service, Erreur (signature), Message (`summary`), Occurrences, Détecté à, Version. `crash_overflow` : texte « 🟠 Trop d'erreurs différentes : voir les journaux », sans fichier.

- [ ] **Step 1 : tests qui échouent**
  - `test_internal_api_exception_is_captured` : construire `uvicorn.Config` comme `main()`, **puis** `install`, lancer le serveur sur un port libre avec une route qui lève → `drain()` contient un événement dont la signature commence par le type levé.
  - `test_trace_is_redacted` : trace contenant un jeton Discord factice → absent du fichier envoyé.
  - `test_failed_send_does_not_loop` : `channel.send` lève → `drain() == []` ensuite.
- [ ] **Step 2 :** FAIL.
- [ ] **Step 3 :** créer la capture dans `main.py` (`root` = dossier `bot/`) et l'installer au démarrage **et de nouveau après `uvicorn.Config`** (qui remet les loggers uvicorn à zéro) ; la cog vide la file toutes les 15 s dans une boucle distincte, après `wait_until_ready` (les erreurs du démarrage attendent dans la file).
- [ ] **Step 4 :** retirer l'ancienne alerte de rafale et ses tests. **Step 5 :** suites bot et web-api au vert, commit `feat(erreurs): le bot envoie ses erreurs au salon d'alertes`.

---

### Task 4 : Branchement de web-api et silence du bot

**Files:**
- Modify: `web-api/main.py` (retirer `ServerErrorCounter`, installer la capture), `web-api/health_watch.py`, `web-api/bot_client.py`, `web-api/routes/admin.py` (`_bot`), les deux `alert_format.py` (retirer `"api_errors"`), `web-api/tests/test_health_watch.py`
- Create: `web-api/tests/test_error_wiring.py`

**Interfaces — Produces:**
- `bot_client.report_silence(method: str, path: str, exc: Exception) -> None` : `ERROR` avec `extra={"signature": f"bot sans réponse {method} {path}"}` (chaque suite de chiffres remplacée par `:id`, sans la chaîne de requête) ; ne fait rien si `bot_client.bot_is_down` est vrai.
- `bot_client.bot_is_down: bool`, mis à jour par `watch_step` (vrai sur `DOWN`, faux sur `RECOVERED`).

- [ ] **Step 1 : tests qui échouent**
  - `test_timeout_is_reported` : `bot_post` qui lève `httpx.ReadTimeout` → un événement `bot sans réponse POST /automod/reload`.
  - `test_refusal_is_not_reported` : réponse 409 puis 500 du bot → `drain() == []`.
  - `test_admin_bot_connect_error_is_reported` : `admin._bot` lève toujours `httpx.ConnectError` (contrat inchangé) **et** l'événement existe, adresse avec `:id`.
  - `test_nothing_while_bot_is_down`.
  - `test_health_probe_is_not_reported` : `bot_get("/health")` en échec → rien.
  - `test_unhandled_route_exception_is_captured` : route qui lève, via `TestClient(raise_server_exceptions=False)` ou serveur réel → un événement ; vérifier que `uvicorn.error` est couvert.
- [ ] **Step 2 :** FAIL.
- [ ] **Step 3 :** implémenter ; seules les `httpx.TransportError` sont des silences ; la boucle de `health_watch` vide la file toutes les 15 s (tâche distincte de la surveillance à la minute) et envoie par `_send_rich` avec la trace, sans notification push pour `crash_repeat`.
- [ ] **Step 4 :** `grep -rn "BOT_API_URL" web-api --include=*.py` : aucun autre appel au bot hors `bot_client` et `admin._bot`.
- [ ] **Step 5 :** suites au vert, commit `feat(erreurs): web-api envoie ses erreurs et le silence du bot`.

---

### Task 5 : Message sur le site

**Files:**
- Modify: `web/src/lib/api/client.ts` (`failure`), `web/src/components/admin/form.ts` (`adminErrorText`, cas 502, 503, 504), leurs tests dans `__tests__`

**Interfaces — Produces:** `export const CRASH_MESSAGE = "Le bot s'est viandé, ouvre un ticket sur le salon #nous-contacter pour contacter le staff !"` (dans `client.ts`).

- [ ] **Step 1 : tests qui échouent**
  - 500 sans `detail` texte → `error.message === CRASH_MESSAGE`.
  - 503 avec `detail: "Bot injoignable : réessayez dans un instant"` → `"Bot injoignable : réessayez dans un instant. " + CRASH_MESSAGE`.
  - 409 avec `detail` → inchangé.
  - `adminErrorText` d'un `ApiError` 500, 502, 503, 504 → contient `CRASH_MESSAGE` une seule fois.
- [ ] **Step 2 :** `cd web && npx vitest run` → FAIL. **Step 3 :** implémenter. Les traitements 504 « action peut-être en cours » de `form.ts:45-70` gardent leur avertissement.
- [ ] **Step 4 :** chercher les composants qui remplacent un 5xx par leur propre texte (`grep -rn "ApiError" web/src/components`) et leur faire afficher `CRASH_MESSAGE` ; `npm test && npm run lint` au vert.
- [ ] **Step 5 :** commit `feat(erreurs): message sur le site`.

---

### Task 6 : Documentation et mise en service

**Files:** `CLAUDE.md` (section « Alertes » : remplacer les alertes de rafale par le nouveau comportement, rappeler que le salon doit être réservé aux administrateurs, que tout nouveau `DynamicItem` porte `@guard`), `RESUME-SESSION.md` (local, non commité)

- [ ] **Step 1 :** mettre à jour, lancer les trois suites, commit `docs(erreurs): alertes avec trace`.
- [ ] **Step 2 :** relecture par zone (`relecteur` : bot ; web et web-api), corriger.
- [ ] **Step 3 : avec l'accord du propriétaire seulement :** fusion, push, déploiement ; vérifier `ALERT_WEBHOOK_URL`, `ALERT_PING_USER_ID`, le réglage `alert_channel` et la visibilité du salon ; provoquer une erreur d'essai et vérifier qu'elle arrive.
