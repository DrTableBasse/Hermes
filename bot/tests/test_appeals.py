"""Contestation : base, ouverture par /contester, décision du staff, effet sur les strikes."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402

from utils.moderation import appeal_actions as aa  # noqa: E402
from utils.moderation import appeal_store as store  # noqa: E402
from utils.moderation import automod_store  # noqa: E402

run = asyncio.run


class FakeDb:
    def __init__(self, row=None, val=None, rows=None):
        self.calls, self.row, self.val, self.rows = [], row, val, rows or []

    async def fetchrow(self, q, *a):
        self.calls.append(("fetchrow", q, a))
        return self.row

    async def fetchval(self, q, *a):
        self.calls.append(("fetchval", q, a))
        return self.val

    async def fetch(self, q, *a):
        self.calls.append(("fetch", q, a))
        return self.rows

    async def execute(self, q, *a):
        self.calls.append(("execute", q, a))


@pytest.fixture
def db(monkeypatch):
    d = FakeDb()
    monkeypatch.setattr(store, "db_manager", d)
    monkeypatch.setattr(automod_store, "db_manager", d)
    return d


# ── base ────────────────────────────────────────────────────────────────────

def test_open_appeal_relies_on_the_unique_index_and_returns_none_on_conflict(db):
    db.val = None
    assert run(store.open_appeal(1, 2, 3, "motif")) is None
    sql = db.calls[0][1]
    assert "ON CONFLICT" in sql and "DO NOTHING" in sql and "RETURNING id" in sql
    db.val = 9
    assert run(store.open_appeal(1, 2, 3, "motif")) == 9


def test_reason_is_truncated_before_storage(db):
    db.val = 1
    run(store.open_appeal(1, 2, 3, "x" * 5000))
    assert len(db.calls[0][2][3]) <= 1000


def test_decide_only_touches_open_appeals_and_reports_whether_it_won(db):
    db.val = 4
    assert run(store.decide(4, "accepted", "Alice")) is True
    assert "status = 'open'" in db.calls[0][1] and "RETURNING" in db.calls[0][1]
    db.val = None
    assert run(store.decide(4, "rejected", "Alice")) is False
    with pytest.raises(ValueError):
        run(store.decide(4, "maybe", "Alice"))


def test_an_accepted_appeal_resets_the_strike_count(db):
    run(automod_store.count_strikes(1, 2, 7))
    sql = db.calls[0][1]
    assert "FROM appeals" in sql and "'accepted'" in sql


# ── ouverture ───────────────────────────────────────────────────────────────

class Tickets:
    def __init__(self, result):
        self.result, self.kwargs = result, None

    async def create_ticket_channel(self, guild, member, subject, description, **kw):
        self.kwargs = kw
        return self.result


def env(monkeypatch, *, existing=None, ticket=True, opened=5, grounds=True):
    st = NS(opened=[], dms=[])

    async def get_open(g, u):
        return existing

    async def open_appeal(g, u, ch, reason):
        st.opened.append((g, u, ch, reason))
        return opened

    async def recent(g, u, days, limit=10):
        return []

    async def warns(uid):
        return []

    async def has_grounds(g, u):
        return grounds

    monkeypatch.setattr(aa, "has_something_to_appeal", has_grounds)
    monkeypatch.setattr(aa.store, "get_open", get_open)
    monkeypatch.setattr(aa.store, "open_appeal", open_appeal)
    monkeypatch.setattr(aa.automod_store, "recent_infractions", recent)
    monkeypatch.setattr(aa.warn_manager, "get_user_warns", warns)
    deleted = []

    async def delete(reason=None):
        deleted.append(reason)

    st.deleted = deleted
    channel = NS(id=77, mention="#t", delete=delete)
    tickets = Tickets((channel, 12) if ticket else None)
    bot = NS(get_cog=lambda name: tickets if name == "Tickets" else None)
    member = NS(id=2, mention="<@2>", display_name="Jean")
    guild = NS(id=1)
    return st, tickets, bot, guild, member


def test_opening_creates_the_ticket_with_the_dossier_and_staff_buttons(monkeypatch):
    st, tickets, bot, guild, member = env(monkeypatch)
    result = run(aa.open_appeal_for(bot, guild, member, "Je conteste"))
    assert result.status == "opened" and st.opened == [(1, 2, 77, "Je conteste")]
    assert isinstance(tickets.kwargs["view"], aa.AppealView) and tickets.kwargs["extra_embeds"]
    assert tickets.kwargs["prefix"] == "contestation"


def test_second_appeal_while_one_is_open_is_refused(monkeypatch):
    st, tickets, bot, guild, member = env(monkeypatch, existing={"id": 1, "ticket_channel_id": 70})
    result = run(aa.open_appeal_for(bot, guild, member, "encore"))
    assert result.status == "already" and st.opened == [] and tickets.kwargs is None


def test_ticket_failure_is_reported_and_nothing_is_stored(monkeypatch):
    st, tickets, bot, guild, member = env(monkeypatch, ticket=False)
    result = run(aa.open_appeal_for(bot, guild, member, "x"))
    assert result.status == "failed" and st.opened == []


def test_lost_race_on_the_unique_index_is_reported_as_already_open(monkeypatch):
    st, tickets, bot, guild, member = env(monkeypatch, opened=None)
    assert run(aa.open_appeal_for(bot, guild, member, "x")).status == "already"
    assert len(st.deleted) == 1  # le salon créé pour rien ne reste pas visible du staff


def test_nothing_to_appeal_creates_no_ticket(monkeypatch):
    st, tickets, bot, guild, member = env(monkeypatch, grounds=False)
    assert run(aa.open_appeal_for(bot, guild, member, "x")).status == "nothing"
    assert tickets.kwargs is None and st.opened == []


# ── décision ────────────────────────────────────────────────────────────────

def decide_env(monkeypatch, *, won=True, case=None, member_present=True):
    st = NS(decided=[], lifted=[], dms=[])

    async def decide(i, status, by):
        st.decided.append((i, status, by))
        return won

    async def get_open_case(g, u):
        return case

    async def lift_case(bot, guild, case_id, by):
        st.lifted.append((case_id, by))
        return True

    monkeypatch.setattr(aa.store, "decide", decide)
    monkeypatch.setattr(aa.automod_store, "get_open_case", get_open_case)
    monkeypatch.setattr(aa.automod_actions, "lift_case", lift_case)

    async def send(**kw):
        st.dms.append(kw)

    member = NS(send=send) if member_present else None

    async def fetch_member(i):
        raise discord.NotFound(NS(status=404, reason="x"), "gone")

    guild = NS(id=1, name="S", get_member=lambda i: member, fetch_member=fetch_member)
    return st, NS(), guild


ROW = {"id": 5, "guild_id": 1, "user_id": 2, "status": "open"}


def test_accepting_lifts_the_open_automod_case_and_tells_the_member(monkeypatch):
    st, bot, guild = decide_env(monkeypatch, case={"id": 30})
    assert run(aa.decide_appeal(bot, guild, ROW, accept=True, by="Alice")) is True
    assert st.decided == [(5, "accepted", "Alice")] and st.lifted == [(30, "Alice")]
    assert len(st.dms) == 1


def test_rejecting_keeps_the_mute_and_tells_the_member(monkeypatch):
    st, bot, guild = decide_env(monkeypatch, case={"id": 30})
    assert run(aa.decide_appeal(bot, guild, ROW, accept=False, by="Alice")) is True
    assert st.decided == [(5, "rejected", "Alice")] and st.lifted == [] and len(st.dms) == 1


def test_a_decision_already_taken_does_nothing_more(monkeypatch):
    st, bot, guild = decide_env(monkeypatch, won=False, case={"id": 30})
    assert run(aa.decide_appeal(bot, guild, ROW, accept=True, by="Alice")) is False
    assert st.lifted == [] and st.dms == []


def test_closed_dms_do_not_break_the_decision(monkeypatch):
    st, bot, guild = decide_env(monkeypatch, member_present=False)
    assert run(aa.decide_appeal(bot, guild, ROW, accept=False, by="Alice")) is True


# ── boutons ─────────────────────────────────────────────────────────────────

class Resp:
    def __init__(self):
        self.sent = []

    async def send_message(self, text, ephemeral=False):
        self.sent.append(text)


def click(monkeypatch, *, staff=True, row=ROW):
    calls = []

    async def by_channel(cid):
        return row

    async def decide_appeal(bot, guild, r, *, accept, by):
        calls.append((accept, by))
        return True

    monkeypatch.setattr(aa.store, "get_by_channel", by_channel)
    monkeypatch.setattr(aa, "decide_appeal", decide_appeal)
    monkeypatch.setattr(aa.automod_actions, "is_staff", lambda m: staff)
    inter = NS(user=NS(display_name="Alice"), channel=NS(id=77), guild=NS(id=1), response=Resp())
    return calls, inter, aa.AppealView(NS())


def test_buttons_are_staff_only(monkeypatch):
    calls, inter, view = click(monkeypatch, staff=False)
    run(view.btn_accept.callback(inter))
    assert calls == [] and "staff" in inter.response.sent[0].lower()


def test_accept_and_reject_buttons_call_the_decision(monkeypatch):
    calls, inter, view = click(monkeypatch)
    run(view.btn_accept.callback(inter))
    run(view.btn_reject.callback(inter))
    assert calls == [(True, "Alice"), (False, "Alice")]


def test_buttons_refuse_an_already_decided_appeal(monkeypatch):
    calls, inter, view = click(monkeypatch, row={**ROW, "status": "accepted"})
    run(view.btn_accept.callback(inter))
    assert calls == []


def test_failed_lift_reopens_the_appeal_so_it_can_be_retried(monkeypatch):
    st, bot, guild = decide_env(monkeypatch, case={"id": 30})
    reopened = []

    async def boom(b, g, case_id, by):
        raise discord.HTTPException(NS(status=500, reason="x"), "boom")

    async def reopen(i):
        reopened.append(i)

    monkeypatch.setattr(aa.automod_actions, "lift_case", boom)
    monkeypatch.setattr(aa.store, "reopen", reopen)
    with pytest.raises(discord.HTTPException):
        run(aa.decide_appeal(bot, guild, ROW, accept=True, by="Alice"))
    assert reopened == [5] and st.dms == []
