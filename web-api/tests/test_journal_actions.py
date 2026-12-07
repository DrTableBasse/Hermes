"""Garde du journal : chaque route ``gestion`` écrit une ligne dans ``audit_events``.

``CASES`` (un cas par route, fournis par ``journal_cases_<lot>.py``) + ``ALREADY_LOGGED`` (routes
journalisées avant ce chantier, couvertes par leurs tests) + ``PENDING`` (lots 4b et 4c pas encore
faits : chaque lot retire ses routes ; le dernier lot doit le laisser vide) = toutes les routes ``gestion``.
"""
import pytest

from journal_registry import CLASSES

from tests import journal_cases_content, journal_cases_moderation, journal_cases_settings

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

# Tous les lots sont faits : plus aucune route en attente.
PENDING: set[tuple[str, str]] = set()

CASES: dict[tuple[str, str], object] = {
    **journal_cases_moderation.CASES,
    **journal_cases_settings.CASES,
    **journal_cases_content.CASES,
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



def test_voice_ban_double_click_writes_nothing(client, fake_db, monkeypatch):
    journal_cases_settings.case_voice_bans_idempotent(client, fake_db, monkeypatch)
