"""Lecture du journal du site : droit journal.view, requêtes réservées aux administrateurs."""
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
RID = uuid.uuid4()


def _action(**over):
    row = {
        "id": 1, "occurred_at": datetime(2026, 12, 7, 10, 0, tzinfo=PARIS), "kind": "sanction",
        "action": "ban", "source": "site", "actor_id": 42, "actor_name": "Kéfir", "target_id": 7,
        "target_name": "Troll", "channel_id": None, "channel_name": None, "success": True,
        "details": {"reason": "spam"}, "request_id": RID,
    }
    row.update(over)
    return row


def _req(**over):
    row = {
        "id": RID, "occurred_at": datetime(2026, 12, 7, 10, 0, tzinfo=PARIS), "method": "POST",
        "path": "/admin/x", "route": "/admin/x", "query": None, "status": 200, "duration_ms": 12,
        "user_id": 42, "user_name": "Kéfir", "ip": "1.2.3.4", "user_agent": "UA", "body": {"a": 1},
    }
    row.update(over)
    return row


def test_actions_requires_journal_view(client, fake_db, session_with):
    session_with({"moderation.view"})
    assert client.get("/admin/journal/actions").status_code == 403
    assert client.get("/admin/journal/actions/facets").status_code == 403
    assert client.get("/admin/journal/actions.csv").status_code == 403


def test_actions_hide_request_id_for_non_admin(client, fake_db, session_with):
    session_with({"journal.view"})
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_action()])
    r = client.get("/admin/journal/actions")
    assert r.status_code == 200
    ev = r.json()["events"][0]
    assert "request_id" not in ev and ev["action"] == "ban"
    assert r.json()["total"] == 1 and r.json()["pages"] == 1
    sql, args = [(c[1], c[2]) for c in fake_db.calls if c[0] == "fetch"][0]
    assert "source = ANY" in sql and ["site"] in args


def test_actions_request_id_for_admin_and_source_forced(client, fake_db, admin_session):
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_action()])
    r = client.get("/admin/journal/actions?source=hermes")
    assert r.json()["events"][0]["request_id"] == str(RID)
    args = [c[2] for c in fake_db.calls if c[0] == "fetch"][0]
    assert ["site"] in args and ["hermes"] not in args


def test_requests_admin_only(client, fake_db, session_with):
    session_with({"journal.view"})
    assert client.get("/admin/journal/requests").status_code == 403
    assert client.get("/admin/journal/requests.csv").status_code == 403


def test_requests_shape(client, fake_db, admin_session):
    fake_db.on("count(*)", 1)
    fake_db.on("from site_requests", [_req()])
    j = client.get("/admin/journal/requests").json()
    assert j["requests"][0]["id"] == str(RID) and j["requests"][0]["user_id"] == "42"
    assert j["requests"][0]["ip"] == "1.2.3.4" and j["total"] == 1


def test_requests_filters_in_params(client, fake_db, admin_session):
    r = client.get(f"/admin/journal/requests?method=post&status=4xx&user=Ké'fir&route=/a'b&q=x'y&request_id={RID}&from=2026-12-01")
    assert r.status_code == 200
    sql, args = [(c[1], c[2]) for c in fake_db.calls if c[0] == "fetch"][0]
    for value in ("POST", "/a'b", "%Ké'fir%", "%x'y%", RID):
        assert value in args
    assert "'" not in sql and "Ké" not in sql and "4xx" not in sql


def test_requests_status_class_validated(client, fake_db, admin_session):
    assert client.get("/admin/journal/requests?status=6xx").status_code == 422
    assert client.get("/admin/journal/requests?method=TRACE").status_code == 422
    assert client.get("/admin/journal/requests?request_id=nope").status_code == 422


def test_requests_failed_param(client, fake_db, admin_session):
    r = client.get("/admin/journal/requests?failed=true&status=5xx")
    assert r.status_code == 200
    sql, args = [(c[1], c[2]) for c in fake_db.calls if c[0] == "fetch"][0]
    assert 400 in args and 500 in args and "failed" not in sql
    assert client.get("/admin/journal/requests.csv?failed=true").status_code == 200
    assert client.get("/admin/journal/requests?failed=false").status_code == 200
    assert client.get("/admin/journal/requests?failed=maybe").status_code == 422
    assert client.get("/admin/journal/requests.csv?failed=maybe").status_code == 422


def test_csv_formula_escaped(client, fake_db, admin_session):
    fake_db.on("from audit_events", [_action(actor_name="=cmd()")])
    fake_db.on("from site_requests", [_req(path="=HYPERLINK(1)")])
    assert "'=cmd()" in client.get("/admin/journal/actions.csv").text
    assert "'=HYPERLINK(1)" in client.get("/admin/journal/requests.csv").text


def test_facets_shape(client, fake_db, admin_session):
    import routes.journal as jr
    jr._facets_cache.clear()
    fake_db.on("select distinct action", [{"action": "ban"}])
    fake_db.on("distinct on (actor_id)", [{"id": 42, "name": "Kéfir"}])
    assert client.get("/admin/journal/actions/facets").json() == {
        "actions": ["ban"], "actors": [{"id": "42", "name": "Kéfir"}]}


def test_catalog_has_journal_view_last():
    from permissions import PERMISSIONS
    assert list(PERMISSIONS)[-1] == "journal.view"


def test_requests_count_joins_names_only_for_name_filter(client, fake_db, admin_session):
    client.get("/admin/journal/requests?user=42")
    client.get("/admin/journal/requests?user=Kefir")
    counts = [c[1] for c in fake_db.calls if "COUNT(*)" in c[1] and "site_requests" in c[1]]
    assert "user_voice_data" not in counts[0] and "user_voice_data" in counts[1]


def test_discord_origin_forces_hermes_and_kinds(client, fake_db, session_with):
    session_with({"journal.view"})
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_action(source="hermes", kind="command", action="/pieces ajouter")])
    r = client.get("/admin/journal/actions?origine=discord&source=site&kind=sanction&q=bob")
    assert r.status_code == 200 and r.json()["events"][0]["action"] == "/pieces ajouter"
    sql, args = [(c[1], c[2]) for c in fake_db.calls if c[0] == "fetch"][0]
    assert ["hermes"] in args and ["command", "interaction"] in args
    assert ["site"] not in args and ["sanction"] not in args
    assert "details::text ILIKE" in sql


def test_unknown_origin_rejected(client, fake_db, admin_session):
    assert client.get("/admin/journal/actions?origine=bot").status_code == 422
    assert client.get("/admin/journal/actions/facets?origine=bot").status_code == 422
    assert client.get("/admin/journal/actions.csv?origine=bot").status_code == 422


def test_facets_cached_per_origin(client, fake_db, admin_session):
    import routes.journal as jr
    jr._facets_cache.clear()
    fake_db.on("select distinct action", [{"action": "bouton"}])
    client.get("/admin/journal/actions/facets?origine=discord")
    client.get("/admin/journal/actions/facets")
    calls = [c for c in fake_db.calls if "DISTINCT action" in c[1]]
    assert len(calls) == 2
    assert calls[0][2] == ("hermes", ["command", "interaction"]) and calls[1][2] == ("site", None)


def test_discord_csv_name(client, fake_db, admin_session):
    r = client.get("/admin/journal/actions.csv?origine=discord")
    assert "journal-discord-" in r.headers["content-disposition"]


def _confession(**over):
    row = dict(kind="command", action="/confess", source="hermes", target_id=None, target_name=None,
               channel_id=300, channel_name="général", details={"options": {"message": "aveu"}})
    row.update(over)
    return _action(**row)


def test_confession_anonymous_for_non_admin(client, fake_db, session_with):
    session_with({"journal.view"})
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_confession()])
    ev = client.get("/admin/journal/actions?origine=discord").json()["events"][0]
    assert ev["actor_id"] is None and ev["actor_name"] == "Anonyme"
    assert ev["channel_id"] is None and ev["channel_name"] is None
    assert ev["details"] == {"options": {"message": "[masqué]"}}
    csv_text = client.get("/admin/journal/actions.csv?origine=discord").text
    assert "Kéfir" not in csv_text and "aveu" not in csv_text and "Anonyme" in csv_text


def test_confession_visible_to_admin(client, fake_db, admin_session):
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_confession()])
    ev = client.get("/admin/journal/actions?origine=discord").json()["events"][0]
    assert ev["actor_id"] == "42" and ev["actor_name"] == "Kéfir"
    assert ev["details"] == {"options": {"message": "aveu"}}


def test_confession_excluded_from_author_search_for_non_admin(client, fake_db, session_with):
    session_with({"journal.view"})
    for query in ("actor=42", "q=K%C3%A9fir", "channel_id=300"):
        fake_db.calls.clear()
        assert client.get(f"/admin/journal/actions?origine=discord&{query}").status_code == 200
        sql = [c[1] for c in fake_db.calls if c[0] == "fetch"][0]
        assert "NOT (kind = 'command' AND action = '/confess')" in sql
    fake_db.calls.clear()
    client.get("/admin/journal/actions?origine=discord")
    sql = [c[1] for c in fake_db.calls if c[0] == "fetch"][0]
    assert "/confess" not in sql


def test_confession_search_open_to_admin(client, fake_db, admin_session):
    client.get("/admin/journal/actions?origine=discord&actor=42")
    sql = [c[1] for c in fake_db.calls if c[0] == "fetch"][0]
    assert "/confess" not in sql


def test_confession_anonymous_on_admin_audit(client, fake_db, session_with):
    session_with({"moderation.view", "moderation.content"})
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_confession()])
    ev = client.get("/admin/audit").json()["events"][0]
    assert ev["actor_name"] == "Anonyme" and ev["details"]["options"]["message"] == "[masqué]"
    assert "Kéfir" not in client.get("/admin/audit.csv").text


def test_confession_details_whitelisted_for_non_admin(client, fake_db, session_with):
    session_with({"journal.view"})
    fake_db.on("count(*)", 1)
    fake_db.on("from audit_events", [_confession(details={"options": "aveu", "refus": "droits insuffisants", "x": "Kéfir"})])
    ev = client.get("/admin/journal/actions?origine=discord").json()["events"][0]
    assert ev["details"] == {"refus": "droits insuffisants"}


def test_audit_facets_exclude_confession_channels(client, fake_db, session_with):
    import routes.audit as ar
    ar._facets_cache.update(at=0.0, value=None)
    session_with({"moderation.view"})
    assert client.get("/admin/audit/facets").status_code == 200
    channel_sql = [c[1] for c in fake_db.calls if c[0] == "fetch" and "distinct on (channel_id)" in c[1].lower()][0]
    assert "NOT (kind = 'command' AND action = '/confess')" in channel_sql
