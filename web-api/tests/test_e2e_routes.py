"""La liste des routes qu'exigent les tests de bout en bout suit le registre du journal."""
import json
from pathlib import Path

import pytest

from journal_registry import CLASSES
from scripts import export_routes

E2E = Path(__file__).resolve().parents[2] / "e2e"


def test_build_lists_every_classified_route():
    assert {(r["method"], r["route"]) for r in export_routes.build()} == set(CLASSES)


@pytest.mark.skipif(not E2E.is_dir(), reason="dépôt partiel : pas de dossier e2e")
def test_routes_file_is_up_to_date():
    written = json.loads((E2E / "routes.json").read_text(encoding="utf-8"))
    assert written == export_routes.build(), "Lancer : cd web-api && python -m scripts.export_routes"
