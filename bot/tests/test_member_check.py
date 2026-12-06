"""Vérification des nouveaux : critères, base, arrivée d'un membre, boutons du staff."""
import asyncio
import dataclasses
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402

from cogs.moderation import member_check as mc  # noqa: E402
from utils.moderation import member_check_rules as rules  # noqa: E402
from utils.moderation import member_check_store as store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

run = asyncio.run
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


# ── critères ────────────────────────────────────────────────────────────────

def test_a_young_account_is_suspect_and_the_reason_names_its_age():
    reasons = rules.assess(NOW - timedelta(days=2), NOW, default_avatar=False, is_bot=False, max_age_days=7)
    assert len(reasons) == 1 and "2 jour" in reasons[0]


def test_default_avatar_only_adds_a_reason_to_an_already_suspect_account():
    both = rules.assess(NOW - timedelta(days=1), NOW, default_avatar=True, is_bot=False, max_age_days=7)
    assert len(both) == 2
    assert rules.assess(NOW - timedelta(days=100), NOW, default_avatar=True, is_bot=False, max_age_days=7) == []


def test_bots_and_old_accounts_are_never_suspect():
    assert rules.assess(NOW - timedelta(hours=1), NOW, default_avatar=True, is_bot=True, max_age_days=7) == []
    assert rules.assess(NOW - timedelta(days=7), NOW, default_avatar=False, is_bot=False, max_age_days=7) == []


# ── base ────────────────────────────────────────────────────────────────────

class FakeDb:
    def __init__(self, row=None, val=None):
        self.calls, self.row, self.val = [], row, val

    async def fetchrow(self, q, *a):
        self.calls.append(("fetchrow", q, a))
        return self.row

    async def fetchval(self, q, *a):
        self.calls.append(("fetchval", q, a))
        return self.val

    async def execute(self, q, *a):
        self.calls.append(("execute", q, a))


@pytest.fixture
def db(monkeypatch):
    d = FakeDb()
    monkeypatch.setattr(store, "db_manager", d)
    return d


def test_create_check_stores_reasons_and_message(db):
    db.val = 3
    assert run(store.create_check(1, 2, ["jeune"], 99)) == 3
    assert db.calls[0][2] == (1, 2, ["jeune"], 99)


def test_decide_only_touches_pending_rows_and_rejects_unknown_status(db):
    run(store.decide(3, "approved", "Alice"))
    assert "status = 'pending'" in db.calls[0][1]
    with pytest.raises(ValueError):
        run(store.decide(3, "banned", "Alice"))


def test_mark_left_only_updates_pending(db):
    run(store.mark_left(1, 2))
    assert "'left'" in db.calls[0][1] and "status = 'pending'" in db.calls[0][1]


def test_was_approved_asks_for_an_approved_row(db):
    db.val = 1
    assert run(store.was_approved(1, 2)) is True
    assert "'approved'" in db.calls[0][1]


# ── cog ─────────────────────────────────────────────────────────────────────

class Channel:
    def __init__(self):
        self.sent = []

    async def send(self, **kw):
        self.sent.append(kw)
        return NS(id=555)


def make_cog(monkeypatch, *, cfg=None, approved=False):
    st = NS(created=[], left=[], cfg=cfg or AutomodConfig.default(), channel=Channel())

    async def load_config(gid):
        return st.cfg

    async def was_approved(g, u):
        return approved

    async def create_check(g, u, reasons, mid):
        st.created.append((g, u, list(reasons), mid))
        return 7

    async def mark_left(g, u):
        st.left.append((g, u))

    monkeypatch.setattr(mc.automod_store, "load_config", load_config)
    monkeypatch.setattr(mc.store, "was_approved", was_approved)
    monkeypatch.setattr(mc.store, "create_check", create_check)
    monkeypatch.setattr(mc.store, "mark_left", mark_left)
    cog = mc.MemberCheckCog.__new__(mc.MemberCheckCog)
    cog.bot = NS()
    cog._channel = lambda guild, cfg: st.channel
    return cog, st


def member(age_days=1, bot=False):
    return NS(id=2, bot=bot, mention="<@2>", display_name="Jean", guild=NS(id=1),
              created_at=NOW - timedelta(days=age_days), avatar=None,
              display_avatar=NS(url="u"))


def test_suspect_member_posts_one_alert_with_the_buttons(monkeypatch):
    cog, st = make_cog(monkeypatch)
    run(cog.assess_member(member(1), NOW))
    assert len(st.channel.sent) == 1 and st.created[0][3] == 555
    sent = st.channel.sent[0]
    assert isinstance(sent["view"], mc.CheckView)
    assert not sent["allowed_mentions"].users


def test_old_account_bot_or_disabled_automod_posts_nothing(monkeypatch):
    cog, st = make_cog(monkeypatch)
    run(cog.assess_member(member(400), NOW))
    run(cog.assess_member(member(1, bot=True), NOW))
    off = dataclasses.replace(AutomodConfig.default(), enabled=False)
    cog2, st2 = make_cog(monkeypatch, cfg=off)
    run(cog2.assess_member(member(1), NOW))
    assert st.channel.sent == [] and st2.channel.sent == []


def test_previously_approved_member_is_not_flagged_again(monkeypatch):
    cog, st = make_cog(monkeypatch, approved=True)
    run(cog.assess_member(member(1), NOW))
    assert st.channel.sent == []


def test_missing_channel_is_logged_not_fatal(monkeypatch):
    cog, st = make_cog(monkeypatch)
    cog._channel = lambda guild, cfg: None
    run(cog.assess_member(member(1), NOW))
    assert st.created == []


def test_member_leaving_marks_pending_checks_as_left(monkeypatch):
    cog, st = make_cog(monkeypatch)
    run(cog.on_member_remove(NS(id=2, bot=False, guild=NS(id=1))))
    assert st.left == [(1, 2)]


# ── boutons ─────────────────────────────────────────────────────────────────

class Resp:
    def __init__(self):
        self.sent = []

    async def send_message(self, text, ephemeral=False):
        self.sent.append(text)


def click_env(monkeypatch, *, staff=True, row=None, target="present"):
    st = NS(decided=[], kicked=[], reopened=[], taken=False, kick_error=None)
    row = {"id": 7, "user_id": 2, "status": "pending"} if row is None else row

    async def by_message(mid):
        return row

    async def decide(i, status, by):
        st.decided.append((i, status, by))
        return not st.taken

    async def reopen(i):
        st.reopened.append(i)

    monkeypatch.setattr(mc.store, "get_by_message", by_message)
    monkeypatch.setattr(mc.store, "decide", decide)
    monkeypatch.setattr(mc.store, "reopen", reopen)
    monkeypatch.setattr("utils.moderation.member_check_actions.store.decide", decide)
    monkeypatch.setattr("utils.moderation.member_check_actions.store.reopen", reopen)
    monkeypatch.setattr(mc.automod_actions, "is_staff", lambda m: staff)

    async def kick(reason=None):
        if st.kick_error:
            raise st.kick_error
        st.kicked.append(reason)

    async def fetch_member(i):
        raise discord.NotFound(NS(status=404, reason="x"), "gone")

    target_member = NS(kick=kick) if target == "present" else None
    guild = NS(get_member=lambda i: target_member, fetch_member=fetch_member)
    inter = NS(user=NS(display_name="Alice"), message=NS(id=555), guild=guild, response=Resp())
    return st, inter, mc.CheckView(NS())


def test_non_staff_cannot_decide(monkeypatch):
    st, inter, view = click_env(monkeypatch, staff=False)
    run(view.btn_approve.callback(inter))
    assert st.decided == [] and "staff" in inter.response.sent[0].lower()


def test_approve_records_the_decision(monkeypatch):
    st, inter, view = click_env(monkeypatch)
    run(view.btn_approve.callback(inter))
    assert st.decided == [(7, "approved", "Alice")]


def test_kick_kicks_then_records(monkeypatch):
    st, inter, view = click_env(monkeypatch)
    run(view.btn_kick.callback(inter))
    assert len(st.kicked) == 1 and st.decided == [(7, "kicked", "Alice")]


def test_kick_of_a_member_who_already_left_marks_left_not_kicked(monkeypatch):
    st, inter, view = click_env(monkeypatch, target=None)
    run(view.btn_kick.callback(inter))
    assert st.decided == [(7, "left", "Alice")]


def test_already_decided_check_is_refused(monkeypatch):
    st, inter, view = click_env(monkeypatch, row={"id": 7, "user_id": 2, "status": "approved"})
    run(view.btn_approve.callback(inter))
    assert st.decided == []


def test_kick_is_recorded_before_the_kick_so_the_leave_event_cannot_win(monkeypatch):
    order = []
    st, inter, view = click_env(monkeypatch)
    real_kick = inter.guild.get_member(2).kick

    async def decide(i, status, by):
        order.append("decide")
        return True

    async def kick(reason=None):
        order.append("kick")

    monkeypatch.setattr("utils.moderation.member_check_actions.store.decide", decide)
    inter.guild.get_member(2).kick = kick
    run(view.btn_kick.callback(inter))
    assert order == ["decide", "kick"]


def test_refused_kick_reopens_the_check(monkeypatch):
    st, inter, view = click_env(monkeypatch)
    st.kick_error = discord.Forbidden(NS(status=403, reason="x"), "no")
    run(view.btn_kick.callback(inter))
    assert st.reopened == [7] and "impossible" in inter.response.sent[0].lower()


def test_decision_lost_to_a_concurrent_click_kicks_nobody(monkeypatch):
    st, inter, view = click_env(monkeypatch)
    st.taken = True
    run(view.btn_kick.callback(inter))
    assert st.kicked == [] and "tranché" in inter.response.sent[0]


def test_api_error_while_looking_up_the_member_is_a_failure_not_a_crash(monkeypatch):
    st, inter, view = click_env(monkeypatch)

    async def boom(guild, uid):
        raise discord.HTTPException(NS(status=500, reason="x"), "boom")

    monkeypatch.setattr("utils.moderation.member_check_actions.automod_actions.find_member", boom)
    run(view.btn_kick.callback(inter))
    assert st.decided == [] and "impossible" in inter.response.sent[0].lower()
