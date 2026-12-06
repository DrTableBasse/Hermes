"""Escalade automod : mute, ticket, dossier ; lever le mute, expulser, boutons du ticket."""
import asyncio
import os
import sys

import discord

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.moderation import automod_actions as aa  # noqa: E402
from utils.moderation import automod_audit, automod_store  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

run = asyncio.run
MUTE = AutomodConfig.default().mute_role_id


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeMember(Obj):
    def __init__(self, id_=7, dm_forbidden=False, kick_gone=False):
        super().__init__(id=id_, mention=f"<@{id_}>", display_name="Jean", voice=None, roles_added=[],
                         roles_removed=[], kicked=False, dms=[], edits=[])
        self.dm_forbidden, self.kick_gone = dm_forbidden, kick_gone

    async def add_roles(self, role, reason=None):
        self.roles_added.append(role.id)

    async def remove_roles(self, role, reason=None):
        self.roles_removed.append(role.id)

    async def edit(self, **kw):
        self.edits.append(kw)

    async def kick(self, reason=None):
        if self.kick_gone:
            raise discord.NotFound(Obj(status=404, reason="x"), "gone")
        self.kicked = True

    async def send(self, **kw):
        if self.dm_forbidden:
            raise discord.Forbidden(Obj(status=403, reason="x"), "closed")
        self.dms.append(kw)


class FakeChannel(Obj):
    def __init__(self):
        super().__init__(id=555, mention="<#555>", sent=[])

    async def send(self, *a, **kw):
        self.sent.append((a, kw))


class LockChannel:
    def __init__(self, id_):
        self.id = id_
        self.existing = discord.PermissionOverwrite()
        self.calls = []

    def overwrites_for(self, target):
        return self.existing

    async def set_permissions(self, target, *, overwrite, reason=None):
        self.calls.append(overwrite)
        self.existing = overwrite if overwrite is not None else discord.PermissionOverwrite()


class State(Obj):
    pass


def setup_env(monkeypatch, member=None, existing=None):
    st = State(gaps=[], lock_channel=LockChannel(12), fetchable=True, create_fails=None, cases={}, created=0, next_id=1, channel=FakeChannel(), closed=[], warns=[])
    member = member or FakeMember()
    role = Obj(id=MUTE)
    guild = Obj(id=1, get_role=lambda i: role if i == MUTE else None,
                get_member=lambda i: member if i == member.id else None,
                get_channel=lambda i: st.channel if i == 555 else (st.lock_channel if i == 12 else None))

    async def fetch_member(i):
        if i == member.id and st.fetchable:
            return member
        raise discord.NotFound(Obj(status=404, reason="x"), "gone")

    guild.fetch_member = fetch_member
    member.guild = guild

    async def create_ticket_channel(g, m, subject, description, *, extra_embeds=(), view=None, prefix="ticket"):
        await asyncio.sleep(0)
        if st.create_fails == "none":
            return None
        if st.create_fails == "raise":
            raise discord.HTTPException(Obj(status=500, reason="boom"), "boom")
        st.created += 1
        st.last = Obj(subject=subject, embeds=list(extra_embeds), view=view, prefix=prefix)
        return st.channel, 3

    bot = Obj(get_cog=lambda name: Obj(create_ticket_channel=create_ticket_channel))

    async def get_open_case(g, u):
        return next((c for c in st.cases.values() if c["user_id"] == u and c["status"] == "open"), None)

    async def open_case(g, u, ch, locked=()):
        i = st.next_id
        st.next_id += 1
        st.cases[i] = {"id": i, "guild_id": g, "user_id": u, "ticket_channel_id": ch, "status": "open",
                       "locked_channel_ids": list(locked)}
        return i

    async def get_case(i):
        return st.cases.get(i)

    async def get_case_by_channel(ch):
        return next((c for c in st.cases.values() if c["ticket_channel_id"] == ch), None)

    async def close_case(i, by, decision):
        st.cases[i]["status"] = decision
        st.closed.append((i, by, decision))

    async def recent(*a, **k):
        return [{"reason": "mot: mot bloqué : x", "channel_id": 9, "created_at": None}] * 5

    monkeypatch.setattr(automod_store, "get_open_case", get_open_case)
    monkeypatch.setattr(automod_store, "open_case", open_case)
    monkeypatch.setattr(automod_store, "get_case", get_case)
    monkeypatch.setattr(automod_store, "get_case_by_channel", get_case_by_channel)
    monkeypatch.setattr(automod_store, "close_case", close_case)
    monkeypatch.setattr(automod_store, "recent_infractions", recent)

    async def load_config(g):
        return AutomodConfig.default()

    monkeypatch.setattr(automod_store, "load_config", load_config)

    async def run_audit(g, role_id, excluded=()):
        return st.gaps

    monkeypatch.setattr(automod_audit, "run_audit", run_audit)
    return st, bot, guild, member


def test_concurrent_escalations_open_a_single_case_and_ticket(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)

    async def scenario():
        cfg = AutomodConfig.default()
        return await asyncio.gather(*[aa.open_case_for_member(bot, guild, member, cfg) for _ in range(20)])

    results = run(scenario())
    assert st.created == 1 and len(st.cases) == 1
    assert [r for r in results if r is not None] == [1]
    assert member.roles_added == [MUTE]


def test_escalation_survives_closed_dms_and_dossier_lists_infractions(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch, FakeMember(dm_forbidden=True))
    case_id = run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert case_id == 1 and st.cases[1]["ticket_channel_id"] == 555
    assert "mot bloqué" in st.last.embeds[0].description
    assert isinstance(st.last.view, aa.CaseView)
    assert st.last.prefix == "automod"


def test_voice_member_is_server_muted_on_escalation(monkeypatch):
    member = FakeMember()
    member.voice = Obj(channel=Obj(id=1))
    st, bot, guild, member = setup_env(monkeypatch, member)
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert {"mute": True} in member.edits


def test_lift_case_removes_role_and_closes(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert run(aa.lift_case(bot, guild, 1, "Alice")) is True
    assert member.roles_removed == [MUTE] and st.closed == [(1, "Alice", "lifted")]
    assert run(aa.lift_case(bot, guild, 1, "Alice")) is False  # déjà décidé


def test_lift_unknown_case_is_false(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    assert run(aa.lift_case(bot, guild, 99, "Alice")) is False


def test_kick_case_with_member_already_gone(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch, FakeMember(kick_gone=True))
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert run(aa.kick_case(bot, guild, 1, "Alice")) is True
    assert st.closed == [(1, "Alice", "kicked")]


def test_kick_case_when_member_left_guild(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    guild.get_member = lambda i: None
    st.fetchable = False
    assert run(aa.kick_case(bot, guild, 1, "Alice")) is True


def test_buttons_refused_to_non_staff(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    monkeypatch.setattr(aa.settings, "get_roles", lambda g, k: [])
    sent = []

    async def send_message(*a, **kw):
        sent.append(kw)

    async def scenario():
        view = aa.CaseView(bot)
        user = Obj(id=9, display_name="Intrus", guild=guild, roles=[], guild_permissions=Obj(administrator=False))
        inter = Obj(user=user, guild=guild, channel=Obj(id=555), client=bot,
                    response=Obj(send_message=send_message))
        await view.btn_lift.callback(inter)

    run(scenario())
    assert sent and sent[0].get("ephemeral") is True and st.closed == []


def test_failed_ticket_creation_releases_the_mute(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.create_fails = "none"
    assert run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default())) is None
    assert member.roles_added == [MUTE] and member.roles_removed == [MUTE]
    assert st.cases == {}


def test_ticket_creation_exception_releases_the_mute_and_does_not_raise(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.create_fails = "raise"
    assert run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default())) is None
    assert member.roles_removed == [MUTE] and st.cases == {}


def test_lift_finds_member_missing_from_cache_by_fetching(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    guild.get_member = lambda i: None
    assert run(aa.lift_case(bot, guild, 1, "Alice")) is True
    assert member.roles_removed == [MUTE]


def test_kick_finds_member_missing_from_cache_by_fetching(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    guild.get_member = lambda i: None
    assert run(aa.kick_case(bot, guild, 1, "Alice")) is True
    assert member.kicked is True


def test_member_is_locked_out_of_channels_where_another_role_allows_writing(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.gaps = [automod_audit.AuditGap(12, "annonce", (), (20,)), automod_audit.AuditGap(13, "x", ("speak",), ())]
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert st.cases[1]["locked_channel_ids"] == [12]
    assert st.lock_channel.existing.send_messages is False


def test_lift_removes_the_member_lock(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.gaps = [automod_audit.AuditGap(12, "annonce", (), (20,))]
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    run(aa.lift_case(bot, guild, 1, "Alice"))
    assert st.lock_channel.existing.is_empty()


def test_failed_ticket_creation_also_removes_the_lock(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.gaps = [automod_audit.AuditGap(12, "annonce", (), (20,))]
    st.create_fails = "none"
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    assert st.lock_channel.existing.is_empty() and st.cases == {}


def test_kick_removes_the_lock_before_kicking(monkeypatch):
    st, bot, guild, member = setup_env(monkeypatch)
    st.gaps = [automod_audit.AuditGap(12, "annonce", (), (20,))]
    run(aa.open_case_for_member(bot, guild, member, AutomodConfig.default()))
    run(aa.kick_case(bot, guild, 1, "Alice"))
    assert st.lock_channel.existing.is_empty() and member.kicked is True
