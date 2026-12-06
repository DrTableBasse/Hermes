"""Événements : heures, validation, rappels dus, présences et compte rendu (logique pure)."""
import asyncio
import os
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace as N

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from utils.community import community_events as ce  # noqa: E402
from utils.community.tenure import PARIS  # noqa: E402


def paris(d, h=12, mi=0, m=12, y=2026):
    return datetime(y, m, d, h, mi, tzinfo=PARIS)


NOW = paris(6)
START = paris(10, 21)
END = START + timedelta(hours=2)
H, MIN = timedelta(hours=1), timedelta(minutes=1)


@pytest.mark.parametrize("date, hour, expected", [
    ("10/12/2026", "21:00", START),
    ("10/12", "21h00", START),
    ("10/12", "21h", START),
    ("02/01", "20:30", paris(2, 20, 30, m=1, y=2027)),  # sans année : prochaine occurrence
    ("31/02", "20:00", None),
    ("10/12", "25:00", None),
    ("demain", "20:00", None),
])
def test_parse_when_is_paris_time(date, hour, expected):
    assert ce.parse_when(date, hour, NOW) == expected


def check(**changes):
    values = dict(title="Soirée", description="", starts_at=START, minutes=120, capacity=None,
                  now=NOW, max_minutes=240)
    values.update(changes)
    return ce.validate(**values)


@pytest.mark.parametrize("changes", [
    {}, {"minutes": 15}, {"minutes": 240}, {"capacity": 1}, {"capacity": 99},
    {"starts_at": NOW + timedelta(days=30)},
])
def test_valid(changes):
    assert check(**changes) is None


@pytest.mark.parametrize("changes", [
    {"title": "  "}, {"title": "x" * 101}, {"description": "x" * 1001},
    {"minutes": 14}, {"minutes": 241}, {"minutes": 90, "max_minutes": 60},
    {"starts_at": NOW}, {"starts_at": NOW + timedelta(days=30, minutes=1)},
    {"capacity": 0}, {"capacity": 100},
])
def test_invalid(changes):
    assert check(**changes)


def signup(user, answer="yes", signed=NOW, yes=None):
    return {"user_id": user, "answer": answer, "signed_at": signed,
            "yes_at": (yes or signed) if answer == "yes" else None}


def due(now, signups, sent=()):
    return sorted(ce.due_reminders(START, END, signups, set(sent), now))


def test_reminder_windows():
    people = [signup(1), signup(2, "maybe")]
    assert due(START - 25 * H, people) == []
    assert due(START - 24 * H, people) == [(1, "day")]
    assert due(START - H, people) == [(1, "hour"), (2, "hour")]
    assert due(START, people) == [(1, "start")]
    assert due(END, people) == []


def test_reminder_sent_once_and_missed_window_never_replayed():
    people = [signup(1)]
    assert due(START - 23 * H, people, [(1, "day")]) == []
    assert due(START - 30 * MIN, people) == [(1, "hour")]  # la veille est manquée : pas envoyée


def test_signup_after_a_reminder_time_skips_it():
    late = signup(1, signed=START - 23 * H)
    assert due(START - 22 * H, [late]) == []
    assert due(START - H, [late]) == [(1, "hour")]
    last = signup(2, signed=START - 30 * MIN)
    assert due(START - 29 * MIN, [last]) == []
    assert due(START, [last]) == [(2, "start")]


def test_maybe_turned_yes_late_gets_no_day_reminder():
    changed = signup(1, signed=START - 48 * H, yes=START - 2 * H)
    assert due(START - 2 * H, [changed]) == []
    assert due(START - H, [changed]) == [(1, "hour")]


def presence(user, joined, left=None):
    return {"user_id": user, "joined_at": joined, "left_at": left}


def test_attendance_is_cumulated_clipped_to_the_slot():
    rows = [
        presence(1, START, START + 6 * MIN), presence(1, START + 30 * MIN, START + 34 * MIN),  # 10 min
        presence(2, START, START + 9 * MIN),                                                    # 9 min
        presence(3, START - 25 * MIN, START + 5 * MIN),                                         # 5 min utiles
        presence(4, END - 20 * MIN, None),                                                      # jusqu'à la clôture
    ]
    report = ce.build_report(rows, {1, 2, 5}, START, END, END + H)
    assert report["attended"] == [4, 1]
    assert report["yes_total"] == 3 and report["yes_attended"] == 1
    assert report["duration_seconds"] == 7200


def test_peak_counts_simultaneous_people():
    rows = [
        presence(1, START, START + 20 * MIN),
        presence(2, START + 10 * MIN, START + 30 * MIN),
        presence(3, START + 20 * MIN, START + 40 * MIN),  # arrive quand 1 part : pas trois
    ]
    assert ce.build_report(rows, set(), START, END, END)["peak"] == 2


def test_closed_before_start_has_empty_report():
    report = ce.build_report([presence(1, START - 20 * MIN, START - 5 * MIN)], {1}, START, END, START - 5 * MIN)
    assert report == {"attended": [], "yes_total": 1, "yes_attended": 0, "peak": 0, "duration_seconds": 0}


def test_report_text():
    text = ce.report_text({"attended": [4, 1], "yes_total": 3, "yes_attended": 1, "peak": 2,
                           "duration_seconds": 7500})
    for part in ("**2** venus", "<@4>", "<@1>", "**1** sur **3**", "Pic : **2**", "2 h 05"):
        assert part in text
    long = ce.report_text({"attended": list(range(10 ** 17, 10 ** 17 + 400)), "yes_total": 0,
                           "yes_attended": 0, "peak": 400, "duration_seconds": 60})
    assert len(long) <= 4000 and "autres" in long


def test_mention_batches_stay_under_2000_characters():
    ids = list(range(10 ** 18, 10 ** 18 + 250))
    batches = ce.mention_batches(ids)
    assert [i for batch in batches for i in batch] == ids
    assert all(len(" ".join(f"<@{i}>" for i in batch)) <= 1900 for batch in batches)
    assert ce.mention_batches([]) == []


class RightsDB:
    def __init__(self, granted):
        self.granted = granted

    async def fetchval(self, sql, permission, roles):
        assert "site_permissions" in sql and permission == "events.manage"
        return 1 if set(roles) & self.granted else None


@pytest.mark.parametrize("owner, admin, roles, expected", [
    (True, False, [], True), (False, True, [50], True), (False, False, [7], True), (False, False, [8], False),
])
def test_events_right(monkeypatch, owner, admin, roles, expected):
    monkeypatch.setattr(ce, "db_manager", RightsDB({7}))
    monkeypatch.setattr(ce.settings, "get_role", lambda guild, key: N(id=50))
    member = N(id=1 if owner else 2, guild=N(owner_id=1), roles=[N(id=r) for r in roles + ([50] if admin else [])])
    assert asyncio.run(ce.has_events_right(member)) is expected
