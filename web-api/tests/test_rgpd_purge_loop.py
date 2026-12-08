"""Boucle quotidienne de la purge RGPD : horaire, mode, rapport sans identifiant, alerte, aperçu."""
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import database
import health_watch
from alert_format import KIND_STYLE
from rgpd import __main__ as cli
from rgpd import purge, purge_loop
from rgpd.purge import Candidate, Report

PARIS = ZoneInfo("Europe/Paris")
UTC = timezone.utc


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(purge_loop, "_bot_failures", 0)
    monkeypatch.delenv("RGPD_PURGE", raising=False)


# ── next_run ──────────────────────────────────────────────────────────────────

def _local(dt):
    return dt.astimezone(PARIS)


def test_next_run_heure_d_hiver():
    nxt = purge_loop.next_run(datetime(2026, 1, 10, 3, 0, tzinfo=UTC))   # 04:00 à Paris
    assert nxt == datetime(2026, 1, 10, 3, 30, tzinfo=UTC)
    # Strictement après : à 04:30 pile, c'est le lendemain.
    assert purge_loop.next_run(nxt) == datetime(2026, 1, 11, 3, 30, tzinfo=UTC)
    assert purge_loop.next_run(datetime(2026, 1, 10, 3, 31, tzinfo=UTC)) == datetime(2026, 1, 11, 3, 30, tzinfo=UTC)


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 3, 28, 20, 0, tzinfo=UTC), datetime(2026, 3, 29, 2, 30, tzinfo=UTC)),    # passage à l'heure d'été
    (datetime(2026, 10, 24, 20, 0, tzinfo=UTC), datetime(2026, 10, 25, 3, 30, tzinfo=UTC)),  # passage à l'heure d'hiver
])
def test_next_run_changement_d_heure(now, expected):
    nxt = purge_loop.next_run(now)
    assert nxt == expected
    assert (_local(nxt).hour, _local(nxt).minute) == (4, 30)


# ── mode ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def run_once(monkeypatch):
    calls = []

    async def fake(now, apply):
        calls.append(apply)
        return Report(stage1=1)

    monkeypatch.setattr(purge, "run_once", fake)
    return calls


async def test_mode_absent_vaut_essai(run_once, fake_db):
    await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert run_once == [False]
    assert not [c for c in fake_db.calls if "audit_events" in c[1]]   # un essai n'écrit pas au journal


async def test_mode_inconnu_ne_fait_rien(run_once, fake_db, monkeypatch):
    monkeypatch.setenv("RGPD_PURGE", "oui")
    report = await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert run_once == [] and report.stage1 == 0 and not fake_db.calls


# ── Rapport ───────────────────────────────────────────────────────────────────

async def test_actif_ecrit_le_rapport_sans_identifiant(monkeypatch, fake_db):
    monkeypatch.setenv("RGPD_PURGE", "actif")
    applied = []

    async def fake(now, apply):
        applied.append(apply)
        return Report(stage1=3, stage2=1, skipped=[(910000000000000005, "ticket_ouvert"), (910000000000000006, "banni")],
                      rows={"wallets": 2}, homonyms=4)

    monkeypatch.setattr(purge, "run_once", fake)
    await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert applied == [True]
    inserts = [c for c in fake_db.calls if c[0] == "execute" and "INSERT INTO audit_events" in c[1]]
    assert len(inserts) == 1
    _, sql, args = inserts[0]
    assert "'rgpd'" in sql and "'purge'" in sql and "'site'" in sql and "target_id" not in sql
    assert json.loads(args[0]) == {"etape1": 3, "etape2": 1, "sautes": 2}
    assert "9100000000" not in repr(args)


# ── Alerte ────────────────────────────────────────────────────────────────────

@pytest.fixture
def emitted(monkeypatch):
    seen = []

    async def fake(text, kind=None, fields=(), log_files=(), service="web-api"):
        seen.append((text, kind, list(fields)))

    monkeypatch.setattr(health_watch, "_emit", fake)
    return seen


def _sequence(monkeypatch, outcomes):
    queue = list(outcomes)

    async def fake(now, apply):
        return Report(aborted=queue.pop(0))

    monkeypatch.setattr(purge, "run_once", fake)


async def test_trois_jours_sans_bot_alerte(monkeypatch, fake_db, emitted):
    _sequence(monkeypatch, ["bot", "bot", "bot"])
    for _ in range(3):
        await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert len(emitted) == 1
    assert emitted[0][1] == "rgpd_purge" and KIND_STYLE["rgpd_purge"][1] is False   # jamais de ping
    assert "9100" not in emitted[0][0]


async def test_un_succes_remet_le_compteur_a_zero(monkeypatch, fake_db, emitted):
    _sequence(monkeypatch, ["bot", "bot", None, "bot", "bot"])
    for _ in range(5):
        await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert emitted == []


async def test_exception_alerte_sans_planter(monkeypatch, fake_db, emitted):
    async def boom(now, apply):
        raise RuntimeError("base injoignable")

    monkeypatch.setattr(purge, "run_once", boom)
    report = await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert report.aborted == "erreur" and len(emitted) == 1 and emitted[0][1] == "rgpd_purge"


async def test_membres_en_erreur_alertent_une_fois_sans_identifiant(monkeypatch, fake_db, emitted):
    async def fake(now, apply):
        return Report(stage1=1, skipped=[(910000000000000001, "erreur"), (910000000000000002, "erreur"),
                                         (910000000000000003, "banni")])

    monkeypatch.setattr(purge, "run_once", fake)
    await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert len(emitted) == 1 and emitted[0][1] == "rgpd_purge"
    assert "2 erreur" in emitted[0][0] and "9100" not in repr(emitted[0])


async def test_sans_erreur_pas_d_alerte(monkeypatch, fake_db, emitted):
    async def fake(now, apply):
        return Report(skipped=[(1, "ticket_ouvert"), (2, "banni")])

    monkeypatch.setattr(purge, "run_once", fake)
    await purge_loop.run_and_report(datetime(2026, 12, 8, tzinfo=UTC))
    assert emitted == []


# ── --check ───────────────────────────────────────────────────────────────────

async def test_check_signale_tout(fake_db):
    fake_db.on("information_schema.columns", [
        {"table_name": "warn", "column_name": "user_id"}, {"table_name": "warn", "column_name": "moderator_id"},
        {"table_name": "warn", "column_name": "reviewer_id"}, {"table_name": "nouvelle", "column_name": "x"}])
    fake_db.on("confdeltype", [{"tbl": "lfg_joins", "conname": "c1", "confdeltype": "a"}])
    fake_db.on("select count(*)", lambda sql, *a: 3 if 'FROM "warn"' in sql else 0)
    found = await cli._findings()
    assert await cli._check() == 1
    assert "export : nouvelle" in found and "purge : nouvelle" in found and "purge : warn.reviewer_id" in found
    assert any("lfg_joins.c1" in line for line in found)
    assert any(line.startswith("warn.user_id : 3 ligne(s)") for line in found)


async def test_check_colonne_absente(fake_db):
    fake_db.on("information_schema.columns", [{"table_name": "warn", "column_name": "moderator_id"}])

    def count(sql, *a):
        raise AssertionError(f"colonne absente interrogée : {sql}")

    fake_db.on("select count(*)", count)
    assert "warn.user_id : colonne absente (la migration 063 échouera)" in await cli._findings()


async def test_check_propre_sort_zero(fake_db, capsys):
    fake_db.on("information_schema.columns", [{"table_name": "wallets", "column_name": "user_id"}])
    fake_db.on("select count(*)", 0)
    assert await cli._findings() == []
    assert await cli._check() == 0 and capsys.readouterr().out == ""


# ── Aperçu ────────────────────────────────────────────────────────────────────

def test_apercu_cli(monkeypatch, capsys):
    left = datetime(2024, 11, 1, tzinfo=UTC)
    todo = [Candidate(11, "Xavier", left, 1, False), Candidate(12, None, left, 2, False),
            Candidate(13, None, left, 1, True), Candidate(14, "Bruno", left, 1, False)]
    applied = []

    async def candidates(now):
        return todo

    async def undated():
        return [777, 778]

    async def ask(ids):
        return {14}, set()    # 14 : Discord le dit présent

    async def member(conn, c, apply):
        applied.append(apply)
        if c.user_id == 12:
            raise purge.Skip("mise_ouverte")
        return {"wallets": 2, "user_xp": 3}

    async def noop():
        return None

    @asynccontextmanager
    async def conn():
        yield object()

    monkeypatch.setattr(purge, "candidates", candidates)
    monkeypatch.setattr(purge, "undated_orphans", undated)
    monkeypatch.setattr(purge, "_ask_bot", ask)
    monkeypatch.setattr(purge, "purge_member", member)
    monkeypatch.setattr(database, "init_pool", noop)
    monkeypatch.setattr(database, "close_pool", noop)
    monkeypatch.setattr(database, "get_conn", conn)
    monkeypatch.setenv("RGPD_PURGE", "actif")   # l'aperçu ne tient jamais compte du mode
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)

    assert cli.main(["--purge-apercu"]) == 0
    out = capsys.readouterr().out.splitlines()
    by_id = {line.split()[0]: line for line in out if line.split() and line.split()[0] in {"11", "12", "13", "14"}}
    assert len(by_id) == 4
    assert "Xavier" in by_id["11"] and "2024-11-01" in by_id["11"] and "5" in by_id["11"]
    assert "mise_ouverte" in by_id["12"]
    assert "orphelin" in by_id["13"]
    assert "présent" in by_id["14"]
    assert applied == [False, False, False]   # rien n'est effacé ; le présent n'est même pas essayé
    assert any("777" in line for line in out) and any("778" in line for line in out)


# ── purge_loop elle-même ──────────────────────────────────────────────────────

def _drive(monkeypatch, clock, stop_after, run):
    """Horloge scriptée (dernière valeur répétée) ; le sommeil lève CancelledError au ``stop_after``-ième appel."""
    times = list(clock)
    sleeps = []

    def now():
        return times.pop(0) if len(times) > 1 else times[0]

    async def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= stop_after:
            raise asyncio.CancelledError

    monkeypatch.setattr(purge_loop, "_now", now)
    monkeypatch.setattr(purge_loop, "_sleep", sleep)
    monkeypatch.setattr(purge_loop, "run_and_report", run)
    return sleeps


async def test_un_seul_passage_par_jour(monkeypatch):
    runs = []

    async def run(now):
        runs.append(now)

    t = lambda h, m, s, us=0: datetime(2026, 12, 8, h, m, s, us, tzinfo=PARIS)  # noqa: E731
    # Réveil à 04:29:59.9 (trop tôt) : on reboucle ; puis 04:30:00.1 : un passage ; le reste du jour : rien.
    _drive(monkeypatch, [t(4, 29, 0), t(4, 29, 59, 900000), t(4, 29, 59, 900000), t(4, 30, 0, 100000),
                         t(4, 30, 0, 200000), t(4, 30, 0, 300000), t(4, 30, 1)], 8, run)
    with pytest.raises(asyncio.CancelledError):
        await purge_loop.purge_loop()
    assert len(runs) == 1


async def test_exception_n_arrete_pas_la_boucle(monkeypatch):
    calls = []

    async def run(now):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("boum")

    d1, d2 = datetime(2026, 12, 8, tzinfo=PARIS), datetime(2026, 12, 9, tzinfo=PARIS)
    clock = [d1.replace(hour=4), d1.replace(hour=4, minute=30, second=1),
             d1.replace(hour=4, minute=30, second=2), d2.replace(hour=4, minute=30, second=1)]
    _drive(monkeypatch, clock, 3, run)
    with pytest.raises(asyncio.CancelledError):
        await purge_loop.purge_loop()
    assert len(calls) == 2   # le tour du lendemain a eu lieu malgré l'exception du premier


async def test_cancel_arrete_la_boucle(monkeypatch):
    async def run(now):
        raise asyncio.CancelledError

    d = datetime(2026, 12, 8, tzinfo=PARIS)
    _drive(monkeypatch, [d.replace(hour=4), d.replace(hour=4, minute=30, second=1)], 5, run)
    with pytest.raises(asyncio.CancelledError):
        await purge_loop.purge_loop()
