"""Anniversaires : dates, passage quotidien, rôle temporaire et annonce."""
import asyncio
import os
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace as N

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import birthdays, settings  # noqa: E402
from utils.tenure import PARIS  # noqa: E402

CHANNEL_ID, ROLE_ID = 500, 600


def paris(y, m, d, h=10, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=PARIS)


NOW = paris(2026, 12, 6, 12)


def run(factory):
    return asyncio.run(factory())


def http_error(cls=discord.HTTPException, status=500):
    return cls(N(status=status, reason="x"), "x")


class FakeDB:
    def __init__(self):
        self.birthdays = {}  # user -> (day, month, updated_at date)
        self.payouts = {}    # (user, year) -> dict
        self.infinite = set()
        self.gifts = []
        self.notified = []
        self.settings = {}

    async def fetch(self, sql, *args):
        if "FROM birthdays" in sql and "birthday_payouts" not in sql:
            today = args[0]
            return [{"user_id": u, "day": d, "month": m}
                    for u, (d, m, changed) in self.birthdays.items() if changed < today]
        if "announced" in sql:
            year, today = args
            return [{"user_id": u, "amount": p["amount"]} for (u, y), p in self.payouts.items()
                    if y == year and not p["announced"] and p["day"] == today and u in self.birthdays]
        if "role_until <=" in sql:
            return [{"user_id": u, "year": y, "role_id": p["role_id"]} for (u, y), p in self.payouts.items()
                    if p["role_until"] and p["role_until"] <= args[0] and not p["role_removed"]]
        raise AssertionError(sql)

    async def fetchrow(self, sql, user_id, year):
        if "role_given" in sql:
            p = self.payouts[(user_id, year)]
            return {"amount": p["amount"], "role_given": p.get("role_given", False),
                    "notified": p.get("notified", False)}
        assert "birthday_gift" in sql
        self.gifts.append((user_id, year))
        if (user_id, year) in self.payouts:
            return {"status": "already", "amount": self.payouts[(user_id, year)]["amount"]}
        amount = 0 if user_id in self.infinite else 100
        self.payouts[(user_id, year)] = {
            "amount": amount, "announced": False, "day": NOW.date(),
            "role_id": None, "role_until": None, "role_removed": False}
        return {"status": "paid", "amount": amount}

    async def execute(self, sql, *args):
        if "user_notifications" in sql:
            self.notified.append(args[0])
        elif "SET role_id" in sql:
            user_id, year, role_id, until = args
            p = self.payouts[(user_id, year)]
            p.update(role_id=role_id, role_until=p["role_until"] or until)
        elif "SET role_given" in sql:
            self.payouts[args]["role_given"] = True
        elif "SET notified" in sql:
            self.payouts[args]["notified"] = True
        elif "SET role_removed" in sql:
            self.payouts[args]["role_removed"] = True
        elif "SET announced" in sql:
            self.payouts[args]["announced"] = True
        elif "bot_settings" in sql:
            self.settings[args[0]] = args[1]
        else:
            raise AssertionError(sql)


class Role:
    def __init__(self, id, position=1, managed=False, **perms):
        self.id, self.position, self.managed = id, position, managed
        self.permissions = discord.Permissions(**perms)

    def is_default(self):
        return False

    def __ge__(self, other):
        return self.position >= other.position


class Member:
    def __init__(self, id, bot=False):
        self.id, self.bot, self.roles = id, bot, []
        self.mention = f"<@{id}>"
        self.fail_remove = None

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        if self.fail_remove:
            raise self.fail_remove
        if role in self.roles:
            self.roles.remove(role)


class Channel:
    def __init__(self):
        self.sent, self.error = [], None

    async def send(self, content, **kwargs):
        if self.error:
            raise self.error
        self.sent.append((content, kwargs))


class Guild:
    def __init__(self):
        self.channel = Channel()
        self.members = {}
        self.roles = {ROLE_ID: Role(ROLE_ID)}
        self.me = N(top_role=Role(1, position=10))
        self.created = []

    def get_channel(self, cid):
        return self.channel if cid == CHANNEL_ID else None

    def get_member(self, uid):
        return self.members.get(uid)

    def get_role(self, rid):
        return self.roles.get(rid)

    async def create_role(self, **kwargs):
        self.created.append(kwargs)
        role = self.roles[601] = Role(601)
        return role

    def member(self, uid, **kw):
        self.members[uid] = Member(uid, **kw)
        return self.members[uid]


@pytest.fixture
def env(monkeypatch):
    db, guild = FakeDB(), Guild()

    async def mark_infinite(member):
        return member.id in db.infinite

    monkeypatch.setattr(birthdays, "db_manager", db)
    monkeypatch.setattr(birthdays.shop, "mark_infinite", mark_infinite)
    monkeypatch.setattr(settings, "_cache",
                        {"birthday_channel": str(CHANNEL_ID), "birthday_role": str(ROLE_ID)})
    return N(db=db, guild=guild)


def born(env, uid=1, day=6, month=12, changed=date(2026, 1, 1), **kw):
    env.db.birthdays[uid] = (day, month, changed)
    return env.guild.member(uid, **kw)


def day(env, now=NOW):
    run(lambda: birthdays.run_day(env.guild, now))


# ── Dates et messages ────────────────────────────────────────────────────────

@pytest.mark.parametrize("d,m,today,expected", [
    (6, 12, date(2026, 12, 6), True),
    (6, 12, date(2026, 12, 7), False),
    (29, 2, date(2027, 2, 28), True),
    (29, 2, date(2028, 2, 28), False),
    (29, 2, date(2028, 2, 29), True),
    (28, 2, date(2027, 2, 28), True),
    (29, 2, date(2027, 3, 1), False),
])
def test_celebrated_on(d, m, today, expected):
    assert birthdays.celebrated_on(d, m, today) is expected


def test_parse_status_message():
    when = paris(2027, 1, 5, 0, 30)
    assert "enregistr" in birthdays.parse_status_message("ok", when)
    assert "n'existe pas" in birthdays.parse_status_message("invalid", None)
    assert "05/01/2027" in birthdays.parse_status_message("too_soon", when)
    assert "déjà" in birthdays.parse_status_message("unchanged", when)


# ── Passage ──────────────────────────────────────────────────────────────────

def test_nothing_before_ten(env):
    born(env)
    day(env, paris(2026, 12, 6, 9, 59))
    assert env.db.gifts == [] and env.guild.channel.sent == []


def test_full_celebration_once(env):
    member = born(env)
    day(env, paris(2026, 12, 6, 10, 0))
    day(env)
    payout = env.db.payouts[(1, 2026)]
    assert [r.id for r in member.roles] == [ROLE_ID]
    assert payout["role_id"] == ROLE_ID and payout["role_until"] == paris(2026, 12, 7, 10, 0)
    assert env.db.notified == [1] and payout["announced"]
    [(content, kwargs)] = env.guild.channel.sent
    assert "<@1>" in content and "100" in content
    mentions = kwargs["allowed_mentions"]
    assert (mentions.everyone, mentions.roles, mentions.users) == (False, False, [member])


def test_completed_celebration_is_not_replayed(env):
    member = born(env)
    env.db.payouts[(1, 2026)] = {"amount": 100, "announced": True, "day": NOW.date(),
                                 "role_id": None, "role_until": None, "role_removed": False, "role_given": True, "notified": True}
    day(env)
    assert member.roles == [] and env.guild.channel.sent == [] and env.db.notified == []


def test_no_channel_still_gives_role(env, monkeypatch):
    monkeypatch.setattr(settings, "_cache", {"birthday_role": str(ROLE_ID)})
    member = born(env)
    day(env)
    assert member.roles and env.guild.channel.sent == []
    assert env.db.payouts[(1, 2026)]["announced"] is False


def test_failed_send_is_retried_without_second_payment(env):
    born(env)
    env.guild.channel.error = http_error()
    day(env)
    assert env.db.payouts[(1, 2026)]["announced"] is False
    env.guild.channel.error = None
    day(env)
    assert len(env.guild.channel.sent) == 1 and env.db.payouts[(1, 2026)]["announced"]
    assert len(env.db.payouts) == 1 and env.db.notified == [1]


def test_absent_bot_and_same_day_entry_ignored(env):
    env.db.birthdays[2] = (6, 12, date(2026, 1, 1))  # absent du serveur
    born(env, 3, bot=True)
    born(env, 4, changed=NOW.date())
    born(env, 5, day=7)
    day(env)
    assert env.db.gifts == [] and env.guild.channel.sent == []


def test_infinite_wallet_announced_without_coins(env):
    born(env)
    env.db.infinite.add(1)
    day(env)
    [(content, _)] = env.guild.channel.sent
    assert "Pièce" not in content


@pytest.mark.parametrize("role", [
    Role(ROLE_ID, manage_messages=True), Role(ROLE_ID, managed=True), Role(ROLE_ID, position=10)])
def test_unusable_role_skipped(env, role):
    env.guild.roles[ROLE_ID] = role
    member = born(env)
    day(env)
    assert member.roles == [] and env.guild.created == []
    assert env.db.payouts[(1, 2026)]["role_id"] is None and len(env.guild.channel.sent) == 1


@pytest.mark.parametrize("cache", [{}, {"birthday_role": "999"}])
def test_missing_role_is_created_and_saved(env, monkeypatch, cache):
    monkeypatch.setattr(settings, "_cache", dict(cache))
    first, second = born(env, 1), born(env, 2)
    day(env)
    assert len(env.guild.created) == 1
    assert env.guild.created[0]["name"] == "🎂 Anniversaire"
    assert env.guild.created[0]["permissions"] == discord.Permissions.none()
    assert env.db.settings == {"birthday_role": "601"}
    assert [r.id for r in first.roles] == [601] == [r.id for r in second.roles]


def test_role_creation_refused_keeps_coins_and_announcement(env, monkeypatch):
    async def refuse(**kwargs):
        raise http_error(discord.Forbidden, 403)

    monkeypatch.setattr(settings, "_cache", {"birthday_channel": str(CHANNEL_ID)})
    env.guild.create_role = refuse
    born(env)
    day(env)
    assert len(env.guild.channel.sent) == 1 and env.db.notified == [1]


def test_one_failing_member_does_not_block_others(env, monkeypatch):
    born(env, 1)
    born(env, 2)
    real = env.db.fetchrow

    async def fetchrow(sql, user_id, year):
        if user_id == 1:
            raise RuntimeError("base")
        return await real(sql, user_id, year)

    monkeypatch.setattr(env.db, "fetchrow", fetchrow)
    day(env)
    assert list(env.db.payouts) == [(2, 2026)] and len(env.guild.channel.sent) == 1


def test_notification_failure_does_not_block(env, monkeypatch):
    real = env.db.execute

    async def execute(sql, *args):
        if "user_notifications" in sql:
            raise RuntimeError("base")
        await real(sql, *args)

    monkeypatch.setattr(env.db, "execute", execute)
    born(env)
    day(env)
    assert len(env.guild.channel.sent) == 1


def test_role_and_notification_are_retried_after_payment(env, monkeypatch):
    born(env)
    member = env.guild.get_member(1)
    real_add, real_execute, broken = member.add_roles, env.db.execute, {"on": True}

    async def add_roles(*args, **kwargs):
        if broken["on"]:
            raise http_error()
        await real_add(*args, **kwargs)

    async def execute(sql, *args):
        if broken["on"] and "user_notifications" in sql:
            raise RuntimeError("base")
        await real_execute(sql, *args)

    monkeypatch.setattr(member, "add_roles", add_roles)
    monkeypatch.setattr(env.db, "execute", execute)
    day(env)
    until = env.db.payouts[(1, 2026)]["role_until"]
    assert env.db.notified == [] and not env.db.payouts[(1, 2026)].get("role_given")
    broken["on"] = False
    day(env)
    day(env)
    row = env.db.payouts[(1, 2026)]
    assert row["role_given"] and row["role_until"] == until and env.db.notified == [1]


# ── Retrait du rôle ──────────────────────────────────────────────────────────

def expire(env, role_id=ROLE_ID, uid=1, until=None):
    env.db.payouts[(uid, 2026)] = {
        "amount": 100, "announced": True, "day": NOW.date(), "role_id": role_id,
        "role_until": until or birthdays.discord.utils.utcnow() - timedelta(minutes=1),
        "role_removed": False}


def remove(env):
    run(lambda: birthdays.remove_expired_roles(env.guild))
    return env.db.payouts[(1, 2026)]["role_removed"]


def test_expired_role_removed(env):
    member = env.guild.member(1)
    member.roles.append(env.guild.roles[ROLE_ID])
    expire(env)
    assert remove(env) is True and member.roles == []


def test_role_not_yet_expired_kept(env):
    env.guild.member(1)
    expire(env, until=birthdays.discord.utils.utcnow() + timedelta(hours=1))
    assert remove(env) is False


@pytest.mark.parametrize("member_here,role_id", [(False, ROLE_ID), (True, 999)])
def test_gone_member_or_role_marked(env, member_here, role_id):
    if member_here:
        env.guild.member(1)
    expire(env, role_id=role_id)
    assert remove(env) is True


def test_http_failure_is_retried_later(env):
    member = env.guild.member(1)
    member.fail_remove = http_error()
    expire(env)
    assert remove(env) is False
    member.fail_remove = None
    assert remove(env) is True


# ── Cog ──────────────────────────────────────────────────────────────────────

def test_commands_are_toggleable():
    from cogs.system.birthdays import Birthdays
    from utils.command_manager import toggleable_names

    names = toggleable_names(Birthdays.__cog_app_commands__)
    assert set(names) == {"anniversaire definir", "anniversaire retirer", "anniversaire voir"}


def test_concurrent_passes_pay_and_announce_once(env, monkeypatch):
    from cogs.system import birthdays as cog_module

    monkeypatch.setenv("GUILD_ID", "1")
    monkeypatch.setattr(cog_module.discord.utils, "utcnow", lambda: NOW)
    env.guild.unavailable, env.guild.chunked = False, True
    born(env)
    real = env.guild.channel.send

    async def slow_send(content, **kwargs):
        await asyncio.sleep(0)
        await real(content, **kwargs)

    env.guild.channel.send = slow_send
    cog = cog_module.Birthdays(N(get_guild=lambda _: env.guild))

    async def both():
        await asyncio.gather(cog.run_pass(), cog.run_pass())

    run(both)
    assert len(env.guild.channel.sent) == 1 and len(env.db.payouts) == 1


def test_announcement_sent_before_a_crash_is_not_sent_again(env, monkeypatch):
    born(env)
    member = env.guild.get_member(1)

    async def history(**kwargs):
        yield N(author=N(id=env.guild.me.id), content=f"🎂 Joyeux anniversaire {member.mention} !")

    monkeypatch.setattr(env.guild.channel, "history", history, raising=False)
    monkeypatch.setattr(env.guild.me, "id", 999, raising=False)
    day(env)
    assert env.guild.channel.sent == [] and env.db.payouts[(1, 2026)]["announced"]


def test_the_daily_pass_runs_at_ten_sharp():
    from cogs.system.birthdays import Birthdays

    [at] = Birthdays.daily_pass.time
    assert (at.hour, at.minute, at.second, str(at.tzinfo)) == (10, 0, 0, "Europe/Paris")
