"""Tâche du rapport hebdomadaire : heure d'envoi, envoi unique, reprise après échec."""
import asyncio
import os
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402

from cogs.moderation import mod_report  # noqa: E402
from utils.moderation import moderation_report  # noqa: E402

run = asyncio.run


class Channel:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send(self, **kw):
        if self.fail:
            raise discord.HTTPException(NS(status=500, reason="x"), "boom")
        self.sent.append(kw)


def make(monkeypatch, channel, claim=True):
    st = NS(claimed=[], released=[], stats_calls=[])

    async def claim_week(gid, week):
        st.claimed.append(week)
        return claim

    async def release_week(gid, week):
        st.released.append(week)

    async def collect(gid, start, end):
        st.stats_calls.append((gid, start, end))
        return moderation_report.ReportStats(start, end)

    monkeypatch.setattr(moderation_report, "claim_week", claim_week)
    monkeypatch.setattr(moderation_report, "release_week", release_week)
    monkeypatch.setattr(moderation_report, "collect_stats", collect)

    async def find_channel(guild):
        return channel

    guild = NS(id=1)
    bot = NS(guilds=[guild], get_guild=lambda i: guild)
    cog = mod_report.ModerationReportCog.__new__(mod_report.ModerationReportCog)
    cog.bot = bot
    cog._find_channel = find_channel
    cog._warned, cog._blocked_until = set(), {}
    return cog, st


def paris(y, m, d, h):  # décembre / novembre : UTC+1
    return datetime(y, m, d, h - 1, 0, tzinfo=timezone.utc)


def test_nothing_is_sent_before_monday_nine(monkeypatch):
    ch = Channel()
    cog, st = make(monkeypatch, ch)
    run(cog.run_due(paris(2026, 11, 30, 8)))
    assert st.claimed == [] and ch.sent == []


def test_a_missed_monday_is_caught_up_later_in_the_week(monkeypatch):
    ch = Channel()
    cog, st = make(monkeypatch, ch)
    run(cog.run_due(paris(2026, 12, 2, 12)))
    assert st.claimed == [date(2026, 11, 23)] and len(ch.sent) == 1


def test_monday_after_nine_sends_once(monkeypatch):
    ch = Channel()
    cog, st = make(monkeypatch, ch)
    run(cog.run_due(paris(2026, 11, 30, 9)))
    assert st.claimed == [date(2026, 11, 23)] and len(ch.sent) == 1
    assert st.stats_calls == [(1, date(2026, 11, 23), date(2026, 11, 30))]
    assert ch.sent[0]["allowed_mentions"].users is False or ch.sent[0]["allowed_mentions"].users == []


def test_already_claimed_week_sends_nothing(monkeypatch):
    ch = Channel()
    cog, st = make(monkeypatch, ch, claim=False)
    run(cog.run_due(paris(2026, 11, 30, 10)))
    assert ch.sent == [] and st.stats_calls == []


def test_failed_send_releases_the_week_for_a_retry(monkeypatch):
    ch = Channel(fail=True)
    cog, st = make(monkeypatch, ch)
    run(cog.run_due(paris(2026, 11, 30, 10)))
    assert st.released == [date(2026, 11, 23)]


def test_no_channel_releases_without_crashing(monkeypatch):
    cog, st = make(monkeypatch, None)
    run(cog.run_due(paris(2026, 11, 30, 10)))
    assert st.released == [date(2026, 11, 23)]


def test_missing_channel_warns_once_per_week_and_waits_an_hour(monkeypatch, caplog):
    cog, st = make(monkeypatch, None)
    t0 = paris(2026, 12, 2, 12)
    with caplog.at_level("WARNING"):
        run(cog.run_due(t0))
        run(cog.run_due(t0.replace(minute=15)))      # dans l'heure : aucun nouvel essai
        run(cog.run_due(t0.replace(hour=t0.hour + 2)))  # plus tard : réessaie sans reprévenir
    assert len(st.claimed) == 2 and len(st.released) == 2
    assert sum("aucun salon" in r.message for r in caplog.records) == 1


def test_persistent_failure_logs_the_trace_once_then_retries_hourly(monkeypatch, caplog):
    cog, st = make(monkeypatch, Channel(fail=True))
    t0 = paris(2026, 12, 2, 12)
    with caplog.at_level("WARNING"):
        run(cog.run_due(t0))
        run(cog.run_due(t0.replace(hour=t0.hour + 2)))
    assert len(st.claimed) == 2
    assert sum(1 for r in caplog.records if r.exc_info) == 1


def test_report_command_is_for_the_staff_like_the_buttons(monkeypatch):
    cog, st = make(monkeypatch, Channel())
    monkeypatch.setattr(mod_report.automod_actions, "is_staff", lambda m: False)

    async def enabled(name, guild_id, use_cache=True):
        return True

    monkeypatch.setattr("utils.access.command_manager.CommandStatusManager.get", enabled)
    sent = []

    class Resp:
        async def send_message(self, text=None, **kw):
            sent.append(text)

    inter = NS(user=NS(), guild=NS(id=1), guild_id=1, command=NS(name="rapport", qualified_name="moderation rapport"), response=Resp())
    run(cog.rapport.callback(cog, inter))
    assert sent and "staff" in sent[0].lower() and st.stats_calls == []
