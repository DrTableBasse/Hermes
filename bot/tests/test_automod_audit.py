"""Audit du rôle de mute : trous de couverture et correction."""
import asyncio
import os
import sys

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.moderation.automod_audit import (  # noqa: E402
    REQUIRED_DENIES, AuditGap, ChannelInfo, apply_mute_overwrites, audit_mute_role, lock_member, unlock_member,
)

run = asyncio.run
MUTE = 10
MEMBRE = 20


def deny_all():
    return discord.Permissions.none(), discord.Permissions(**{p: True for p in REQUIRED_DENIES})


def allow(**kw):
    return discord.Permissions(**kw), discord.Permissions.none()


def test_channel_without_mute_overwrite_is_a_gap():
    gaps = audit_mute_role([ChannelInfo(1, "general", {})], MUTE)
    assert gaps == [AuditGap(1, "general", tuple(REQUIRED_DENIES), ())]


def test_compliant_channel_is_absent():
    assert audit_mute_role([ChannelInfo(1, "general", {MUTE: deny_all()})], MUTE) == []


def test_other_role_allow_overrides_mute_deny():
    ch = ChannelInfo(1, "annonces", {MUTE: deny_all(), MEMBRE: allow(send_messages=True)})
    gaps = audit_mute_role([ch], MUTE)
    assert gaps == [AuditGap(1, "annonces", (), (MEMBRE,))]


def test_ticket_channels_are_ignored():
    gaps = audit_mute_role([ChannelInfo(555, "ticket-jean", {})], MUTE, ticket_channel_ids={555})
    assert gaps == []


def test_partial_deny_lists_only_missing_permissions():
    partial = (discord.Permissions.none(), discord.Permissions(send_messages=True, speak=True))
    gaps = audit_mute_role([ChannelInfo(1, "x", {MUTE: partial})], MUTE)
    assert set(gaps[0].missing) == set(REQUIRED_DENIES) - {"send_messages", "speak"}


class FakeChannel:
    def __init__(self, id_, existing=None):
        self.id = id_
        self.existing = existing or discord.PermissionOverwrite()
        self.set_calls = []

    def overwrites_for(self, role):
        return self.existing

    async def set_permissions(self, target, *, overwrite, reason=None):
        self.set_calls.append((target, overwrite, reason))


def test_apply_denies_only_missing_and_keeps_other_overwrites():
    ch = FakeChannel(1, discord.PermissionOverwrite(view_channel=True))
    guild = type("G", (), {"get_channel": lambda self, i: ch if i == 1 else None})()
    role = object()
    gaps = [AuditGap(1, "x", ("send_messages", "speak"), ()), AuditGap(2, "gone", ("speak",), ()),
            AuditGap(3, "only-override", (), (MEMBRE,))]
    fixed = run(apply_mute_overwrites(guild, role, gaps))
    assert fixed == [1]
    _, overwrite, reason = ch.set_calls[0]
    assert overwrite.send_messages is False and overwrite.speak is False
    assert overwrite.view_channel is True
    assert overwrite.add_reactions is None
    assert "mute" in reason


def test_apply_skips_forbidden_channel():
    class Locked(FakeChannel):
        async def set_permissions(self, *a, **k):
            raise discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no")

    ch = Locked(1)
    guild = type("G", (), {"get_channel": lambda self, i: ch})()
    assert run(apply_mute_overwrites(guild, object(), [AuditGap(1, "x", ("speak",), ())])) == []


def test_channels_in_excluded_categories_are_never_reported():
    channels = [ChannelInfo(1, "invisible-a", {}, category_id=900), ChannelInfo(2, "admin-b", {}, category_id=800),
                ChannelInfo(3, "general", {}, category_id=700), ChannelInfo(4, "sans-categorie", {})]
    gaps = audit_mute_role(channels, MUTE, excluded_category_ids={900, 800})
    assert [g.channel_id for g in gaps] == [3, 4]


def test_excluded_category_channels_are_not_touched_by_a_fix_built_from_the_audit():
    channels = [ChannelInfo(1, "invisible-a", {}, category_id=900)]
    assert audit_mute_role(channels, MUTE, excluded_category_ids={900}) == []


class MemberChannel:
    def __init__(self, id_, existing=None):
        self.id = id_
        self.existing = existing or discord.PermissionOverwrite()
        self.calls = []

    def overwrites_for(self, target):
        return self.existing

    async def set_permissions(self, target, *, overwrite, reason=None):
        self.calls.append((target, overwrite, reason))
        self.existing = overwrite if overwrite is not None else discord.PermissionOverwrite()


def _guild(*channels):
    by_id = {c.id: c for c in channels}
    return type("G", (), {"get_channel": lambda self, i: by_id.get(i)})()


def test_lock_member_denies_on_overridden_channels_only():
    a, b = MemberChannel(1), MemberChannel(2)
    gaps = [AuditGap(1, "annonce", (), (20,)), AuditGap(2, "x", ("speak",), ())]
    locked = run(lock_member(_guild(a, b), object(), gaps))
    assert locked == [1] and b.calls == []
    _, overwrite, reason = a.calls[0]
    assert all(getattr(overwrite, p) is False for p in REQUIRED_DENIES) and "automod" in reason.lower()


def test_lock_member_leaves_a_custom_member_overwrite_alone():
    custom = MemberChannel(1, discord.PermissionOverwrite(view_channel=True))
    assert run(lock_member(_guild(custom), object(), [AuditGap(1, "x", (), (20,))])) == []
    assert custom.calls == []


def test_unlock_member_clears_only_our_deny_pattern():
    ours = MemberChannel(1)
    run(lock_member(_guild(ours), object(), [AuditGap(1, "x", (), (20,))]))
    changed = MemberChannel(2, discord.PermissionOverwrite(view_channel=True, send_messages=False))
    run(unlock_member(_guild(ours, changed), object(), [1, 2, 99]))
    assert ours.existing.is_empty() and changed.calls == []
