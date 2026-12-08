"""Export RGPD : la liste ``rgpd.registry`` contre une base réellement reconstruite.

Les tests sur base réelle ne tournent qu'avec ``HERMES_TEST_DB=1`` (job CI ``db:export``) :
variables PG_HOST, PG_PORT, PG_USER, PG_PASSWORD, PG_DB d'une base JETABLE.
"""
import os

import pytest

import database
from rgpd import registry

live = pytest.mark.skipif(os.getenv("HERMES_TEST_DB") != "1", reason="HERMES_TEST_DB=1 absent")


@pytest.fixture
async def pool():
    await database.init_pool()
    yield
    await database.close_pool()


async def live_columns() -> dict[str, set[str]]:
    columns: dict[str, set[str]] = {}
    for row in await database.fetch(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"):
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
    return columns


@live
async def test_toutes_les_colonnes_sont_classees(pool):
    assert registry.unclassified(await live_columns()) == []


@live
async def test_chaque_requete_s_execute(pool):
    for source in registry.SOURCES:
        await database.fetch(source.sql, 1)


def test_aucun_secret_dans_les_sources():
    for s in registry.SOURCES:
        for column in s.columns:
            assert (s.table, column) not in registry.FORBIDDEN


def test_cles_uniques():
    keys = [(s.file, s.key) for s in registry.SOURCES if s.key != "actions_equipe"]
    assert len(keys) == len(set(keys))


def test_colonne_ou_table_non_classee_signalee():
    columns = {"nouvelle_table": {"user_id"}, "wallets": {"user_id", "balance", "infinite", "nouvelle"}}
    assert registry.unclassified(columns) == ["nouvelle_table", "wallets.nouvelle"]
