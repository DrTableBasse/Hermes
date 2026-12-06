"""Cog d'ancienneté : enregistrement des arrivées, rattrapage, paliers et félicitations."""
import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace as N

import pytest

from cogs.community import tenure as tenure_module
from utils.core import settings

TODAY = date(2026, 12, 5)
CHANNEL_ID = 500


def run(scenario):
    return asyncio.run(scenario())


def dt(year, month=1, day=10):
    return datetime(year, month, day, 12, tzinfo=timezone.utc)


class FakeDB:
    """Modèle des trois tables touchées, avec les conflits de clés primaires."""

    def __init__(self):
        self.tenure = {}       # user_id → (joined_at, source)
        self.milestones = {}   # (user_id, years) → announced
        self.markers = set()
        self.fail_backfill = False

    async def execute(self, sql, *args):
        assert "INSERT INTO member_tenure" in sql and "ON CONFLICT (user_id) DO NOTHING" in sql
        assert "'join_event'" in sql
        user_id, joined_at = args
        self.tenure.setdefault(user_id, (joined_at, "join_event"))

    async def fetch(self, sql, *args):
        if "INSERT INTO member_tenure" in sql:
            if self.fail_backfill:
                raise RuntimeError("base indisponible")
            assert "unnest" in sql and "'discord_backfill'" in sql and "DO NOTHING" in sql
            inserted = []
            for user_id, joined_at in zip(*args):
                if user_id not in self.tenure:
                    self.tenure[user_id] = (joined_at, "discord_backfill")
                    inserted.append({"user_id": user_id})
            return inserted
        if "INSERT INTO tenure_milestones" in sql:
            # Un seul ordre SQL : paliers + marqueur du premier passage (même transaction).
            assert "INSERT INTO bot_settings" in sql and "tenure_milestones_seeded" in sql
            assert "ON CONFLICT (user_id, years) DO NOTHING" in sql
            announced = "tenure_milestones_seeded" in self.markers
            self.markers.add("tenure_milestones_seeded")
            rows = []
            for user_id, years in zip(*args):
                if (user_id, years) not in self.milestones:
                    self.milestones[(user_id, years)] = announced
                    rows.append({"user_id": user_id, "years": years, "announced": announced})
            return rows
        assert "FROM member_tenure" in sql
        return [{"user_id": u, "joined_at": self.tenure[u][0]} for u in args[0] if u in self.tenure]


class FakeChannel:
    def __init__(self, fail_for=()):
        self.id, self.sent, self.fail_for = CHANNEL_ID, [], fail_for

    async def send(self, content, **kwargs):
        if any(name in content for name in self.fail_for):
            raise RuntimeError("envoi refusé")
        self.sent.append((content, kwargs))


class FakeGuild:
    def __init__(self):
        self.members, self.unavailable, self.chunked = [], False, True
        self.channel = FakeChannel()
        self.channels = [self.channel]

    def get_channel(self, channel_id):
        return self.channel if channel_id == self.channel.id else None

    def get_member(self, user_id):
        return next((m for m in self.members if m.id == user_id), None)

    def member(self, id, joined_at, bot=False):
        m = N(id=id, bot=bot, joined_at=joined_at, display_name=f"membre{id}", guild=self)
        self.members.append(m)
        return m


class FakeEngine:
    def __init__(self):
        self.evaluated = []

    async def evaluate_member(self, member):
        self.evaluated.append(member.id)


@pytest.fixture
def env(monkeypatch):
    db, guild, engine = FakeDB(), FakeGuild(), FakeEngine()
    monkeypatch.setattr(tenure_module, "db_manager", db)
    monkeypatch.setattr(tenure_module, "paris_today", lambda: TODAY)
    monkeypatch.setattr(settings, "_cache", {"achievements_channel": str(CHANNEL_ID)})
    bot = N(get_guild=lambda _: guild, get_cog=lambda name: engine if name == "RoleEngine" else None)
    return N(db=db, guild=guild, engine=engine, cog=tenure_module.Tenure(bot))


# ── Enregistrement ───────────────────────────────────────────────────────────

def test_record_join_never_overwrites(env):
    env.db.tenure[7] = (dt(2021), "discord_backfill")
    member = env.guild.member(7, dt(2026))
    run(lambda: env.cog.record_join(member))
    assert env.db.tenure[7] == (dt(2021), "discord_backfill")


def test_record_join_stores_new_member(env):
    member = env.guild.member(8, dt(2026))
    run(lambda: env.cog.on_member_join(member))
    assert env.db.tenure[8] == (dt(2026), "join_event")


def test_record_join_ignores_bots(env):
    member = env.guild.member(9, dt(2026), bot=True)
    run(lambda: env.cog.record_join(member))
    assert env.db.tenure == {}


def test_join_listener_never_raises(env, monkeypatch):
    async def boom(*a):
        raise RuntimeError("base indisponible")

    monkeypatch.setattr(env.db, "execute", boom)
    member = env.guild.member(8, dt(2026))
    run(lambda: env.cog.on_member_join(member))


def test_backfill_inserts_missing_only(env):
    env.db.tenure[1] = (dt(2021), "join_event")
    env.guild.member(1, dt(2025))
    env.guild.member(2, dt(2024))
    env.guild.member(3, dt(2024), bot=True)
    env.guild.member(4, None)
    assert run(lambda: env.cog.backfill(env.guild)) == 1
    assert env.db.tenure == {1: (dt(2021), "join_event"), 2: (dt(2024), "discord_backfill")}


# ── Paliers ──────────────────────────────────────────────────────────────────

def test_first_pass_is_silent(env):
    env.guild.member(1, dt(2023))
    env.db.tenure[1] = (dt(2023), "discord_backfill")
    new = run(lambda: env.cog.process_milestones(env.guild))
    assert sorted(new) == [(1, 1), (1, 2), (1, 3)]
    assert env.db.milestones == {(1, 1): False, (1, 2): False, (1, 3): False}
    assert env.guild.channel.sent == [] and env.engine.evaluated == []
    assert "tenure_milestones_seeded" in env.db.markers


def test_later_pass_announces_once(env):
    env.db.markers.add("tenure_milestones_seeded")
    env.guild.member(1, dt(2026))  # revenu : la date en base fait foi
    env.db.tenure[1] = (dt(2024, 12, 5), "discord_backfill")
    env.db.milestones[(1, 1)] = False

    async def scenario():
        first = await env.cog.process_milestones(env.guild)
        second = await env.cog.process_milestones(env.guild)
        return first, second

    first, second = run(scenario)
    assert first == [(1, 2)] and second == []
    assert env.db.milestones[(1, 2)] is True
    [(content, kwargs)] = env.guild.channel.sent
    assert content == "🎉 **membre1** fête ses **2 ans** sur SaucisseLand !"
    mentions = kwargs["allowed_mentions"]
    assert (mentions.everyone, mentions.users, mentions.roles) == (False, False, False)
    assert env.engine.evaluated == [1]


def test_several_milestones_give_one_message_with_the_highest(env):
    env.db.markers.add("tenure_milestones_seeded")
    env.guild.member(1, dt(2023))
    env.db.tenure[1] = (dt(2023), "discord_backfill")
    assert len(run(lambda: env.cog.process_milestones(env.guild))) == 3
    [(content, _)] = env.guild.channel.sent
    assert "3 ans" in content


def test_no_channel_records_without_message(env, monkeypatch):
    monkeypatch.setattr(settings, "_cache", {})
    env.db.markers.add("tenure_milestones_seeded")
    env.guild.member(1, dt(2025))
    env.db.tenure[1] = (dt(2025), "join_event")
    assert run(lambda: env.cog.process_milestones(env.guild)) == [(1, 1)]
    assert env.guild.channel.sent == []
    assert env.engine.evaluated == [1]  # le rôle ne dépend pas de l'annonce


def test_send_failure_does_not_stop_the_others(env):
    env.db.markers.add("tenure_milestones_seeded")
    env.guild.channel.fail_for = ("membre1",)
    for user_id in (1, 2):
        env.guild.member(user_id, dt(2025))
        env.db.tenure[user_id] = (dt(2025), "join_event")
    run(lambda: env.cog.process_milestones(env.guild))
    assert ["membre2" in c for c, _ in env.guild.channel.sent] == [True]
    assert env.engine.evaluated == [1, 2]


def test_no_recorded_member_does_not_set_marker(env):
    env.guild.member(1, dt(2023))
    assert run(lambda: env.cog.process_milestones(env.guild)) == []
    assert env.db.markers == set()


def test_first_pass_sets_marker_even_without_any_milestone(env):
    env.guild.member(1, dt(2026))
    env.db.tenure[1] = (dt(2026), "join_event")
    run(lambda: env.cog.process_milestones(env.guild))
    assert "tenure_milestones_seeded" in env.db.markers


# ── Passage complet ──────────────────────────────────────────────────────────

def test_run_pass_backfills_then_processes(env):
    env.guild.member(1, dt(2023))
    run(env.cog.run_pass)
    assert env.db.tenure[1] == (dt(2023), "discord_backfill")
    assert (1, 3) in env.db.milestones


def test_run_pass_skips_milestones_when_backfill_fails(env):
    env.db.fail_backfill = True
    env.guild.member(1, dt(2023))
    env.db.tenure[1] = (dt(2023), "join_event")
    run(env.cog.run_pass)  # jamais propagé
    assert env.db.milestones == {} and env.db.markers == set()


@pytest.mark.parametrize("attribute, value", [("unavailable", True), ("chunked", False)])
def test_run_pass_skips_unavailable_or_partial_guild(env, attribute, value):
    setattr(env.guild, attribute, value)
    env.guild.member(1, dt(2023))
    run(env.cog.run_pass)
    assert env.db.tenure == {} and env.db.markers == set()


def test_run_pass_without_guild(env):
    env.cog.bot.get_guild = lambda _: None
    run(env.cog.run_pass)
    assert env.db.tenure == {}


def test_loop_runs_daily_at_five_past_midnight_paris():
    [at] = tenure_module.Tenure.daily_pass.time
    assert (at.hour, at.minute, str(at.tzinfo)) == (0, 5, "Europe/Paris")


# ── Reconnexion ──────────────────────────────────────────────────────────────

def test_on_ready_runs_the_pass_again(env, monkeypatch):
    env.guild.member(1, dt(2023))

    async def scenario():
        ready = asyncio.Event()
        ready.set()
        monkeypatch.setattr(settings, "ready", ready)
        assert ("on_ready", env.cog.on_ready) in env.cog.get_listeners()
        await env.cog.on_ready()

    run(scenario)
    assert 1 in env.db.tenure and (1, 3) in env.db.milestones


def test_on_ready_waits_for_settings(env, monkeypatch):
    env.guild.member(1, dt(2023))

    async def scenario():
        ready = asyncio.Event()
        monkeypatch.setattr(settings, "ready", ready)
        task = asyncio.create_task(env.cog.on_ready())
        await asyncio.sleep(0)
        assert env.db.tenure == {}
        ready.set()
        await task

    run(scenario)
    assert 1 in env.db.tenure
