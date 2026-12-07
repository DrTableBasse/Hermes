"""Activité des tickets : qui a parlé en dernier, et notification du membre quand le staff répond."""
import asyncio
import os
import re
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import ticket_chat as tc  # noqa: E402
from tests.test_ticket_chat import person, site_embed  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(coro):
    return asyncio.run(coro)


class Db:
    def __init__(self, open_rows, unread=False):
        self.open_rows, self.unread, self.executed, self.fetches = open_rows, unread, [], 0

    async def fetch(self, sql, *a):
        self.fetches += 1
        return self.open_rows

    async def fetchval(self, sql, *a):
        return 1 if self.unread else None

    async def execute(self, sql, *a):
        self.executed.append((sql, a))


class Notifs:
    def __init__(self):
        self.created = []

    async def create(self, user_id, type_, title, description=None, related_id=None):
        self.created.append((user_id, type_, title, description, related_id))


@pytest.fixture
def env(monkeypatch):
    db = Db([{"id": 3, "channel_id": 55, "user_id": 9, "ticket_number": 23}])
    notifs = Notifs()
    monkeypatch.setattr(tc, "db_manager", db)
    monkeypatch.setattr(tc, "notification_manager", notifs)
    tc.invalidate_cache()
    return db, notifs


def msg(channel=55, **kw):
    m = person(**kw)
    m.channel = NS(id=channel)
    m.guild = NS(id=1)
    return m


def test_migration_adds_the_four_columns_idempotently():
    sql = open(os.path.join(ROOT, "db", "migrations", "034_ticket_activity.sql"), encoding="utf-8").read()
    for col in ("last_activity_at", "last_author_is_owner", "last_staff_message_id", "owner_read_message_id"):
        assert re.search(rf"ADD COLUMN IF NOT EXISTS {col}\b", sql), col


def test_a_staff_reply_is_recorded_and_notifies_the_owner(env):
    db, notifs = env
    run(tc.on_ticket_message(msg(mid=100, uid=5, content="On regarde ça")))
    sql, args = db.executed[0]
    assert "UPDATE tickets" in sql and args == (3, False, 100)
    assert notifs.created == [(9, "ticket_reply", "Réponse sur ton ticket #0023", "On regarde ça", 3)]


def test_the_owner_speaking_is_recorded_without_notification(env):
    db, notifs = env
    run(tc.on_ticket_message(msg(mid=101, uid=9, content="Merci")))
    assert db.executed[0][1] == (3, True, 101)
    assert notifs.created == []


def test_a_message_posted_from_the_site_counts_for_its_author(env):
    db, notifs = env
    m = msg(mid=102, name="Hermes", bot=True, embeds=[site_embed("Ricardo", "Salut", "9")], uid=99)
    run(tc.on_ticket_message(m))
    assert db.executed[0][1] == (3, True, 102) and notifs.created == []


def test_no_second_notification_while_the_first_one_is_unread(env):
    db, notifs = env
    db.unread = True
    run(tc.on_ticket_message(msg(mid=103, uid=5)))
    assert db.executed and notifs.created == []


def test_other_channels_and_bot_noise_are_ignored(env):
    db, notifs = env
    run(tc.on_ticket_message(msg(channel=999, uid=5)))
    run(tc.on_ticket_message(msg(name="Hermes", bot=True, uid=99)))
    assert db.executed == [] and notifs.created == []


def test_long_content_is_cut_in_the_notification(env):
    _, notifs = env
    run(tc.on_ticket_message(msg(mid=104, uid=5, content="x" * 500)))
    assert len(notifs.created[0][3]) <= 120


def test_open_tickets_are_cached_until_invalidated(env):
    db, _ = env
    run(tc.on_ticket_message(msg(uid=5)))
    run(tc.on_ticket_message(msg(uid=5)))
    assert db.fetches == 1
    tc.invalidate_cache()
    run(tc.on_ticket_message(msg(uid=5)))
    assert db.fetches == 2


def test_a_database_failure_never_breaks_the_listener(env, monkeypatch):
    class Boom(Db):
        async def execute(self, *a):
            raise RuntimeError("db")

    monkeypatch.setattr(tc, "db_manager", Boom([{"id": 3, "channel_id": 55, "user_id": 9, "ticket_number": 23}]))
    tc.invalidate_cache()
    run(tc.on_ticket_message(msg(uid=5)))  # ne lève pas


def test_the_ticket_cog_listens_to_messages_and_invalidates_the_cache():
    from cogs.system import ticket_manager as tm
    src = open(tm.__file__, encoding="utf-8").read()
    assert "async def on_message" in src and "ticket_chat.on_ticket_message" in src
    assert "ticket_chat.invalidate_cache()" in src  # ouverture
    from utils import ticket_close
    assert "ticket_chat.invalidate_cache()" in open(ticket_close.__file__, encoding="utf-8").read()  # fermeture
