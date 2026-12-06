"""Cog automod : détection, suppression, DM et comptage des strikes."""
import asyncio
import dataclasses
import os
import sys

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.moderation import automod as am  # noqa: E402
from utils.moderation import automod_store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

run = asyncio.run


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeMember(Obj):
    def __init__(self, id_=7, admin=False, roles=(), dm_forbidden=False):
        super().__init__(
            id=id_, bot=False, roles=list(roles), display_name="Jean",
            guild=Obj(id=1), guild_permissions=Obj(administrator=admin), mention=f"<@{id_}>", dms=[],
        )
        self.dm_forbidden = dm_forbidden

    async def send(self, **kwargs):
        if self.dm_forbidden:
            raise discord.Forbidden(Obj(status=403, reason="x"), "closed")
        self.dms.append(kwargs)


class FakeMessage(Obj):
    def __init__(self, content, author, channel_id=100, guild=None):
        super().__init__(
            content=content, author=author, guild=guild or Obj(id=1, get_channel=lambda i: None),
            channel=Obj(id=channel_id), mentions=[], role_mentions=[], deleted=False,
        )

    async def delete(self):
        self.deleted = True


def make_cog(monkeypatch, cfg=None, strikes=1, staff_roles=()):
    cfg = cfg or dataclasses.replace(AutomodConfig.default(), blocked_words=("bad",))
    calls = Obj(logged=[], escalated=[], open_case=None)

    async def log_infraction(*args):
        calls.logged.append(args)

    async def count_strikes(*args):
        return strikes

    async def get_open_case(*args):
        return calls.open_case

    monkeypatch.setattr(automod_store, "log_infraction", log_infraction)
    monkeypatch.setattr(automod_store, "count_strikes", count_strikes)
    monkeypatch.setattr(automod_store, "get_open_case", get_open_case)
    monkeypatch.setattr(am.settings, "get_roles", lambda guild, key: list(staff_roles))
    cog = am.AutomodCog(Obj())
    cog._configs[1] = cfg

    async def escalate(member, cfg_):
        calls.escalated.append(member.id)

    cog._escalate = escalate
    return cog, calls


def test_infraction_deletes_logs_and_dms(monkeypatch):
    cog, calls = make_cog(monkeypatch, strikes=2)
    member = FakeMember()
    msg = FakeMessage("tu es bad", member)
    run(cog.on_message(msg))
    assert msg.deleted and len(calls.logged) == 1 and calls.logged[0][:3] == (1, 7, "mot")
    assert "2/5" in member.dms[0]["embed"].description
    assert calls.escalated == []


def test_admin_is_exempt(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    msg = FakeMessage("bad", FakeMember(admin=True))
    run(cog.on_message(msg))
    assert not msg.deleted and calls.logged == []


def test_staff_role_and_exempt_role_are_exempt(monkeypatch):
    staff = Obj(id=50)
    cog, calls = make_cog(monkeypatch, staff_roles=[staff])
    msg = FakeMessage("bad", FakeMember(roles=[staff]))
    run(cog.on_message(msg))
    assert not msg.deleted
    cfg = dataclasses.replace(AutomodConfig.default(), blocked_words=("bad",), exempt_role_ids=(60,))
    cog, calls = make_cog(monkeypatch, cfg=cfg)
    msg = FakeMessage("bad", FakeMember(roles=[Obj(id=60)]))
    run(cog.on_message(msg))
    assert not msg.deleted


def test_exempt_channel(monkeypatch):
    cfg = dataclasses.replace(AutomodConfig.default(), blocked_words=("bad",), exempt_channel_ids=(100,))
    cog, calls = make_cog(monkeypatch, cfg=cfg)
    msg = FakeMessage("bad", FakeMember(), channel_id=100)
    run(cog.on_message(msg))
    assert not msg.deleted and calls.logged == []


def test_closed_dms_do_not_block_delete_or_escalation(monkeypatch):
    cog, calls = make_cog(monkeypatch, strikes=5)
    member = FakeMember(dm_forbidden=True)
    msg = FakeMessage("bad", member)
    run(cog.on_message(msg))
    assert msg.deleted and len(calls.logged) == 1 and calls.escalated == [7]


def test_disabled_automod_does_nothing(monkeypatch):
    cfg = dataclasses.replace(AutomodConfig.default(), blocked_words=("bad",), enabled=False)
    cog, calls = make_cog(monkeypatch, cfg=cfg)
    msg = FakeMessage("bad", FakeMember())
    run(cog.on_message(msg))
    assert not msg.deleted


def test_bots_and_dms_ignored(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    bot_member = FakeMember()
    bot_member.bot = True
    msg = FakeMessage("bad", bot_member)
    run(cog.on_message(msg))
    assert not msg.deleted
    msg = FakeMessage("bad", FakeMember())
    msg.guild = None
    run(cog.on_message(msg))
    assert not msg.deleted


def test_muted_member_message_deleted_outside_ticket_without_strike(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    muted = FakeMember(roles=[Obj(id=AutomodConfig.default().mute_role_id)])
    msg = FakeMessage("coucou", muted, channel_id=100)
    calls.open_case = {"ticket_channel_id": 555}
    run(cog.on_message(msg))
    assert msg.deleted and calls.logged == [] and calls.escalated == []


def test_muted_member_can_write_in_own_ticket(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    muted = FakeMember(roles=[Obj(id=AutomodConfig.default().mute_role_id)])
    msg = FakeMessage("je m'explique", muted, channel_id=555)
    calls.open_case = {"ticket_channel_id": 555}
    run(cog.on_message(msg))
    assert not msg.deleted


def test_spam_burst_counts_each_message(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    member = FakeMember()
    msgs = [FakeMessage("salut", member) for _ in range(7)]
    for m in msgs:
        run(cog.on_message(m))
    assert [m.deleted for m in msgs] == [False] * 5 + [True, True]
    assert calls.logged[0][2] == "spam"


def test_delete_failure_is_tolerated(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    msg = FakeMessage("bad", FakeMember())

    async def boom():
        raise discord.NotFound(Obj(status=404, reason="x"), "gone")

    msg.delete = boom
    run(cog.on_message(msg))
    assert len(calls.logged) == 1


def test_escalate_opens_case_through_actions(monkeypatch):
    from utils.moderation import automod_actions
    seen = []

    async def fake_open(bot, guild, member, cfg):
        seen.append((guild.id, member.id))
        return 1

    monkeypatch.setattr(automod_actions, "open_case_for_member", fake_open)
    cog = am.AutomodCog(Obj())
    member = FakeMember()
    run(cog._escalate(member, AutomodConfig.default()))
    assert seen == [(1, 7)]


def test_muted_member_joining_voice_is_server_muted(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    member = FakeMember(roles=[Obj(id=AutomodConfig.default().mute_role_id)])
    member.edits = []

    async def edit(**kw):
        member.edits.append(kw)

    member.edit = edit
    member.guild = Obj(id=1)
    run(cog.on_voice_state_update(member, Obj(channel=None), Obj(channel=Obj(id=5))))
    assert member.edits == [{"mute": True}]


def test_unmuted_member_voice_untouched(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    member = FakeMember()
    member.edits = []
    member.guild = Obj(id=1)
    run(cog.on_voice_state_update(member, Obj(channel=None), Obj(channel=Obj(id=5))))
    assert member.edits == []


def test_muted_admin_is_not_policed_by_the_safety_net(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    admin = FakeMember(admin=True, roles=[Obj(id=AutomodConfig.default().mute_role_id)])
    msg = FakeMessage("coucou", admin, channel_id=100)
    run(cog.on_message(msg))
    assert not msg.deleted


def test_spam_burst_sends_a_single_dm(monkeypatch):
    cog, calls = make_cog(monkeypatch)
    member = FakeMember()
    for _ in range(12):
        run(cog.on_message(FakeMessage("salut", member)))
    assert len(calls.logged) == 7  # un strike par message au-delà du seuil
    assert len(member.dms) == 1


def test_forbidden_delete_is_logged_not_silent(monkeypatch, caplog):
    cog, calls = make_cog(monkeypatch)
    msg = FakeMessage("bad", FakeMember())

    async def boom():
        raise discord.Forbidden(Obj(status=403, reason="x"), "Missing Permissions")

    msg.delete = boom
    with caplog.at_level("WARNING"):
        run(cog.on_message(msg))
    assert len(calls.logged) == 1
    assert any("suppression impossible" in r.message and "100" in r.message for r in caplog.records)
