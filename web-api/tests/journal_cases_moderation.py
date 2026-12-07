"""Cas du journal pour le lot 4a (modération) : une fonction par route ``gestion``."""
import json

import bot_client
from limiter import limiter
from middleware import auth_middleware

ACTOR = 9


def login(client, monkeypatch, perms=("moderation.view", "moderation.act", "settings.manage")):
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_session(token):
        return {"sub": str(ACTOR), "is_admin": False, "is_redacteur": False, "permissions": frozenset(perms)}

    monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
    client.cookies.set("better-auth.session_token", "tok")


def fake_bot(monkeypatch, answer=None):
    """Le bot répond ``answer`` (``None`` = injoignable). Renvoie la liste des appels."""
    posts = []

    async def fake_post(path, json=None, timeout=1.5):
        posts.append(path)
        return answer

    monkeypatch.setattr(bot_client, "bot_post", fake_post)
    return posts


def audit_rows(fake_db):
    rows = []
    for method, sql, args in fake_db.calls:
        if method == "execute" and "INSERT INTO audit_events" in sql:
            rows.append({
                "kind": args[0], "action": args[1], "source": args[2], "actor_id": args[3],
                "target_id": args[5], "details": json.loads(args[7]), "success": args[9],
            })
    return rows


def one_row(fake_db, action, target_id=None, kind=None):
    rows = audit_rows(fake_db)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["action"] == action and row["actor_id"] == ACTOR and row["source"] == "site"
    assert row["target_id"] == target_id and row["success"] is True
    if kind:
        assert row["kind"] == kind
    return row


def case_config(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from automod_config", {"strike_threshold": 5, "words_enabled": True})
    assert client.put("/automod/config", json={"strike_threshold": 3, "words_enabled": True}).status_code == 200
    row = one_row(fake_db, "automod_config_update", kind="setting")
    assert row["details"] == {"avant": {"strike_threshold": 5}, "après": {"strike_threshold": 3}}


def case_config_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from automod_config", {"strike_threshold": 5})
    assert client.put("/automod/config", json={"strike_threshold": 5}).status_code == 200
    assert audit_rows(fake_db) == []


def case_lift(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    posts = fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from automod_cases where id", {"id": 4, "status": "open", "user_id": 77})
    assert client.post("/automod/cases/4/lift").status_code == 200
    assert posts == ["/automod/cases/4/lift"]
    row = one_row(fake_db, "automod_case_lift", 77, "sanction")
    assert row["details"] == {"cas": 4}


def case_lift_refused(client, fake_db, monkeypatch):
    """Le bot est injoignable : ligne en échec avec l'erreur, puis l'erreur remonte au client."""
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    fake_db.on("from automod_cases where id", {"id": 4, "status": "open", "user_id": 77})
    assert client.post("/automod/cases/4/lift").status_code == 502
    rows = audit_rows(fake_db)
    assert len(rows) == 1 and rows[0]["action"] == "automod_case_lift" and rows[0]["success"] is False
    assert rows[0]["target_id"] == 77 and rows[0]["details"]["error"]


def case_kick(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from automod_cases where id", {"id": 4, "status": "open", "user_id": 77})
    assert client.post("/automod/cases/4/kick").status_code == 200
    one_row(fake_db, "automod_case_kick", 77, "sanction")


def case_audit_fix(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"fixed": ["12", "13"]})
    assert client.post("/automod/audit/fix").status_code == 200
    row = one_row(fake_db, "automod_audit_fix", None, "permission")
    assert row["details"] == {"salons corrigés": 2}


def case_appeals(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from appeals where id", {"user_id": 31})
    assert client.post("/modsuite/appeals/3/accept").status_code == 200
    row = one_row(fake_db, "appeal_accept", 31, "sanction")
    assert row["details"] == {"contestation": 3}
    fake_db.calls.clear()
    assert client.post("/modsuite/appeals/3/reject").status_code == 200
    one_row(fake_db, "appeal_reject", 31, "sanction")


def case_checks(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from member_checks where id", {"user_id": 55})
    assert client.post("/modsuite/checks/8/approve").status_code == 200
    row = one_row(fake_db, "member_check_approve", 55, "member")
    assert row["details"] == {"vérification": 8}
    fake_db.calls.clear()
    assert client.post("/modsuite/checks/8/kick").status_code == 200
    one_row(fake_db, "member_check_kick", 55, "sanction")


def case_check_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    fake_db.on("from member_checks where id", {"user_id": 55})
    assert client.post("/modsuite/checks/8/kick").status_code == 502
    rows = audit_rows(fake_db)
    assert len(rows) == 1 and rows[0]["success"] is False and rows[0]["details"]["error"]


def both(first, second):
    def run(client, fake_db, monkeypatch):
        first(client, fake_db, monkeypatch)
        fake_db.calls.clear()
        fake_db.rules.clear()
        second(client, fake_db, monkeypatch)
    return run


CASES = {
    ("PUT", "/automod/config"): both(case_config, case_config_unchanged),
    ("POST", "/automod/cases/{case_id}/lift"): both(case_lift, case_lift_refused),
    ("POST", "/automod/cases/{case_id}/kick"): case_kick,
    ("POST", "/automod/audit/fix"): case_audit_fix,
    ("POST", "/modsuite/appeals/{appeal_id}/{action}"): case_appeals,
    ("POST", "/modsuite/checks/{check_id}/{action}"): both(case_checks, case_check_refused),
}
