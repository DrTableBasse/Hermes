"""Rapport hebdomadaire de modération : bornes de semaine, statistiques, embed, envoi unique."""
import asyncio
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.moderation import moderation_report as mr  # noqa: E402

run = asyncio.run


def test_week_bounds_cover_the_seven_days_before_this_monday():
    # mercredi 2 décembre 2026 → semaine du lundi 23 au lundi 30 novembre
    start, end = mr.week_bounds(datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc))
    assert start == date(2026, 11, 23) and end == date(2026, 11, 30)
    # un lundi : la semaine qui vient de se terminer
    start, end = mr.week_bounds(datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc))
    assert start == date(2026, 11, 23) and end == date(2026, 11, 30)


class FakeDb:
    def __init__(self, fetch_map=None, val=None):
        self.calls, self.fetch_map, self.val = [], fetch_map or {}, val

    async def fetch(self, query, *args):
        self.calls.append(("fetch", query, args))
        for key, rows in self.fetch_map.items():
            if key in query:
                return rows
        return []

    async def fetchval(self, query, *args):
        self.calls.append(("fetchval", query, args))
        return self.val


def test_claim_week_is_a_single_insert_that_reports_whether_it_won(monkeypatch):
    db = FakeDb(val=date(2026, 11, 23))
    monkeypatch.setattr(mr, "db_manager", db)
    assert run(mr.claim_week(1, date(2026, 11, 23))) is True
    _, sql, args = db.calls[0]
    assert "ON CONFLICT (guild_id, week_start) DO NOTHING" in sql and "RETURNING" in sql
    assert args == (1, date(2026, 11, 23))
    db.val = None
    assert run(mr.claim_week(1, date(2026, 11, 23))) is False


def test_collect_stats_reads_every_source_for_the_window(monkeypatch):
    db = FakeDb({
        "GROUP BY l.user_id": [{"user_id": 7, "n": 5}],
        "FROM automod_logs": [{"rule": "spam", "n": 4}, {"rule": "mot", "n": 2}],
        "FROM automod_cases": [{"status": "open", "n": 1}, {"status": "lifted", "n": 2}],
        "FROM audit_events": [{"action": "warn", "n": 3}],
        "FROM appeals": [{"status": "accepted", "n": 1}],
        "FROM member_checks": [{"status": "pending", "n": 2}],
    })
    monkeypatch.setattr(mr, "db_manager", db)
    stats = run(mr.collect_stats(1, date(2026, 11, 23), date(2026, 11, 30)))
    assert stats.infractions == {"spam": 4, "mot": 2}
    assert stats.top_members == [(7, 5)]
    assert stats.cases == {"open": 1, "lifted": 2}
    assert stats.sanctions == {"warn": 3}
    assert stats.appeals == {"accepted": 1} and stats.checks == {"pending": 2}
    paris = mr.ZoneInfo("Europe/Paris")
    assert all(c[2][-2:] == (datetime(2026, 11, 23, tzinfo=paris), datetime(2026, 11, 30, tzinfo=paris))
               for c in db.calls)


def test_embed_summarises_and_stays_within_discord_limits():
    stats = mr.ReportStats(
        week_start=date(2026, 11, 23), week_end=date(2026, 11, 30),
        infractions={"spam": 4, "mot": 2}, top_members=[(7, 5), (8, 1)],
        cases={"open": 1, "lifted": 2, "kicked": 1}, sanctions={"warn": 3, "ban": 1},
        appeals={"accepted": 1, "rejected": 2}, checks={"pending": 2, "approved": 5},
    )
    embed = mr.build_embed(stats)
    text = embed.title + " " + " ".join(f"{f.name} {f.value}" for f in embed.fields)
    assert "23/11" in text and "29/11" in text and "30/11" not in text
    assert "acceptée" in text and "en attente" in text
    assert "spam" in text and "<@7>" in text and "5" in text
    assert len(embed) <= 6000 and all(len(f.value) <= 1024 for f in embed.fields)
    assert not embed.description or "@everyone" not in embed.description


def test_empty_week_says_so_instead_of_empty_fields():
    stats = mr.ReportStats(week_start=date(2026, 11, 23), week_end=date(2026, 11, 30))
    embed = mr.build_embed(stats)
    assert all(f.value.strip() for f in embed.fields)
    assert "Aucune" in (embed.description or "") + " ".join(f.value for f in embed.fields)
