from fastapi.routing import APIRoute

import journal_registry
from journal_registry import CLASSES, is_gestion

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def test_every_mutating_route_classified():
    from main import app
    mutating = {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods if m in MUTATING}
    assert mutating - CLASSES.keys() == set()
    assert CLASSES.keys() - mutating == set()  # pas d'entrée morte


def test_kinds_are_known_and_counts():
    assert set(CLASSES.values()) == {"gestion", "membre", "apercu"}
    assert sorted(k for k, v in CLASSES.items() if v == "apercu") == [
        ("POST", "/admin/channels/staff-resync/preview"),
        ("POST", "/admin/channels/{channel_id}/template/preview")]


def test_staff_on_member_goods_are_member():
    for key in [("PATCH", "/community-events/{event_id}"), ("POST", "/community-events/{event_id}/cancel"),
                ("POST", "/tickets/{ticket_id}/messages"), ("POST", "/tickets/{ticket_id}/messages/image"),
                ("POST", "/tickets/{ticket_id}/close")]:
        assert CLASSES[key] == "membre"


def test_is_gestion():
    assert is_gestion("put", "/shop/admin/items/{item_id}")
    assert not is_gestion("GET", "/shop/admin/items/{item_id}")
    assert not is_gestion("PUT", "/birthday/me")
    assert not is_gestion("PUT", None)
