"""Activer ou couper une commande : un refus du bot se voit et se journalise comme un échec."""
import pytest
from fastapi import HTTPException

from middleware import auth_middleware
from routes import admin


@pytest.fixture
def journal(client, monkeypatch):
    async def session(token):
        return {"sub": "5", "is_admin": True, "is_redacteur": False, "permissions": frozenset({"settings.manage"})}

    lignes = []

    async def log(action, actor, target=None, details=None, success=True, **_):
        lignes.append((action, success, details))

    monkeypatch.setattr(auth_middleware, "_fetch_session", session)
    monkeypatch.setattr(admin, "_log", log)
    client.cookies.set("better-auth.session_token", "tok")
    return lignes


def _bot(monkeypatch, answer):
    async def call(method, path, **_):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(admin, "_bot", call)


@pytest.mark.parametrize("answer, code, error", [
    (HTTPException(404, "Commande inconnue"), 404, "Commande inconnue"),
    ({"success": False}, 502, "Hermes n'a pas enregistré le changement"),
])
def test_un_refus_du_bot_est_journalise_en_echec(client, journal, monkeypatch, answer, code, error):
    _bot(monkeypatch, answer)
    res = client.post("/admin/commands/toggle", json={"command_name": "ping", "enabled": False})
    assert res.status_code == code
    assert journal == [("command_toggle", False, {"command_name": "ping", "enabled": False, "error": error})]
