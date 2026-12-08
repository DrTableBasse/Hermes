"""Date de départ des membres (purge RGPD) : mark_left, sync_member et synchro de démarrage."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from utils import member_sync  # noqa: E402
from utils.database import VoiceDataManager  # noqa: E402

POSE_LEFT_AT = ("UPDATE user_voice_data SET left_at = COALESCE(last_seen, updated_at, NOW()) "
                "WHERE is_member = FALSE AND left_at IS NULL")


class FakeDb:
    def __init__(self):
        self.queries = []

    async def execute(self, query, *args):
        self.queries.append(" ".join(query.split()))


def _manager():
    db = FakeDb()
    return VoiceDataManager(db), db


def test_mark_left_pose_left_at():
    manager, db = _manager()
    asyncio.run(manager.mark_left(1))
    assert "left_at = NOW()" in db.queries[0]
    assert "is_member = FALSE" in db.queries[0]


def test_sync_member_efface_left_at_et_purged_at():
    manager, db = _manager()
    asyncio.run(manager.sync_member(1, "a"))
    assert "left_at = NULL" in db.queries[0]
    assert "purged_at = NULL" in db.queries[0]


class FakeGuild:
    def __init__(self, fails=False):
        self.fails = fails
        self.members = [SimpleNamespace(id=1, bot=False, name="a", nick=None, avatar=None)]

    async def chunk(self, cache=True):
        if self.fails:
            raise RuntimeError("chunk impossible")


def test_left_at_pose_apres_synchro_reussie():
    manager, db = _manager()
    asyncio.run(member_sync.sync_members(FakeGuild(), manager))
    assert db.queries[-1] == " ".join(POSE_LEFT_AT.split())


def test_left_at_pas_pose_si_synchro_echoue():
    manager, db = _manager()
    with pytest.raises(RuntimeError):
        asyncio.run(member_sync.sync_members(FakeGuild(fails=True), manager))
    assert all("left_at = COALESCE" not in q for q in db.queries)
