"""Routes web des types de tickets : lecture, ouverture d'un ticket, administration."""
import json

import pytest

from limiter import limiter
from middleware import auth_middleware
from routes import tickets

FIELDS = [{"label": "Sujet", "required": True, "long": False, "placeholder": None},
          {"label": "Description", "required": True, "long": True, "placeholder": "Détaille"}]

VALID = {"slug": "bug", "label": "Bug", "emoji": "🐛", "description": "Un bug", "prefix": "bug",
         "position": 6, "enabled": True, "fields": FIELDS}


@pytest.fixture
def env(client, fake_db, monkeypatch):
    state = {"posts": [], "bot_down": False, "open_status": "opened", "refresh_ok": True}
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_post(path, json=None, timeout=1.5):
        state["posts"].append((path, json))
        if state["bot_down"]:
            return None
        if path == "/tickets/open":
            body = {"status": state["open_status"], "channel_id": "555" if state["open_status"] == "opened" else None,
                    "guild_id": "1", "errors": ["« Sujet » est obligatoire."] if state["open_status"] == "invalid" else []}
            return body
        return {"ok": state["refresh_ok"], "updated": state["refresh_ok"]}

    monkeypatch.setattr(tickets.bot_client, "bot_post", fake_post)
    state["client"], state["db"] = client, fake_db
    return state


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(perms=(), sub="9", is_admin=False):
        async def fake_session(token):
            return {"sub": sub, "is_admin": is_admin, "is_redacteur": False, "permissions": frozenset(perms)}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


def type_row(tid=1, slug="support", enabled=True, fields=None):
    return {"id": tid, "slug": slug, "label": slug.title(), "emoji": "🛠️", "description": "d", "prefix": slug,
            "position": tid, "enabled": enabled, "fields": json.dumps(fields or FIELDS)}


# ── lecture membre ──────────────────────────────────────────────────────────

def test_types_need_a_session(env):
    assert env["client"].get("/tickets/types").status_code == 401


def test_a_plain_member_sees_only_enabled_types_with_their_fields(env, as_user):
    as_user()
    env["db"].on("FROM ticket_types", [type_row(1), type_row(2, "autre")])
    body = env["client"].get("/tickets/types").json()
    assert [t["slug"] for t in body["types"]] == ["support", "autre"]
    assert body["types"][0]["fields"][1] == {"label": "Description", "required": True, "long": True,
                                              "placeholder": "Détaille"}
    assert "prefix" not in body["types"][0] and "enabled" not in body["types"][0]
    sql = env["db"].calls[0][1]
    assert "enabled = TRUE" in sql and "ORDER BY position, id" in sql


# ── ouverture ───────────────────────────────────────────────────────────────

OPEN = {"type_id": 1, "answers": ["Mon rang", "Il est faux"]}


def test_open_needs_a_session(env):
    assert env["client"].post("/tickets/open", json=OPEN).status_code == 401


def test_open_uses_the_session_identity_never_the_body(env, as_user):
    as_user(sub="42")
    r = env["client"].post("/tickets/open", json={**OPEN, "user_id": 1})
    assert r.status_code == 200 and r.json() == {"channel_id": "555", "guild_id": "1"}
    path, sent = env["posts"][0]
    assert path == "/tickets/open" and sent == {"user_id": 42, "type_id": 1, "answers": ["Mon rang", "Il est faux"]}


@pytest.mark.parametrize("status,code", [("already", 409), ("invalid", 422), ("unavailable", 404),
                                          ("not_member", 403), ("failed", 502)])
def test_each_bot_status_maps_to_a_http_code(env, as_user, status, code):
    as_user()
    env["open_status"] = status
    r = env["client"].post("/tickets/open", json=OPEN)
    assert r.status_code == code
    if status == "invalid":
        assert "Sujet" in r.json()["detail"]


def test_open_when_the_bot_is_down_is_a_502(env, as_user):
    as_user()
    env["bot_down"] = True
    assert env["client"].post("/tickets/open", json=OPEN).status_code == 502


def test_open_validates_the_body_before_calling_the_bot(env, as_user):
    as_user()
    for bad in ({"type_id": 1, "answers": ["a"] * 6}, {"type_id": 1, "answers": ["x" * 1001]},
                {"answers": ["a"]}):
        assert env["client"].post("/tickets/open", json=bad).status_code == 422
    assert env["posts"] == []


def test_open_is_rate_limited(env, as_user, monkeypatch):
    as_user()
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    codes = [env["client"].post("/tickets/open", json=OPEN).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and 429 in codes[3:]


# ── administration : droits ─────────────────────────────────────────────────

ADMIN_CALLS = [
    ("get", "/tickets/admin/types", None),
    ("post", "/tickets/admin/types", VALID),
    ("put", "/tickets/admin/types/1", VALID),
    ("delete", "/tickets/admin/types/1", None),
    ("post", "/tickets/admin/panel/refresh", None),
]


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_admin_routes_need_the_manage_permission(env, as_user, method, path, body):
    assert getattr(env["client"], method)(path, **({"json": body} if body else {})).status_code == 401
    as_user(perms=("moderation.view",))
    assert getattr(env["client"], method)(path, **({"json": body} if body else {})).status_code == 403


def test_admin_list_includes_disabled_types_and_every_setting(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_types", [type_row(1), type_row(2, "autre", enabled=False)])
    body = env["client"].get("/tickets/admin/types").json()
    assert [t["enabled"] for t in body["types"]] == [True, False]
    assert body["types"][0]["prefix"] == "support" and body["types"][0]["position"] == 1
    assert "enabled = TRUE" not in env["db"].calls[0][1]


# ── administration : validation ─────────────────────────────────────────────

def mutate(**changes):
    body = {**VALID, **changes}
    return {k: v for k, v in body.items() if v is not ...}


@pytest.mark.parametrize("bad", [
    mutate(fields=FIELDS * 3),                                           # 6 champs
    mutate(fields=[]),                                                   # aucun champ
    mutate(fields=[{**FIELDS[0], "label": "x" * 46}]),                   # libellé trop long
    mutate(fields=[{**FIELDS[0], "label": ""}]),
    mutate(label="x" * 46),
    mutate(slug="Pas Valide"),
    mutate(slug="a" * 31),
    mutate(prefix="Maj"),
    mutate(prefix="a" * 21),
    mutate(position=-1),
])
def test_invalid_types_are_rejected_before_any_write(env, as_user, bad):
    as_user(perms=("tickets.manage",))
    assert env["client"].post("/tickets/admin/types", json=bad).status_code == 422
    assert not any("INSERT" in c[1] for c in env["db"].calls)


def test_creating_a_type_writes_it_and_refreshes_the_panel(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_panels", {"id": 3})
    env["db"].on("SELECT 1 FROM ticket_types WHERE slug", None)
    env["db"].on("COUNT(*) FROM ticket_types", 5)
    env["db"].on("INSERT INTO ticket_types", {"id": 9})
    r = env["client"].post("/tickets/admin/types", json=VALID)
    assert r.status_code == 200 and r.json() == {"id": 9, "panel_refreshed": True}
    insert = next(c for c in env["db"].calls if "INSERT INTO ticket_types" in c[1])
    assert json.loads(insert[2][-1]) == FIELDS
    assert env["posts"][-1][0] == "/tickets/panel/refresh"


def test_duplicate_slug_is_a_conflict(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_panels", {"id": 3})
    env["db"].on("SELECT 1 FROM ticket_types WHERE slug", {"?column?": 1})
    assert env["client"].post("/tickets/admin/types", json=VALID).status_code == 409


def test_a_missing_panel_row_is_explained(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_panels", None)
    assert env["client"].post("/tickets/admin/types", json=VALID).status_code == 409


def test_more_than_25_enabled_types_is_refused(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_panels", {"id": 3})
    env["db"].on("SELECT 1 FROM ticket_types WHERE slug", None)
    env["db"].on("COUNT(*) FROM ticket_types", 25)
    assert env["client"].post("/tickets/admin/types", json=VALID).status_code == 422


def test_bot_down_does_not_fail_the_write_but_is_reported(env, as_user):
    as_user(perms=("tickets.manage",))
    env["bot_down"] = True
    env["db"].on("FROM ticket_panels", {"id": 3})
    env["db"].on("SELECT 1 FROM ticket_types WHERE slug", None)
    env["db"].on("COUNT(*) FROM ticket_types", 1)
    env["db"].on("INSERT INTO ticket_types", {"id": 9})
    r = env["client"].post("/tickets/admin/types", json=VALID)
    assert r.status_code == 200 and r.json()["panel_refreshed"] is False


def test_update_rewrites_the_type_and_404_when_unknown(env, as_user):
    as_user(perms=("tickets.manage",))
    body = {k: v for k, v in VALID.items() if k != "slug"}
    env["db"].on("COUNT(*) FROM ticket_types", 3)
    env["db"].on("UPDATE ticket_types", {"id": 1})
    r = env["client"].put("/tickets/admin/types/1", json=body)
    assert r.status_code == 200 and r.json() == {"id": 1, "panel_refreshed": True}
    env["db"].rules.clear()
    env["db"].on("COUNT(*) FROM ticket_types", 3)
    env["db"].on("UPDATE ticket_types", None)
    assert env["client"].put("/tickets/admin/types/1", json=body).status_code == 404


def test_delete_is_refused_when_tickets_use_the_type(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM tickets WHERE type_id", {"?column?": 1})
    r = env["client"].delete("/tickets/admin/types/1")
    assert r.status_code == 409 and "désactive" in r.json()["detail"]
    assert not any("DELETE FROM ticket_types" in c[1] for c in env["db"].calls)


def test_delete_removes_an_unused_type_and_404_when_unknown(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM tickets WHERE type_id", None)
    env["db"].on("DELETE FROM ticket_types", {"id": 1})
    assert env["client"].delete("/tickets/admin/types/1").json() == {"id": 1, "panel_refreshed": True}
    env["db"].rules.clear()
    env["db"].on("FROM tickets WHERE type_id", None)
    env["db"].on("DELETE FROM ticket_types", None)
    assert env["client"].delete("/tickets/admin/types/1").status_code == 404


def test_manual_refresh_reports_the_bot_answer(env, as_user):
    as_user(perms=("tickets.manage",))
    assert env["client"].post("/tickets/admin/panel/refresh").json() == {"panel_refreshed": True}
    env["refresh_ok"] = False
    assert env["client"].post("/tickets/admin/panel/refresh").json() == {"panel_refreshed": False}
    env["bot_down"] = True
    assert env["client"].post("/tickets/admin/panel/refresh").status_code == 502


@pytest.mark.parametrize("bad", [
    mutate(emoji="Support"),
    mutate(emoji="  "),
    mutate(label="   "),
    mutate(fields=[{**FIELDS[0], "label": "   "}]),
])
def test_text_emoji_and_blank_labels_are_rejected(env, as_user, bad):
    as_user(perms=("tickets.manage",))
    assert env["client"].post("/tickets/admin/types", json=bad).status_code == 422
    assert not any("INSERT" in c[1] for c in env["db"].calls)


def test_labels_are_trimmed_before_writing(env, as_user):
    as_user(perms=("tickets.manage",))
    env["db"].on("FROM ticket_panels", {"id": 3})
    env["db"].on("SELECT 1 FROM ticket_types WHERE slug", None)
    env["db"].on("COUNT(*) FROM ticket_types", 1)
    env["db"].on("INSERT INTO ticket_types", {"id": 9})
    env["client"].post("/tickets/admin/types", json=mutate(label="  Bug  ", emoji=" 🐛 "))
    insert = next(c for c in env["db"].calls if "INSERT INTO ticket_types" in c[1])
    assert "Bug" in insert[2] and "🐛" in insert[2]
