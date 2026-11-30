"""« Qui joue ce soir ? » : annonces, « Je viens », annulation, présence (aucun message Discord)."""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest

import bot_client
import database
from limiter import limiter
from middleware import auth_middleware
from routes import lfg

NOW = datetime.now(timezone.utc)


def _iso(delta):
    return (NOW + delta).isoformat()


@pytest.fixture
def env(client, fake_db, monkeypatch):
    state = {"games": ["dbd"], "bot_down": False, "tx": []}

    async def fake_bot_get(path, timeout=1.5):
        if state["bot_down"]:
            return None
        if path.startswith("/discord/members/"):
            return {"games": state["games"]}
        if path == "/discord/games/presence":
            return {"games": [{"key": "dbd", "members": 4, "online": 3}]}
        raise AssertionError(f"appel bot inattendu : {path}")

    class Conn:
        async def execute(self, sql, *args):
            state["tx"].append(("execute", sql, args))
            return await fake_db.execute(sql, *args)

        async def fetchrow(self, sql, *args):
            state["tx"].append(("fetchrow", sql, args))
            return await fake_db.fetchrow(sql, *args)

        async def fetchval(self, sql, *args):
            state["tx"].append(("fetchval", sql, args))
            return await fake_db.fetchval(sql, *args)

        def transaction(self):
            class _Tx:
                async def __aenter__(self_inner):
                    state["tx"].append(("begin",))

                async def __aexit__(self_inner, exc_type, *_):
                    state["tx"].append(("rollback",) if exc_type else ("commit",))
                    return False
            return _Tx()

    @asynccontextmanager
    async def fake_conn():
        yield Conn()

    monkeypatch.setattr(lfg, "bot_get", fake_bot_get)
    monkeypatch.setattr(database, "get_conn", fake_conn)
    monkeypatch.setattr(limiter, "enabled", False)
    bot_client.clear_cache()
    state["client"] = client
    state["db"] = fake_db
    return state


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(discord_id, is_admin=False, permissions=()):
        async def fake_session(token):
            return {"sub": discord_id, "is_admin": is_admin, "is_redacteur": False,
                    "permissions": frozenset(permissions)}
        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


def _post_row(id_=7, user_id=100, starts=None, slots=2):
    return {"id": id_, "game_key": "dbd", "user_id": user_id,
            "starts_at": starts or NOW + timedelta(hours=2), "slots": slots, "note": "chill",
            "username": "Chipolata", "avatar": None}


BODY = {"game_key": "dbd", "slots": 2, "note": "on lance une partie"}


def _create(env, **over):
    body = {**BODY, "starts_at": _iso(timedelta(hours=1)), **over}
    return env["client"].post("/lfg", json=body)


# ── Lecture publique ─────────────────────────────────────────────────────────

def test_liste_publique_sans_session_avec_presence(env):
    env["db"].on("from lfg_joins", [{"post_id": 7, "user_id": 200, "username": "Merguez"}])
    env["db"].on("from lfg_posts p", [_post_row()])
    r = env["client"].get("/lfg")
    assert r.status_code == 200
    body = r.json()
    post = body["posts"][0]
    assert post["id"] == 7 and post["username"] == "Chipolata" and post["slots_left"] == 1
    assert post["joiners"] == [{"user_id": "200", "username": "Merguez"}]
    assert body["presence"] == [{"key": "dbd", "online": 3}]
    assert body["my_games"] is None
    assert body["viewer"] is None


def test_presence_masquee_quand_le_bot_est_injoignable(env):
    env["bot_down"] = True
    env["db"].on("from lfg_posts p", [_post_row()])
    body = env["client"].get("/lfg").json()
    assert body["presence"] is None and len(body["posts"]) == 1


def test_la_requete_exclut_annulees_et_expirees(env):
    env["db"].on("from lfg_posts p", [])
    env["client"].get("/lfg")
    sql = next(c[1] for c in env["db"].calls if "lfg_posts p" in c[1].lower())
    assert "cancelled_at IS NULL" in sql and "interval '2 hours'" in sql


def test_connecte_voit_ses_jeux_et_ses_marqueurs(env, as_user):
    as_user("100")
    env["db"].on("from lfg_joins", [{"post_id": 7, "user_id": 100, "username": "Chipolata"}])
    env["db"].on("from lfg_posts p", [_post_row(user_id=100)])
    body = env["client"].get("/lfg").json()
    assert body["my_games"] == ["dbd"]
    assert body["viewer"] == "100"
    assert body["posts"][0]["mine"] is True and body["posts"][0]["joined"] is True


# ── Création ─────────────────────────────────────────────────────────────────

def test_creation_sans_session_401(env):
    assert _create(env).status_code == 401


def test_creation_sans_le_role_du_jeu_403_et_rien_n_est_ecrit(env, as_user):
    as_user("100")
    env["games"] = ["lol"]
    env["db"].on("from site_games", {"key": "dbd"})
    r = _create(env)
    assert r.status_code == 403
    assert not any("insert into lfg_posts" in c[1].lower() for c in env["db"].calls)


def test_creation_bot_injoignable_503_sans_ecriture(env, as_user):
    as_user("100")
    env["bot_down"] = True
    env["db"].on("from site_games", {"key": "dbd"})
    assert _create(env).status_code == 503
    assert not any("insert into lfg_posts" in c[1].lower() for c in env["db"].calls)


def test_creation_jeu_inconnu_404(env, as_user):
    as_user("100")
    env["db"].on("from site_games", None)
    assert _create(env, game_key="inconnu").status_code == 404


@pytest.mark.parametrize("delta", [timedelta(minutes=-20), timedelta(hours=25)])
def test_creation_fenetre_de_depart(env, as_user, delta):
    as_user("100")
    env["db"].on("from site_games", {"key": "dbd"})
    assert _create(env, starts_at=_iso(delta)).status_code == 422


@pytest.mark.parametrize("over", [{"slots": 0}, {"slots": 10}, {"note": "x" * 141}])
def test_creation_limites_de_places_et_de_note(env, as_user, over):
    as_user("100")
    env["db"].on("from site_games", {"key": "dbd"})
    assert _create(env, **over).status_code == 422


def test_creation_seconde_annonce_active_409(env, as_user):
    as_user("100")
    env["db"].on("from site_games", {"key": "dbd"})

    def boom(sql, *args):
        raise asyncpg.UniqueViolationError("uq_lfg_one_active")
    env["db"].on("insert into lfg_posts", boom)
    assert _create(env).status_code == 409


def test_creation_ok_parametres_lies_et_expirees_annulees_avant(env, as_user):
    as_user("100")
    env["db"].on("from site_games", {"key": "dbd"})
    env["db"].on("insert into lfg_posts", {"id": 7})
    env["db"].on("from lfg_posts p", [_post_row()])
    r = _create(env)
    assert r.status_code == 200 and r.json()["id"] == 7
    kinds = [c[1].lower() for c in env["db"].calls]
    cancel = next(i for i, s in enumerate(kinds) if "update lfg_posts" in s)
    insert = next(i for i, s in enumerate(kinds) if "insert into lfg_posts" in s)
    assert cancel < insert
    insert_call = next(c for c in env["db"].calls if "insert into lfg_posts" in c[1].lower())
    assert insert_call[2][0] == "dbd" and insert_call[2][1] == 100 and "on lance" not in insert_call[1]


def test_creation_ok_previent_les_abonnes_en_tache_de_fond(env, as_user, monkeypatch):
    as_user("100")
    env["db"].on("from site_games", {"key": "dbd"})
    env["db"].on("insert into lfg_posts", {"id": 7})
    env["db"].on("from lfg_posts p", [_post_row()])
    notified = []

    async def fake_notify(post):
        notified.append(post)
    monkeypatch.setattr(lfg.push_jobs, "notify_lfg", fake_notify)
    assert _create(env).status_code == 200
    assert len(notified) == 1
    assert notified[0]["game_key"] == "dbd" and notified[0]["user_id"] == 100 and notified[0]["slots"] == 2


def test_creation_refusee_ne_previent_personne(env, as_user, monkeypatch):
    as_user("100")
    env["games"] = []
    env["db"].on("from site_games", {"key": "dbd"})
    notified = []

    async def fake_notify(post):
        notified.append(post)
    monkeypatch.setattr(lfg.push_jobs, "notify_lfg", fake_notify)
    assert _create(env).status_code == 403
    assert notified == []


# ── Annulation ───────────────────────────────────────────────────────────────

def test_annulation_par_l_auteur(env, as_user):
    as_user("100")
    env["db"].on("select user_id from lfg_posts", {"user_id": 100})
    assert env["client"].delete("/lfg/7").status_code == 200
    assert any("update lfg_posts set cancelled_at" in c[1].lower() for c in env["db"].calls)


def test_annulation_par_un_tiers_403(env, as_user):
    as_user("555")
    env["db"].on("select user_id from lfg_posts", {"user_id": 100})
    assert env["client"].delete("/lfg/7").status_code == 403


def test_annulation_par_le_droit_games_manage(env, as_user):
    as_user("555", permissions=("games.manage",))
    env["db"].on("select user_id from lfg_posts", {"user_id": 100})
    assert env["client"].delete("/lfg/7").status_code == 200


def test_annulation_annonce_inconnue_404(env, as_user):
    as_user("100")
    env["db"].on("select user_id from lfg_posts", None)
    assert env["client"].delete("/lfg/99").status_code == 404


# ── Je viens ─────────────────────────────────────────────────────────────────

def _join_setup(env, *, author=100, slots=2, taken=0):
    env["db"].on("from lfg_posts where id", {"id": 7, "game_key": "dbd", "user_id": author, "slots": slots})
    env["db"].on("count(*) from lfg_joins", taken)
    env["db"].on("insert into lfg_joins", "INSERT 0 1")


def test_je_viens_ok_prend_le_verrou_avant_de_compter(env, as_user):
    as_user("200")
    _join_setup(env)
    assert env["client"].post("/lfg/7/join").status_code == 200
    ops = [t for t in env["tx"] if t[0] in ("execute", "fetchval", "fetchrow")]
    assert "pg_advisory_xact_lock" in ops[0][1].lower()
    assert ops[0][2] == (7,)


def test_je_viens_sur_sa_propre_annonce_409(env, as_user):
    as_user("100")
    _join_setup(env, author=100)
    assert env["client"].post("/lfg/7/join").status_code == 409


def test_je_viens_annonce_pleine_409(env, as_user):
    as_user("200")
    _join_setup(env, slots=2, taken=2)
    r = env["client"].post("/lfg/7/join")
    assert r.status_code == 409 and "complète" in r.json()["detail"].lower()


def test_je_viens_sans_le_role_403(env, as_user):
    as_user("200")
    env["games"] = []
    _join_setup(env)
    assert env["client"].post("/lfg/7/join").status_code == 403


def test_je_viens_annonce_introuvable_404(env, as_user):
    as_user("200")
    env["db"].on("from lfg_posts where id", None)
    assert env["client"].post("/lfg/7/join").status_code == 404


def test_je_viens_sans_session_401(env):
    assert env["client"].post("/lfg/7/join").status_code == 401


def test_derniere_place_un_seul_succes_sur_trois_demandes(env, as_user):
    """Les demandes passent une à une par le verrou : la 3e voit le compte plein."""
    as_user("200")
    count = {"n": 0}
    env["db"].on("from lfg_posts where id", {"id": 7, "game_key": "dbd", "user_id": 100, "slots": 2})
    env["db"].on("count(*) from lfg_joins", lambda sql, *a: count["n"])

    def insert(sql, *a):
        count["n"] += 1
        return "INSERT 0 1"
    env["db"].on("insert into lfg_joins", insert)
    codes = [env["client"].post("/lfg/7/join").status_code for _ in range(3)]
    assert codes == [200, 200, 409]


def test_je_ne_viens_plus(env, as_user):
    as_user("200")
    assert env["client"].delete("/lfg/7/join").status_code == 200
    call = next(c for c in env["db"].calls if "delete from lfg_joins" in c[1].lower())
    assert call[2] == (7, 200)
