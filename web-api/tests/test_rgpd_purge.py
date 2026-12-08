"""Moteur de purge RGPD : garde-fous (bot, battement, retour, états non finaux, erreurs, essai).

Le comportement sur base réelle est dans ``test_rgpd_purge_live.py``.
"""
from datetime import datetime, timedelta, timezone

import pytest

import database
from rgpd import purge
from rgpd.purge import Candidate

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
LEFT = NOW - timedelta(days=800)


class FakeTx:
    def __init__(self, fake):
        self.fake = fake

    async def __aenter__(self):
        self.fake.calls.append(("tx", "BEGIN", ()))

    async def __aexit__(self, exc_type, exc, tb):
        self.fake.calls.append(("tx", "ROLLBACK" if exc_type else "COMMIT", ()))
        return False


class FakeConn:
    """Connexion factice : mêmes réponses que ``fake_db``, plus ``transaction()``."""

    def __init__(self, fake):
        self.fake = fake

    def __getattr__(self, name):
        return getattr(self.fake, name)

    def transaction(self):
        return FakeTx(self.fake)


@pytest.fixture
def engine(fake_db, monkeypatch):
    """Base et bot simulés ; par défaut tout va bien (battement récent, bot qui répond, rien ne bloque)."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def get_conn():
        yield FakeConn(fake_db)

    monkeypatch.setattr(database, "get_conn", get_conn)
    fake_db.on("max(minute)", datetime.now(timezone.utc))
    fake_db.on("for update", lambda sql, uid, *a: {
        "is_member": False, "left_at": LEFT, "purged_at": None, "username": "pseudo", "nickname": None})
    fake_db.on("wafi_forget", "ok")

    async def no_blockers(conn, user_id):
        return []

    monkeypatch.setattr(purge, "blockers", no_blockers)
    state = {"candidates": [Candidate(1, "un", LEFT, 1, False)],
             "bot": {"present": [], "banned": []}, "bot_calls": []}

    async def candidates(now):
        return state["candidates"]

    async def bot_post(path, json=None, timeout=1.5):
        state["bot_calls"].append((path, json))
        bot = state["bot"]
        return bot(json) if callable(bot) else bot

    monkeypatch.setattr(purge, "candidates", candidates)
    monkeypatch.setattr(purge, "bot_post", bot_post)
    fake_db.state = state
    return fake_db


def writes(fake):
    return [sql for _, sql, _ in fake.calls
            if sql.lstrip().upper().startswith(("DELETE", "UPDATE", "INSERT"))]


def tx_ends(fake):
    return [sql for method, sql, _ in fake.calls if method == "tx" and sql != "BEGIN"]


async def test_bot_injoignable_n_efface_rien(engine):
    engine.state["bot"] = None
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted == "bot"
    assert writes(engine) == []


async def test_battement_trop_vieux_n_efface_rien(engine):
    engine.rules.insert(0, ("max(minute)", datetime.now(timezone.utc) - timedelta(minutes=6)))
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted == "battement"
    assert writes(engine) == []
    assert engine.state["bot_calls"] == []


async def test_aucun_battement_n_efface_rien(engine):
    engine.rules.insert(0, ("max(minute)", None))
    assert (await purge.run_once(NOW, apply=True)).aborted == "battement"


async def test_bot_qui_redemarre_n_efface_rien(engine):
    engine.state["bot"] = None  # bot_client renvoie None sur un 503
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted == "bot"
    assert writes(engine) == []


async def test_un_lot_refuse_annule_tout_le_passage(engine, monkeypatch):
    engine.state["candidates"] = [Candidate(i, None, LEFT, 1, False) for i in range(1, 1002)]
    answers = iter([{"present": [], "banned": []}, None, {"present": [], "banned": []}])
    engine.state["bot"] = lambda body: next(answers)
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted == "bot"
    assert [len(call[1]["ids"]) for call in engine.state["bot_calls"]] == [500, 500]
    assert writes(engine) == []


async def test_reponse_du_bot_illisible_n_efface_rien(engine):
    engine.state["bot"] = {"autre": []}
    assert (await purge.run_once(NOW, apply=True)).aborted == "bot"
    assert writes(engine) == []


async def test_membre_present_epargne_et_left_at_remis_a_null(engine):
    engine.state["bot"] = {"present": [1], "banned": []}
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted is None and report.stage1 == 0
    sql = writes(engine)
    assert any("UPDATE user_voice_data SET left_at = NULL" in s for s in sql)
    assert not any(s.startswith("DELETE") for s in sql)


async def test_banni_etape2_reportee(engine):
    engine.state["candidates"] = [Candidate(1, None, LEFT, 2, False)]
    engine.state["bot"] = {"present": [], "banned": [1]}
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(1, "banni")] and report.stage2 == 0
    assert writes(engine) == []


async def test_banni_etape1_faite(engine):
    engine.state["bot"] = {"present": [], "banned": [1]}
    report = await purge.run_once(NOW, apply=True)
    assert report.stage1 == 1 and report.skipped == []
    assert any(s.startswith("DELETE") for s in writes(engine))
    assert tx_ends(engine) == ["COMMIT"]


async def test_retour_pendant_le_passage(engine):
    engine.rules.insert(0, ("for update", lambda sql, uid, *a: {
        "is_member": True, "left_at": None, "purged_at": None, "username": "pseudo", "nickname": None}))
    report = await purge.run_once(NOW, apply=True)
    assert report.stage1 == 0 and report.skipped == [(1, "revenu")]
    assert writes(engine) == []


async def test_depart_plus_recent_apres_relecture_epargne(engine):
    """Parti, revenu, reparti entre-temps : la date n'est plus celle du candidat."""
    engine.rules.insert(0, ("for update", lambda sql, uid, *a: {
        "is_member": False, "left_at": NOW - timedelta(days=3), "purged_at": None,
        "username": "pseudo", "nickname": None}))
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(1, "revenu")]
    assert writes(engine) == []


async def test_etat_non_final_saute(engine, monkeypatch):
    async def blocked(conn, user_id):
        return ["ticket_ouvert"]

    monkeypatch.setattr(purge, "blockers", blocked)
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(1, "ticket_ouvert")] and report.stage1 == 0
    assert writes(engine) == []
    assert tx_ends(engine) == ["ROLLBACK"]


async def test_pieces_d_une_mise_ouverte_saute(engine):
    engine.rules.insert(0, ("wafi_forget", "open_stake"))
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(1, "mise_ouverte")]
    assert tx_ends(engine) == ["ROLLBACK"]


async def test_une_erreur_n_arrete_pas_les_autres(engine):
    engine.state["candidates"] = [Candidate(1, None, LEFT, 1, False), Candidate(2, None, LEFT, 1, False)]

    def boom(sql, uid, *args):
        if uid == 1:
            raise RuntimeError("base cassée")
        return "DELETE 1"

    engine.rules.insert(0, ("delete from \"user_xp\"", boom))
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(1, "erreur")]
    assert report.stage1 == 1
    assert tx_ends(engine) == ["ROLLBACK", "COMMIT"]


async def test_essai_n_efface_rien(engine):
    engine.rules.insert(0, ('delete from "user_xp"', "DELETE 3"))
    report = await purge.run_once(NOW, apply=False)
    assert report.stage1 == 1 and report.rows["user_xp"] == 3
    assert tx_ends(engine) == ["ROLLBACK"]


async def test_essai_ne_remet_pas_left_at_a_null(engine):
    engine.state["bot"] = {"present": [1], "banned": []}
    await purge.run_once(NOW, apply=False)
    assert writes(engine) == []


async def test_sans_candidat_le_bot_n_est_pas_appele(engine):
    engine.state["candidates"] = []
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted is None and engine.state["bot_calls"] == []


async def test_les_pseudos_sont_lus_avant_la_reduction(engine):
    """Les règles ``name`` utilisent le pseudo lu sous verrou, avant la réduction de la ligne."""
    engine.rules.insert(0, ("for update", lambda sql, uid, *a: {
        "is_member": False, "left_at": LEFT, "purged_at": None, "username": "Pseudo-X", "nickname": "Surnom-X"}))
    await purge.run_once(NOW, apply=True)
    calls = [(sql, args) for _, sql, args in engine.calls]
    name_updates = [args for sql, args in calls if "= ANY($1::text[])" in sql]
    assert name_updates and all(set(a[0]) == {"Pseudo-X", "Surnom-X", "1"} for a in name_updates)
    first_name = next(i for i, (sql, _) in enumerate(calls) if "= ANY($1::text[])" in sql)
    reduction = next(i for i, (sql, _) in enumerate(calls) if sql.startswith("UPDATE user_voice_data SET username"))
    assert first_name < reduction
