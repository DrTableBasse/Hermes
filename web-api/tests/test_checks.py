"""« Vérifier » : le droit demandé est celui qui permet de modifier ce qu'on teste ; le bot fait le contrôle."""
import pytest

import bot_client
from routes import checks
from settings_registry import SETTINGS
from middleware import auth_middleware

ADMIN = {"discordId": "42", "isAdmin": True, "isRedacteur": False, "sitePermissions": []}
SETTINGS_ONLY = {"discordId": "43", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["settings.manage"]}
TICKETS = {"discordId": "44", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["tickets.manage"]}
OK = {"status": "ok", "problems": [], "notes": []}


def _login(client, fake_db, row):
    auth_middleware.clear_session_cache()  # la session change de droits : pas de cache de 30 s ici
    fake_db.on("from session", row)
    client.cookies.set("better-auth.session_token", "tok")


def _bot(monkeypatch, answer):
    sent = []

    async def get(path, timeout=1.5):
        sent.append(path)
        return answer

    monkeypatch.setattr(bot_client, "bot_get", get)
    return sent


@pytest.mark.parametrize("target", ["setting:welcome_channel", "setting:test_channel", "events:announce",
                                    "ads:channel", "voice:category", "automod:log", "automod:mute"])
def test_settings_right(client, fake_db, monkeypatch, target):
    _login(client, fake_db, SETTINGS_ONLY)
    sent = _bot(monkeypatch, OK)
    r = client.get(f"/admin/checks/{target}")
    assert r.status_code == 200 and r.json() == OK and sent == [f"/checks/{target}"]


@pytest.mark.parametrize("target", ["setting:mod_role", "setting:staff_roles", "keys:twitch", "keys:youtube",
                                    "tickets:panel"])
def test_settings_right_is_not_enough(client, fake_db, monkeypatch, target):
    _login(client, fake_db, SETTINGS_ONLY)
    sent = _bot(monkeypatch, OK)
    assert client.get(f"/admin/checks/{target}").status_code == 403 and sent == []


def test_ticket_right_opens_the_panel_check_only(client, fake_db, monkeypatch):
    _login(client, fake_db, TICKETS)
    _bot(monkeypatch, OK)
    assert client.get("/admin/checks/tickets:panel").status_code == 200
    assert client.get("/admin/checks/setting:welcome_channel").status_code == 403


@pytest.mark.parametrize("target", ["setting:nimporte", "setting:role_batman", "autre:chose", "setting"])
def test_unknown_target(client, fake_db, monkeypatch, target):
    _login(client, fake_db, ADMIN)
    sent = _bot(monkeypatch, OK)
    assert client.get(f"/admin/checks/{target}").status_code == 404 and sent == []


def test_anonymous(client, monkeypatch):
    assert _bot(monkeypatch, OK) == []
    assert client.get("/admin/checks/keys:twitch").status_code in (401, 403)


def test_platform_down_is_not_a_refusal(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, {"status": "unreachable", "problems": [], "notes": []})
    r = client.get("/admin/checks/keys:youtube")
    assert r.status_code == 424 and "ne répond pas" in r.json()["detail"]


def test_bot_down(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    _bot(monkeypatch, None)
    assert client.get("/admin/checks/keys:twitch").status_code == 502


def test_every_listed_setting_is_accepted(client):
    for key in SETTINGS:
        if key not in checks.SUPERSEDED_SETTINGS:
            checks.require_target({"is_admin": True, "permissions": ["settings.manage"]}, f"setting:{key}")


# ── Envoyer un essai ─────────────────────────────────────────────────────────

STREAMERS = {"discordId": "45", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["streamers.manage"]}
SENT = {"status": "ok", "message": "Essai envoyé dans #essais."}


def _posts(monkeypatch, answer):
    sent = []

    async def post(path, json=None, timeout=1.5):
        sent.append((path, json))
        return answer

    monkeypatch.setattr(bot_client, "bot_post", post)
    return sent


@pytest.mark.parametrize("row, allowed, refused", [
    (SETTINGS_ONLY, ["welcome", "goodbye", "birthday", "tenure", "event", "ad", "suggestion", "mod_report"],
     ["ticket_panel", "stream:3"]),
    (TICKETS, ["ticket_panel"], ["welcome", "stream:3"]),
    (STREAMERS, ["stream:3"], ["welcome", "ticket_panel"]),
])
def test_send_rights(client, fake_db, monkeypatch, row, allowed, refused):
    monkeypatch.setattr(checks.limiter, "enabled", False)
    _login(client, fake_db, row)
    sent = _posts(monkeypatch, SENT)
    for target in refused:
        assert client.post(f"/admin/tests/{target}").status_code == 403, target
    assert sent == []
    for target in allowed:
        r = client.post(f"/admin/tests/{target}")
        assert r.status_code == 200 and r.json() == {"message": SENT["message"]}, target
    assert sent == [(f"/tests/{t}", {"actor_id": row["discordId"]}) for t in allowed]


def test_send_unknown_target_and_bot_down(client, fake_db, monkeypatch):
    monkeypatch.setattr(checks.limiter, "enabled", False)
    _login(client, fake_db, ADMIN)
    sent = _posts(monkeypatch, None)
    assert client.post("/admin/tests/everyone").status_code == 404 and sent == []
    assert client.post("/admin/tests/welcome").status_code == 502


def test_send_is_rate_limited(client, fake_db, monkeypatch):
    checks.limiter.reset()
    _login(client, fake_db, ADMIN)
    _posts(monkeypatch, SENT)
    targets = ["welcome", "goodbye", "birthday", "stream:3", "stream:03", "stream:003"]
    codes = [client.post(f"/admin/tests/{t}").status_code for t in targets]
    assert codes == [200] * 5 + [429]
    checks.limiter.reset()


@pytest.mark.parametrize("row", [SETTINGS_ONLY, TICKETS, STREAMERS])
def test_status_for_anyone_who_can_send(client, fake_db, monkeypatch, row):
    _login(client, fake_db, row)
    _bot(monkeypatch, {"ready": True, "reason": None, "channel": "essais"})
    assert client.get("/admin/tests/status").json()["ready"] is True


# ── Fiches, phrase d'automod, alerte d'essai ─────────────────────────────────

def test_stream_check_needs_the_streamers_right(client, fake_db, monkeypatch):
    _login(client, fake_db, SETTINGS_ONLY)
    sent = _bot(monkeypatch, OK)
    assert client.get("/admin/checks/stream:3").status_code == 403 and sent == []
    fake_db.rules.clear()
    _login(client, fake_db, STREAMERS)
    assert client.get("/admin/checks/stream:3").status_code == 200 and sent == ["/checks/stream:3"]


def test_phrase(client, fake_db, monkeypatch):
    verdict = {"deleted": True, "detail": "mot bloqué : zut", "notes": []}
    _login(client, fake_db, SETTINGS_ONLY)
    sent = _posts(monkeypatch, verdict)
    assert client.post("/automod/test-phrase", json={"content": "zut"}).status_code == 403 and sent == []
    fake_db.rules.clear()
    _login(client, fake_db, {**SETTINGS_ONLY, "sitePermissions": ["moderation.view"]})
    assert client.post("/automod/test-phrase", json={"content": "zut"}).json() == verdict
    assert sent == [("/automod/test-phrase", {"content": "zut"})]
    assert client.post("/automod/test-phrase", json={"content": ""}).status_code == 422


def test_alert_is_for_administrators_and_never_pings(client, fake_db, monkeypatch):
    checks.limiter.reset()
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://discord.test/api/webhooks/1/x")
    sent = []

    async def webhook(content="", **kwargs):
        sent.append((content, kwargs))
        return True

    monkeypatch.setattr(checks, "send_webhook", webhook)
    _login(client, fake_db, SETTINGS_ONLY)
    assert client.post("/admin/tests/alert").status_code == 403 and sent == []
    fake_db.rules.clear()
    _login(client, fake_db, ADMIN)
    assert client.post("/admin/tests/alert").status_code == 200
    [(content, kwargs)] = sent
    assert content == "" and "kind" not in kwargs and kwargs["embed"]["title"] == "Alerte d'essai"
    checks.limiter.reset()


# ── Simuler ──────────────────────────────────────────────────────────────────

SIM = {"allowed": True, "lines": [{"ok": True, "text": "Achat accepté."}]}
BODY = {"member_id": "123456789012345678", "target": "3"}
QUESTS = {"discordId": "45", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["quests.manage"]}
MODERATOR = {"discordId": "46", "isAdmin": False, "isRedacteur": False, "sitePermissions": ["moderation.view"]}


def _bot_post(monkeypatch, answer):
    sent = []

    async def post(path, json=None, timeout=1.5):
        sent.append((path, json))
        return answer

    monkeypatch.setattr(bot_client, "bot_post", post)
    return sent


@pytest.mark.parametrize("row,kind,status", [
    (SETTINGS_ONLY, "purchase", 200), (SETTINGS_ONLY, "command", 200), (SETTINGS_ONLY, "quest", 403),
    (QUESTS, "quest", 200), (QUESTS, "purchase", 403), (MODERATOR, "command", 403), (ADMIN, "autre", 404),
    (MODERATOR, "automod", 200), (SETTINGS_ONLY, "automod", 403), (TICKETS, "ticket", 200),
    (SETTINGS_ONLY, "ticket", 403), (SETTINGS_ONLY, "event", 200), (TICKETS, "event", 403),
    (SETTINGS_ONLY, "ad", 200), (SETTINGS_ONLY, "suggestion", 200), (QUESTS, "ad", 403), (TICKETS, "suggestion", 403),
])
def test_simulation_demande_le_droit_de_la_page(client, fake_db, monkeypatch, row, kind, status):
    _login(client, fake_db, row)
    sent = _bot_post(monkeypatch, SIM)
    r = client.post(f"/admin/simulations/{kind}", json=BODY)
    assert r.status_code == status
    assert sent == ([(f"/simulations/{kind}", BODY)] if status == 200 else [])


def test_simulation_bot_muet(client, fake_db, monkeypatch):
    _login(client, fake_db, ADMIN)
    _bot_post(monkeypatch, None)
    assert client.post("/admin/simulations/purchase", json=BODY).status_code == 502


@pytest.mark.parametrize("row,status", [(SETTINGS_ONLY, 200), (QUESTS, 200), (MODERATOR, 200), (TICKETS, 200), (ADMIN, 200)])
def test_recherche_de_membre_pour_qui_simule(client, fake_db, row, status):
    _login(client, fake_db, row)
    assert client.get("/admin/users/search?q=ab").status_code == status


@pytest.mark.parametrize("permissions, status", [(["games.manage"], 200), (["settings.manage"], 403)])
def test_jeu_verifier_et_essai_demandent_games_manage(client, fake_db, monkeypatch, permissions, status):
    monkeypatch.setattr(checks.limiter, "enabled", False)
    _login(client, fake_db, {**SETTINGS_ONLY, "discordId": "47", "sitePermissions": permissions})
    _posts(monkeypatch, SENT)
    assert client.post("/admin/tests/game:dbd").status_code == status
    _bot(monkeypatch, OK)
    assert client.get("/admin/checks/game:war-dogs").status_code == status
    assert client.get("/admin/tests/status").status_code == status or "settings.manage" in permissions
