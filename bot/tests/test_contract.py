"""Le faux bot des tests de bout en bout suit le contrat de l'API interne."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from scripts import export_contract  # noqa: E402

E2E = Path(__file__).resolve().parents[2] / "e2e"


def _route(method, path):
    return next(r for r in export_contract.build()["routes"] if (r["method"], r["path"]) == (method, path))


def test_body_lists_required_and_known_fields():
    body = _route("POST", "/shop/pieces")["body"]
    assert body["required"] == ["actor", "amount", "reason", "user_id"]
    assert body["properties"] == ["actor", "amount", "reason", "user_id"]


def test_optional_body_is_marked():
    body = _route("POST", "/community-events/announce-channel")["body"]
    assert body == {"required": [], "properties": ["category_id"], "optional": True}


def test_required_query_parameters_are_listed():
    assert _route("GET", "/shop/events")["query"] == ["user_id"]
    assert "query" not in _route("POST", "/games/reload")


def test_route_without_body():
    assert _route("POST", "/games/reload")["body"] is None


@pytest.mark.skipif(not E2E.is_dir(), reason="dépôt partiel : pas de dossier e2e")
def test_contract_file_is_up_to_date():
    written = json.loads((E2E / "fake-bot" / "contract.json").read_text(encoding="utf-8"))
    assert written == export_contract.build(), "Lancer : cd bot && python -m scripts.export_contract"
