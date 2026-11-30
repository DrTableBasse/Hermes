"""Notifications push : liste des services autorisés, préférences, abonnements (consentement explicite)."""
import pytest

from limiter import limiter
from middleware import auth_middleware
from push_policy import endpoint_allowed
from routes import push

OK_ENDPOINTS = [
    "https://fcm.googleapis.com/fcm/send/abc",
    "https://updates.push.services.mozilla.com/wpush/v2/abc",
    "https://web.push.apple.com/QGx",
    "https://wns2-par02p.notify.windows.com/w/?token=abc",
]
REFUSED_ENDPOINTS = [
    "http://fcm.googleapis.com/fcm/send/abc",                      # pas de HTTPS
    "https://localhost/x",
    "https://192.168.1.5/x",                                      # adresse interne
    "https://fcm.googleapis.com.evil.example/x",                  # sous-domaine piégé
    "https://evil-fcm.googleapis.com/x",                          # hôte voisin
    "https://x.push.apple.com.evil.example/x",
    "https://user:pass@fcm.googleapis.com/x",                     # identifiants dans l'URL
    "https://fcm.googleapis.com:8443/x",                          # port inattendu
    "ftp://fcm.googleapis.com/x",
    "not a url",
    "",
]


@pytest.mark.parametrize("url", OK_ENDPOINTS)
def test_services_de_push_connus_acceptes(url):
    assert endpoint_allowed(url) is True


@pytest.mark.parametrize("url", REFUSED_ENDPOINTS)
def test_adresses_non_autorisees_refusees(url):
    assert endpoint_allowed(url) is False


@pytest.fixture
def env(client, fake_db, monkeypatch):
    state = {"games": ["dbd", "lol"]}

    async def fake_bot_get(path, timeout=1.5):
        return {"games": state["games"]}

    monkeypatch.setattr(push, "bot_get", fake_bot_get)
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "BPUBLICKEY")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "secret-private")
    state["client"], state["db"] = client, fake_db
    return state


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(discord_id, is_admin=False):
        async def fake_session(token):
            return {"sub": discord_id, "is_admin": is_admin, "is_redacteur": False, "permissions": frozenset()}
        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


SUB = {"endpoint": OK_ENDPOINTS[0], "keys": {"p256dh": "pk", "auth": "ak"}}


# ── Configuration ────────────────────────────────────────────────────────────

def test_config_publique_avec_cles(env):
    body = env["client"].get("/push/config").json()
    assert body == {"enabled": True, "public_key": "BPUBLICKEY"}


def test_config_sans_cles_desactivee_et_sans_secret(env, monkeypatch):
    monkeypatch.delenv("VAPID_PUBLIC_KEY")
    monkeypatch.delenv("VAPID_PRIVATE_KEY")
    body = env["client"].get("/push/config").json()
    assert body == {"enabled": False, "public_key": None}


def test_config_n_expose_jamais_la_cle_privee(env):
    assert "secret-private" not in env["client"].get("/push/config").text


# ── Préférences ──────────────────────────────────────────────────────────────

def test_preferences_exigent_une_session(env):
    assert env["client"].get("/push/preferences").status_code == 401
    assert env["client"].put("/push/preferences", json={}).status_code == 401


def test_preferences_par_defaut_annonces_oui_cloche_non(env, as_user):
    as_user("100")
    env["db"].on("from push_preferences", None)
    env["db"].on("count(*) from push_subscriptions", 0)
    body = env["client"].get("/push/preferences").json()
    assert body == {"lfg": True, "lfg_games": [], "bell": False, "alerts": False,
                    "subscribed": False, "can_alerts": False}


def test_alertes_admin_refusees_a_un_non_admin(env, as_user):
    as_user("100")
    r = env["client"].put("/push/preferences", json={"lfg": True, "lfg_games": [], "bell": False, "alerts": True})
    assert r.status_code == 403


def test_alertes_admin_acceptees_a_un_admin(env, as_user):
    as_user("1", is_admin=True)
    r = env["client"].put("/push/preferences", json={"lfg": True, "lfg_games": [], "bell": False, "alerts": True})
    assert r.status_code == 200


def test_preferences_enregistrees_avec_parametres_lies(env, as_user):
    as_user("100")
    r = env["client"].put("/push/preferences", json={"lfg": False, "lfg_games": ["dbd"], "bell": True, "alerts": False})
    assert r.status_code == 200
    call = next(c for c in env["db"].calls if "insert into push_preferences" in c[1].lower())
    assert call[2] == (100, False, ["dbd"], True, False)
    assert "dbd" not in call[1]


def test_cle_de_jeu_invalide_refusee(env, as_user):
    as_user("100")
    r = env["client"].put("/push/preferences", json={"lfg": True, "lfg_games": ["x'; DROP"], "bell": False, "alerts": False})
    assert r.status_code == 422


# ── Abonnements ──────────────────────────────────────────────────────────────

def test_abonnement_exige_une_session(env):
    assert env["client"].post("/push/subscriptions", json=SUB).status_code == 401


def test_abonnement_refuse_une_adresse_non_autorisee_sans_ecriture(env, as_user):
    as_user("100")
    bad = {**SUB, "endpoint": "https://192.168.1.5/x"}
    assert env["client"].post("/push/subscriptions", json=bad).status_code == 422
    assert not any("push_subscriptions" in c[1].lower() and "insert" in c[1].lower() for c in env["db"].calls)


def test_abonnement_indisponible_sans_cles_503(env, as_user, monkeypatch):
    as_user("100")
    monkeypatch.delenv("VAPID_PUBLIC_KEY")
    assert env["client"].post("/push/subscriptions", json=SUB).status_code == 503


def test_abonnement_ne_duplique_pas_le_meme_endpoint(env, as_user):
    as_user("100")
    env["db"].on("count(*) from push_subscriptions", 1)
    assert env["client"].post("/push/subscriptions", json=SUB).status_code == 200
    call = next(c for c in env["db"].calls if "insert into push_subscriptions" in c[1].lower())
    assert "on conflict (endpoint)" in call[1].lower()
    assert call[2][0] == 100 and call[2][1] == SUB["endpoint"] and "https" not in call[1]


def test_premier_abonnement_precoche_les_jeux_du_membre(env, as_user):
    as_user("100")
    env["db"].on("count(*) from push_subscriptions", 0)
    env["client"].post("/push/subscriptions", json=SUB)
    call = next(c for c in env["db"].calls if "insert into push_preferences" in c[1].lower())
    assert call[2] == (100, ["dbd", "lol"])
    assert "on conflict (user_id) do nothing" in call[1].lower()


def test_abonnement_plafonne_a_10_appareils(env, as_user):
    as_user("100")
    env["db"].on("count(*) from push_subscriptions", 10)
    assert env["client"].post("/push/subscriptions", json=SUB).status_code == 409


def test_desabonnement_ne_touche_que_ses_propres_lignes(env, as_user):
    as_user("100")
    r = env["client"].request("DELETE", "/push/subscriptions", json={"endpoint": SUB["endpoint"]})
    assert r.status_code == 200
    call = next(c for c in env["db"].calls if "delete from push_subscriptions" in c[1].lower())
    assert "user_id = $2" in call[1] and call[2] == (SUB["endpoint"], 100)
