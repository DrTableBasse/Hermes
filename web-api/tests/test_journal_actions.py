"""Garde du journal : chaque route ``gestion`` écrit une ligne dans ``audit_events``.

``CASES`` (un cas par route, fournis par ``journal_cases_<lot>.py``) + ``ALREADY_LOGGED`` (routes
journalisées avant ce chantier, couvertes par leurs tests) + ``PENDING`` (lots 4b et 4c pas encore
faits : chaque lot retire ses routes ; le dernier lot doit le laisser vide) = toutes les routes ``gestion``.
"""
import pytest

from journal_registry import CLASSES

from tests import journal_cases_moderation

# Routes journalisées avant le chantier (relevé par différence avec l'inventaire de la spec).
ALREADY_LOGGED: set[tuple[str, str]] = {
    ("DELETE", "/admin/channels/{channel_id}"),
    ("DELETE", "/admin/games/{key}"),
    ("DELETE", "/admin/members/{user_id}/roles/{role_id}"),
    ("DELETE", "/admin/quest-templates/{template_id}"),
    ("DELETE", "/admin/role-rules/{rule_id}"),
    ("DELETE", "/admin/roles/{role_id}"),
    ("DELETE", "/admin/stream-alerts/{alert_id}"),
    ("DELETE", "/admin/warns/{warn_id}"),
    ("PATCH", "/admin/channels/{channel_id}"),
    ("PATCH", "/admin/role-rules/{rule_id}"),
    ("PATCH", "/admin/roles/{role_id}"),
    ("PATCH", "/admin/stream-alerts/{alert_id}"),
    ("POST", "/admin/ban"),
    ("POST", "/admin/channels"),
    ("POST", "/admin/channels/staff-resync/apply"),
    ("POST", "/admin/channels/{channel_id}/template/apply"),
    ("POST", "/admin/commands/toggle"),
    ("POST", "/admin/games"),
    ("POST", "/admin/games/resync-permissions"),
    ("POST", "/admin/games/{key}/provision"),
    ("POST", "/admin/games/{key}/reactivate"),
    ("POST", "/admin/kick"),
    ("POST", "/admin/members/{user_id}/roles/{role_id}"),
    ("POST", "/admin/quest-templates"),
    ("POST", "/admin/quests/deploy"),
    ("POST", "/admin/role-rules"),
    ("POST", "/admin/role-rules/{rule_id}/apply"),
    ("POST", "/admin/roles"),
    ("POST", "/admin/roles/{role_id}/bulk"),
    ("POST", "/admin/stream-alerts"),
    ("POST", "/admin/timeout"),
    ("POST", "/admin/warns"),
    ("PUT", "/admin/access/batch"),
    ("PUT", "/admin/access/{role_id}"),
    ("PUT", "/admin/games/{key}"),
    ("PUT", "/admin/permissions/commands/{name}"),
    ("PUT", "/admin/permissions/discord/{role_id}"),
    ("PUT", "/admin/quest-templates/{template_id}"),
}

# Routes des lots 4b (réglages, boutique) et 4c (contenu), pas encore faites.
PENDING: set[tuple[str, str]] = {
    ("DELETE", "/admin/integrations/twitch"),
    ("DELETE", "/admin/integrations/youtube"),
    ("DELETE", "/shop/admin/items/{item_id}"),
    ("DELETE", "/tickets/admin/types/{type_id}"),
    ("DELETE", "/voice-rooms/admin/bans/{user_id}"),
    ("POST", "/admin/settings/{key}/create-channel"),
    ("POST", "/community-events/admin/announce-channel"),
    ("POST", "/shop/admin/items"),
    ("POST", "/shop/admin/pieces"),
    ("POST", "/tickets/admin/panel/refresh"),
    ("POST", "/tickets/admin/types"),
    ("POST", "/voice-rooms/admin/{rental_id}/end"),
    ("PUT", "/admin/integrations/twitch"),
    ("PUT", "/admin/integrations/youtube"),
    ("PUT", "/admin/settings/{key}"),
    ("PUT", "/community-events/admin/config"),
    ("PUT", "/shop/admin/ads"),
    ("PUT", "/shop/admin/items/{item_id}"),
    ("PUT", "/tickets/admin/types/{type_id}"),
    ("PUT", "/voice-rooms/admin/bans/{user_id}"),
    ("PUT", "/voice-rooms/admin/config"),
    ("DELETE", "/admin/gallery/{item_id}"),
    ("DELETE", "/articles/{article_id}"),
    ("DELETE", "/tags/{tag_id}"),
    ("PATCH", "/admin/gallery/{item_id}"),
    ("POST", "/articles"),
    ("POST", "/media/upload"),
    ("POST", "/tags"),
    ("PUT", "/admin/grades/{slug}"),
    ("PUT", "/admin/pages/{slug}"),
    ("PUT", "/admin/staff/{user_id}"),
    ("PUT", "/articles/{article_id}"),
    ("PUT", "/tags/{tag_id}"),
}

CASES: dict[tuple[str, str], object] = {
    **journal_cases_moderation.CASES,
}


def _gestion() -> set[tuple[str, str]]:
    return {k for k, v in CLASSES.items() if v == "gestion"}


def test_gestion_routes_covered():
    assert not (CASES.keys() & ALREADY_LOGGED)
    assert not (CASES.keys() & PENDING)
    assert not (ALREADY_LOGGED & PENDING)
    assert _gestion() == CASES.keys() | ALREADY_LOGGED | PENDING


@pytest.mark.parametrize("route", sorted(CASES), ids=lambda r: f"{r[0]} {r[1]}")
def test_route_writes_audit_line(route, client, fake_db, monkeypatch):
    CASES[route](client, fake_db, monkeypatch)
