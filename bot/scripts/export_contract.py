"""Contrat des requêtes de l'API interne, pour le faux bot des tests de bout en bout.

Usage : ``cd bot && python -m scripts.export_contract`` après toute modification des routes de ``api.py``.
Lu dans le schéma OpenAPI : seuls les routes, les noms des champs du corps et les paramètres d'adresse
obligatoires comptent, pas leurs types.
"""
import json
from pathlib import Path

import api

TARGET = Path(__file__).resolve().parents[2] / "e2e" / "fake-bot" / "contract.json"
METHODS = ("get", "post", "put", "patch", "delete")


def _body(operation: dict, schemas: dict) -> dict | None:
    request = operation.get("requestBody")
    if request is None:
        return None
    schema = request["content"]["application/json"]["schema"]
    # ``Modele | None`` : anyOf [référence, null].
    schema = next((s for s in schema.get("anyOf", []) if "$ref" in s), schema)
    model = schemas[schema["$ref"].rsplit("/", 1)[1]]
    body = {"required": sorted(model.get("required", [])), "properties": sorted(model["properties"])}
    if not request.get("required"):
        body["optional"] = True
    return body


def _route(method: str, path: str, operation: dict, schemas: dict) -> dict:
    route = {"method": method.upper(), "path": path, "body": _body(operation, schemas)}
    query = sorted(p["name"] for p in operation.get("parameters", []) if p["in"] == "query" and p.get("required"))
    if query:
        route["query"] = query
    return route


def build() -> dict:
    spec = api.app.openapi()
    schemas = spec.get("components", {}).get("schemas", {})
    # L'ordre de déclaration est gardé : comme FastAPI, le faux bot prend la première route qui correspond.
    return {"routes": [
        _route(method, path, operation, schemas)
        for path, operations in spec["paths"].items()
        for method, operation in operations.items() if method in METHODS
    ]}


if __name__ == "__main__":
    TARGET.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(TARGET)
