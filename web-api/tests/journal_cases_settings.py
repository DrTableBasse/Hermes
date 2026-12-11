"""Cas du journal pour le lot 4b (réglages, boutique, vocal, événements, tickets, clés) : une fonction par route."""
import json

from limiter import limiter
from middleware import auth_middleware
from tests.journal_cases_moderation import ACTOR, audit_rows, fake_bot, one_row

TICKET_FIELDS = [{"label": "Sujet", "required": True, "long": False, "placeholder": None}]
TICKET_BODY = {"slug": "bug", "label": "Bug", "emoji": "🐛", "description": "Un bug", "prefix": "bug",
               "position": 6, "enabled": True, "fields": TICKET_FIELDS}
SHOP_ITEM = {"kind": "title", "name": "Roi", "description": "", "price": 10, "role_id": None,
             "duration_days": None, "enabled": True}


def login(client, monkeypatch, is_admin=False):
    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(limiter, "enabled", False)

    async def fake_session(token):
        return {"sub": str(ACTOR), "is_admin": is_admin, "is_redacteur": False,
                "permissions": frozenset({"settings.manage", "tickets.manage", "moderation.view"})}

    monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
    client.cookies.set("better-auth.session_token", "tok")


def failed_row(fake_db, action, target_id=None):
    rows = audit_rows(fake_db)
    assert len(rows) == 1 and rows[0]["action"] == action and rows[0]["success"] is False, rows
    assert rows[0]["target_id"] == target_id and rows[0]["details"]["error"]
    return rows[0]


def both(first, second):
    def run(client, fake_db, monkeypatch):
        first(client, fake_db, monkeypatch)
        fake_db.calls.clear()
        fake_db.rules.clear()
        second(client, fake_db, monkeypatch)
    return run


# ── Réglages ─────────────────────────────────────────────────────────────────

def case_setting_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    key = "bump_reminder_delay_minutes"
    fake_db.on("select value from bot_settings", "3")
    assert client.put(f"/admin/settings/{key}", json={"value": "5"}).status_code == 200
    row = one_row(fake_db, "setting_update", kind="setting")
    assert row["details"] == {"avant": {key: "3"}, "après": {key: "5"}}


def case_setting_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("select value from bot_settings", "5")
    assert client.put("/admin/settings/bump_reminder_delay_minutes", json={"value": "5"}).status_code == 200
    assert audit_rows(fake_db) == []


def case_create_channel(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"id": "5", "name": "accueil"})
    assert client.post("/admin/settings/welcome_channel/create-channel").status_code == 200
    row = one_row(fake_db, "setting_create_channel", kind="channel")
    assert row["details"] == {"réglage": "welcome_channel", "salon": "accueil"}


def case_create_channel_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    assert client.post("/admin/settings/welcome_channel/create-channel").status_code == 502
    failed_row(fake_db, "setting_create_channel")


# ── Boutique ─────────────────────────────────────────────────────────────────

def case_shop_create(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("insert into shop_items", {"id": 7})
    assert client.post("/shop/admin/items", json=SHOP_ITEM).status_code == 200
    row = one_row(fake_db, "shop_item_create", kind="setting")
    assert row["details"] == {"article": "Roi", "type": "title", "prix": 10}


def case_shop_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select kind, name", {**SHOP_ITEM, "price": 5})
    fake_db.on("update shop_items", {"id": 7})
    assert client.put("/shop/admin/items/7", json=SHOP_ITEM).status_code == 200
    row = one_row(fake_db, "shop_item_update", kind="setting")
    assert row["details"] == {"avant": {"price": 5}, "après": {"price": 10}}


def case_shop_update_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select kind, name", SHOP_ITEM)
    fake_db.on("update shop_items", {"id": 7})
    assert client.put("/shop/admin/items/7", json=SHOP_ITEM).status_code == 200
    assert audit_rows(fake_db) == []


def case_shop_delete(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select name from shop_items", {"name": "Roi"})
    fake_db.on("delete from shop_items", {"id": 7})
    assert client.delete("/shop/admin/items/7").status_code == 200
    row = one_row(fake_db, "shop_item_delete", kind="setting")
    assert row["details"] == {"article": "Roi"}


def case_wafi_adjust(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"applied": 50, "balance": 80})
    body = {"user_id": "31", "amount": 50, "reason": "Concours"}
    assert client.post("/shop/admin/pieces", json=body).status_code == 200
    row = one_row(fake_db, "wafi_adjust", 31, "member")
    assert row["details"] == {"montant": 50, "motif": "Concours"}


def case_wafi_adjust_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    body = {"user_id": "31", "amount": -5, "reason": "Erreur"}
    assert client.post("/shop/admin/pieces", json=body).status_code == 502
    failed_row(fake_db, "wafi_adjust", 31)


def case_ads_channel(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from ad_config", {"channel_id": 5})
    assert client.put("/shop/admin/ads", json={"channel_id": "12"}).status_code == 200
    row = one_row(fake_db, "ads_channel_update", kind="setting")
    assert row["details"] == {"avant": {"salon des publicités": "5"}, "après": {"salon des publicités": "12"}}


def case_ads_channel_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": False, "problem": "Salon refusé"})
    assert client.put("/shop/admin/ads", json={"channel_id": "12"}).status_code == 409
    failed_row(fake_db, "ads_channel_update")


# ── Salons vocaux loués ──────────────────────────────────────────────────────

def case_voice_config(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("from voice_room_config", {"category_id": 5, "max_active": 10})
    assert client.put("/voice-rooms/admin/config", json={"category_id": "12", "max_active": 10}).status_code == 200
    row = one_row(fake_db, "voice_config_update", kind="setting")
    assert row["details"] == {"avant": {"catégorie": "5"}, "après": {"catégorie": "12"}}


def case_voice_end(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ended": True})
    fake_db.on("from voice_rentals", 44)
    assert client.post("/voice-rooms/admin/3/end").status_code == 200
    row = one_row(fake_db, "voice_rental_end", 44, "member")
    assert row["details"] == {"location": 3}


def case_voice_end_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ended": False})
    fake_db.on("from voice_rentals", 44)
    assert client.post("/voice-rooms/admin/3/end").status_code == 409
    failed_row(fake_db, "voice_rental_end", 44)


def case_voice_bans(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("voice_rental_bans", 44)  # RETURNING : la ligne a bien changé
    assert client.put("/voice-rooms/admin/bans/44").status_code == 200
    one_row(fake_db, "voice_ban_add", 44, "sanction")
    fake_db.calls.clear()
    assert client.delete("/voice-rooms/admin/bans/44").status_code == 200
    one_row(fake_db, "voice_ban_remove", 44, "sanction")


def case_voice_bans_idempotent(client, fake_db, monkeypatch):
    """Double clic : rien n'a changé (RETURNING vide), donc aucune ligne."""
    login(client, monkeypatch)
    assert client.put("/voice-rooms/admin/bans/44").status_code == 200
    assert client.delete("/voice-rooms/admin/bans/44").status_code == 200
    assert audit_rows(fake_db) == []


# ── Événements (réglages) ────────────────────────────────────────────────────

EVENT_CONFIG = {"announce_channel_id": None, "category_id": None, "max_minutes": 240, "member_creation": True,
                "member_weekly_max": 3, "member_day_max": 1, "day_max": 3}


def case_event_config(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("from community_event_config", EVENT_CONFIG)
    assert client.put("/community-events/admin/config", json={"max_minutes": 120}).status_code == 200
    row = one_row(fake_db, "event_config_update", kind="setting")
    assert row["details"] == {"avant": {"durée maximale (min)": 240}, "après": {"durée maximale (min)": 120}}


def case_event_announce(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"status": "ok", "id": "9", "name": "annonces"})
    assert client.post("/community-events/admin/announce-channel").status_code == 200
    row = one_row(fake_db, "event_announce_channel", kind="channel")
    assert row["details"] == {"salon": "annonces", "id": "9"}


def case_event_announce_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    assert client.post("/community-events/admin/announce-channel").status_code == 502
    failed_row(fake_db, "event_announce_channel")


# ── Types de tickets ─────────────────────────────────────────────────────────

def case_ticket_type_create(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("from ticket_panels", {"id": 1})
    fake_db.on("insert into ticket_types", {"id": 3})
    assert client.post("/tickets/admin/types", json=TICKET_BODY).status_code == 200
    row = one_row(fake_db, "ticket_type_create", kind="setting")
    assert row["details"] == {"type": "Bug", "slug": "bug"}


def case_ticket_type_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    before = {k: v for k, v in TICKET_BODY.items() if k != "slug"}
    fake_db.on("select prefix, position", {**before, "label": "Bogue"})
    fake_db.on("update ticket_types", {"id": 3})
    body = {k: v for k, v in TICKET_BODY.items() if k != "slug"}
    assert client.put("/tickets/admin/types/3", json=body).status_code == 200
    row = one_row(fake_db, "ticket_type_update", kind="setting")
    assert row["details"] == {"avant": {"label": "Bogue"}, "après": {"label": "Bug"}}


def case_ticket_type_delete(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    fake_db.on("select label from ticket_types", {"label": "Bug"})
    fake_db.on("delete from ticket_types", {"id": 3})
    assert client.delete("/tickets/admin/types/3").status_code == 200
    row = one_row(fake_db, "ticket_type_delete", kind="setting")
    assert row["details"] == {"type": "Bug"}


def case_ticket_panel_refresh(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"ok": True})
    assert client.post("/tickets/admin/panel/refresh").status_code == 200
    row = one_row(fake_db, "ticket_panel_refresh", kind="setting")
    assert row["details"] == {"panneau mis à jour": True}


def case_ticket_panel_refresh_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, None)
    assert client.post("/tickets/admin/panel/refresh").status_code == 502
    failed_row(fake_db, "ticket_panel_refresh")


# ── Clés des plateformes : jamais une valeur dans le journal ─────────────────

def case_keys(client, fake_db, monkeypatch):
    login(client, monkeypatch, is_admin=True)
    fake_bot(monkeypatch, {"status": "ok"})
    calls = [
        ("put", "/admin/integrations/twitch", {"client_id": "idzzz", "client_secret": "shhzzz"}, "twitch_keys_set"),
        ("delete", "/admin/integrations/twitch", None, "twitch_keys_clear"),
        ("put", "/admin/integrations/youtube", {"api_key": "keyzzz"}, "youtube_key_set"),
        ("delete", "/admin/integrations/youtube", None, "youtube_key_clear"),
    ]
    for method, path, body, action in calls:
        fake_db.calls.clear()
        response = getattr(client, method)(path, **({"json": body} if body else {}))
        assert response.status_code == 200, (path, response.text)
        row = one_row(fake_db, action, kind="setting")
        assert row["details"] == {}
        assert not any(s in json.dumps(audit_rows(fake_db)) for s in ("idzzz", "shhzzz", "keyzzz"))


def case_keys_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch, is_admin=True)
    fake_bot(monkeypatch, {"status": "refused"})
    response = client.put("/admin/integrations/twitch", json={"client_id": "idzzz", "client_secret": "shhzzz"})
    assert response.status_code == 422
    row = failed_row(fake_db, "twitch_keys_set")
    assert "shhzzz" not in json.dumps(row) and "idzzz" not in json.dumps(row)


def case_test_send(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    posts = fake_bot(monkeypatch, {"status": "ok", "message": "Essai envoyé dans #essais."})
    assert client.post("/admin/tests/welcome").status_code == 200 and posts == ["/tests/welcome"]
    assert one_row(fake_db, "test_send", kind="setting")["details"] == {"cible": "welcome"}


def case_test_send_refused(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_bot(monkeypatch, {"status": "refused", "message": "Règle d'abord le salon d'essai."})
    assert client.post("/admin/tests/welcome").status_code == 409
    failed_row(fake_db, "test_send")


def case_test_alert(client, fake_db, monkeypatch):
    from routes import checks
    login(client, monkeypatch, is_admin=True)
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://discord.test/api/webhooks/1/x")

    async def sent(content="", **kwargs):
        return True

    monkeypatch.setattr(checks, "send_webhook", sent)
    assert client.post("/admin/tests/alert").status_code == 200
    one_row(fake_db, "test_alert", kind="setting")


def case_test_alert_without_webhook(client, fake_db, monkeypatch):
    login(client, monkeypatch, is_admin=True)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    assert client.post("/admin/tests/alert").status_code == 409
    failed_row(fake_db, "test_alert")


CASES = {
    ("POST", "/admin/tests/alert"): both(case_test_alert, case_test_alert_without_webhook),
    ("POST", "/admin/tests/{target}"): both(case_test_send, case_test_send_refused),
    ("PUT", "/admin/settings/{key}"): both(case_setting_update, case_setting_unchanged),
    ("POST", "/admin/settings/{key}/create-channel"): both(case_create_channel, case_create_channel_refused),
    ("POST", "/shop/admin/items"): case_shop_create,
    ("PUT", "/shop/admin/items/{item_id}"): both(case_shop_update, case_shop_update_unchanged),
    ("DELETE", "/shop/admin/items/{item_id}"): case_shop_delete,
    ("POST", "/shop/admin/pieces"): both(case_wafi_adjust, case_wafi_adjust_refused),
    ("PUT", "/shop/admin/ads"): both(case_ads_channel, case_ads_channel_refused),
    ("PUT", "/voice-rooms/admin/config"): case_voice_config,
    ("POST", "/voice-rooms/admin/{rental_id}/end"): both(case_voice_end, case_voice_end_refused),
    ("PUT", "/voice-rooms/admin/bans/{user_id}"): case_voice_bans,
    ("DELETE", "/voice-rooms/admin/bans/{user_id}"): case_voice_bans,
    ("PUT", "/community-events/admin/config"): case_event_config,
    ("POST", "/community-events/admin/announce-channel"): both(case_event_announce, case_event_announce_refused),
    ("POST", "/tickets/admin/types"): case_ticket_type_create,
    ("PUT", "/tickets/admin/types/{type_id}"): case_ticket_type_update,
    ("DELETE", "/tickets/admin/types/{type_id}"): case_ticket_type_delete,
    ("POST", "/tickets/admin/panel/refresh"): both(case_ticket_panel_refresh, case_ticket_panel_refresh_refused),
    ("PUT", "/admin/integrations/twitch"): both(case_keys, case_keys_refused),
    ("DELETE", "/admin/integrations/twitch"): case_keys,
    ("PUT", "/admin/integrations/youtube"): case_keys,
    ("DELETE", "/admin/integrations/youtube"): case_keys,
}
