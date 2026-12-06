"""Rappels de tickets automod et alerte anti-raid."""
import asyncio
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.moderation import automod as am  # noqa: E402
from utils.moderation import automod_store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

run = asyncio.run


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


async def find(guild, user_id):
    return guild.get_member(user_id)


def make(monkeypatch, cases, channel=True, member=True):
    state = Obj(alerts=[], touched=[], closed=[], released=[])

    async def due(hours):
        return cases

    async def touch(i):
        state.touched.append(i)

    async def close(i, by, decision):
        state.closed.append((i, decision))

    async def alert(guild, text, **kw):
        state.alerts.append(text)

    monkeypatch.setattr(automod_store, "cases_due_reminder", due)
    monkeypatch.setattr(automod_store, "touch_reminder", touch)
    monkeypatch.setattr(automod_store, "close_case", close)
    monkeypatch.setattr(am, "send_alert", alert)

    async def release(guild, member, cfg, locked=()):
        state.released.append(member.mention)
        state.released_locks = list(locked)

    monkeypatch.setattr(am.automod_actions, "release_mute", release)
    monkeypatch.setattr(am.automod_actions, "find_member", find)
    guild = Obj(id=1,
                get_channel=lambda i: Obj(mention="<#555>") if channel else None,
                get_member=lambda i: Obj(mention="<@7>") if member else None)
    cog = am.AutomodCog(Obj(guilds=[guild]))
    cog._configs[1] = AutomodConfig.default()
    return cog, guild, state


CASE = {"id": 4, "guild_id": 1, "user_id": 7, "ticket_channel_id": 555, "locked_channel_ids": [12]}


def test_due_case_gets_alert_and_reminder_touched(monkeypatch):
    cog, guild, st = make(monkeypatch, [CASE])
    run(cog._process_reminders(guild, AutomodConfig.default()))
    assert len(st.alerts) == 1 and "<#555>" in st.alerts[0] and "<@7>" in st.alerts[0]
    assert st.touched == [4] and st.closed == []


def test_deleted_ticket_channel_closes_case_without_alert(monkeypatch):
    cog, guild, st = make(monkeypatch, [CASE], channel=False)
    run(cog._process_reminders(guild, AutomodConfig.default()))
    assert st.closed == [(4, "closed")] and st.alerts == []


def test_member_who_left_closes_case_and_says_so(monkeypatch):
    cog, guild, st = make(monkeypatch, [CASE], member=False)
    run(cog._process_reminders(guild, AutomodConfig.default()))
    assert st.closed == [(4, "closed")] and len(st.alerts) == 1 and "parti" in st.alerts[0]


def test_other_guild_cases_ignored(monkeypatch):
    cog, guild, st = make(monkeypatch, [dict(CASE, guild_id=2)])
    run(cog._process_reminders(guild, AutomodConfig.default()))
    assert st.alerts == [] and st.touched == []


def _joiner(age_days):
    created = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age_days)
    return Obj(created_at=created, guild=Obj(id=1))


def test_raid_alert_once_for_eight_new_accounts(monkeypatch):
    cog, guild, st = make(monkeypatch, [])

    async def scenario():
        for _ in range(12):
            await cog.on_member_join(Obj(created_at=_joiner(1).created_at, guild=guild))

    run(scenario())
    assert len(st.alerts) == 1 and "8" in st.alerts[0]


def test_raid_ignores_old_accounts(monkeypatch):
    cog, guild, st = make(monkeypatch, [])

    async def scenario():
        for _ in range(20):
            await cog.on_member_join(Obj(created_at=_joiner(400).created_at, guild=guild))

    run(scenario())
    assert st.alerts == []


def test_deleted_ticket_channel_releases_the_mute_before_closing(monkeypatch):
    cog, guild, st = make(monkeypatch, [CASE], channel=False)
    run(cog._process_reminders(guild, AutomodConfig.default()))
    assert st.released == ["<@7>"] and st.closed == [(4, "closed")] and st.released_locks == [12]
