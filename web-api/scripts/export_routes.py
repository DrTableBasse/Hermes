"""Routes que les tests de bout en bout doivent couvrir : toutes celles qui modifient quelque chose.

Usage : ``cd web-api && python -m scripts.export_routes`` après toute modification de ``journal_registry``.
"""
import json
from pathlib import Path

from journal_registry import CLASSES

TARGET = Path(__file__).resolve().parents[2] / "e2e" / "routes.json"


def build() -> list[dict]:
    return [{"method": method, "route": route} for method, route in CLASSES]


if __name__ == "__main__":
    TARGET.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(TARGET)
