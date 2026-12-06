"""Salons vocaux loués : location, échéance, contrôles, journal."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils.economy import voice_room_log as vlog  # noqa: E402
from utils.economy import voice_room_perms as perms  # noqa: E402
from utils.economy import voice_rooms as rooms  # noqa: E402
from utils.moderation.automod_rules import AutomodConfig  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def http_error():
    return discord.HTTPException(NS(status=500, reason="x"), "x")


class Db:
    def __init__(self):
        self.calls, self.rows, self.rent_status, self.rental = [], [], "rented", None
        self.category, self.item, self.open_case = 10, {"id": 3, "price": 50}, None
        self.ended_meanwhile = False

    async def fetchrow(self, sql, *a):
        self.calls.append((sql, a))
        if "voice_rent(" in sql:
            return {"status": self.rent_status, "rental_id": 7, "new_balance": 40}
        if "voice_renew(" in sql:
            return {"status": "renewed", "new_balance": 10, "new_expires_at": NOW}
        if "FROM shop_items" in sql:
            return self.item
        if "SET status = 'active'" in sql:
            return None if self.ended_meanwhile else {"id": 7}
        if "FROM voice_rentals" in sql:
            return self.rental
        return None

    async def fetch(self, sql, *a):
        self.calls.append((sql, a))
        return self.rows

    async def fetchval(self, sql, *a):
        self.calls.append((sql, a))
        if "voice_room_config" in sql:
            return self.category
        if "automod_cases" in sql:
            return self.open_case
        if "FROM voice_rentals" in sql:
            return 7
        return None

    async def execute(self, sql, *a):
        self.calls.append((sql, a))

    def sql(self, word):
        return [c for c in self.calls if word in c[0]]


class Target:
    def __init__(self, tid, roles=(), bot=False, admin=False, name="Bob"):
        self.id, self.roles, self.bot = tid, list(roles), bot
        self.display_name = self.name = name
        self.guild_permissions = discord.Permissions(administrator=admin)
        self.display_avatar = NS(key=None)
        self.sent, self.dm_closed, self.voice, self.moved = [], False, None, False
        self.guild = NS(id=9)

    async def send(self, *a, **kw):
        if self.dm_closed:
            raise http_error()
        self.sent.append((a, kw))

    async def move_to(self, channel, reason=None):
        self.moved = True

    def __hash__(self):
        return self.id


class Channel:
    def __init__(self, cid=100, overwrites=None, fail=False):
        self.category = None
        self.id, self.overwrites, self.fail, self.deleted = cid, dict(overwrites or {}), fail, False

    def overwrites_for(self, target):
        found = self.overwrites.get(target)
        return discord.PermissionOverwrite.from_pair(*found.pair()) if found else discord.PermissionOverwrite()

    async def set_permissions(self, target, *, overwrite, reason=None):
        if overwrite is None:
            self.overwrites.pop(target, None)
        else:
            self.overwrites[target] = overwrite

    async def edit(self, *, overwrites=None, reason=None):
        self.overwrites = dict(overwrites)

    async def delete(self, reason=None):
        if self.fail:
            raise http_error()
        self.deleted = True


class Role:
    def __init__(self, rid):
        self.id = rid

    def __hash__(self):
        return self.id


EVERYONE, MEMBRE, STAFF, MUTE = Role(1), Role(2), Role(3), Role(4)


class Guild:
    def __init__(self, members=(), channel=None, create_fails=False):
        self.id, self.default_role, self.me = 9, EVERYONE, Target(999, bot=True)
        self.members = {m.id: m for m in members}
        self.category = NS(id=10, overwrites={MEMBRE: discord.PermissionOverwrite(connect=True)})
        self.channels_by_id = {10: self.category}
        if channel:
            self.channels_by_id[channel.id] = channel
        self.create_fails, self.created, self.chunked = create_fails, [], True
        self.remote, self.api_down = {}, False

    def get_member(self, uid):
        return self.members.get(uid)

    def get_channel(self, cid):
        return self.channels_by_id.get(cid)

    async def fetch_channel(self, cid):
        if cid in self.remote:
            return self.remote[cid]
        if self.api_down:
            raise http_error()
        raise discord.NotFound(NS(status=404, reason="x"), "x")

    def get_role(self, rid):
        return {1: EVERYONE, 2: MEMBRE, 3: STAFF, 4: MUTE}.get(rid)

    async def create_voice_channel(self, name, *, category=None, overwrites=None, reason=None):
        if self.create_fails:
            raise http_error()
        channel = Channel(200, overwrites)
        channel.name = name
        self.created.append(channel)
        self.channels_by_id[200] = channel
        return channel


@pytest.fixture
def db(monkeypatch):
    fake = Db()
    for module in (rooms, vlog):
        monkeypatch.setattr(module, "db_manager", fake)

    async def nothing(*a, **kw):
        return None

    async def config(guild_id):
        return AutomodConfig(mute_role_id=4, blocked_words=("interdit",))

    monkeypatch.setattr(rooms.automod_store, "load_config", config)
    monkeypatch.setattr(rooms.shop, "mark_infinite", nothing)
    monkeypatch.setattr(rooms.voice_manager, "sync_member", nothing)
    monkeypatch.setattr(rooms, "CategoryType", object)
    monkeypatch.setattr(rooms, "send_controls", nothing)
    monkeypatch.setattr(perms.settings, "get_roles", lambda guild, key: [STAFF])
    monkeypatch.setattr(perms, "is_staff", lambda m: m.guild_permissions.administrator or STAFF in m.roles)
    return fake


def rental(**kw):
    base = {"id": 7, "user_id": 1, "channel_id": 100, "status": "active", "abandoned": False,
            "expires_at": NOW + timedelta(hours=1), "reminded_48": False, "reminded_24": False,
            "reminded_2": False}
    return {**base, **kw}


# ── Location ────────────────────────────────────────────────────────────────

def test_no_category_refused_without_debit(db):
    db.category = None
    assert run(rooms.rent(Guild([Target(1)]), 1))["status"] == "no_category"
    assert not db.sql("voice_rent(")


def test_muted_refused_without_debit(db):
    assert run(rooms.rent(Guild([Target(1, roles=[MUTE])]), 1))["status"] == "muted"
    db.open_case = 1
    assert run(rooms.rent(Guild([Target(1)]), 1))["status"] == "muted"
    assert not db.sql("voice_rent(")


def test_rent_success_activates(db):
    guild = Guild([Target(1)])
    assert run(rooms.rent(guild, 1))["status"] == "rented"
    assert guild.created[0].name == "Salon de Bob"
    assert db.sql("status = 'active'")


def test_create_failure_refunds(db):
    assert run(rooms.rent(Guild([Target(1)], create_fails=True), 1))["status"] == "failed"
    assert db.sql("voice_refund")


def test_sql_refusal_creates_nothing(db):
    db.rent_status = "funds"
    guild = Guild([Target(1)])
    assert run(rooms.rent(guild, 1))["status"] == "funds"
    assert not guild.created


def test_renew_allowed_when_muted(db):
    db.rental = rental()
    assert run(rooms.renew(Guild([Target(1, roles=[MUTE])], channel=Channel()), 1))["status"] == "renewed"


def test_rental_ended_during_creation_leaves_no_channel(db):
    db.ended_meanwhile = True
    guild = Guild([Target(1)])
    assert run(rooms.rent(guild, 1))["status"] == "failed"
    assert guild.created[0].deleted


def test_ending_a_pending_rental_refunds(db):
    db.rental = rental(status="pending", channel_id=None)
    assert run(rooms.end(Guild(), 7, "staff")) is True
    assert db.sql("voice_refund")


def test_stale_pending_is_refunded_not_created(db):
    db.rows = [{"id": 7, "user_id": 1, "stale": True}]
    guild = Guild([Target(1)])
    run(rooms.repair_pending(guild))
    assert db.sql("voice_refund") and not guild.created


def test_channel_deleted_while_offline_ends_and_cannot_be_renewed(db):
    db.rows, db.rental = [{"id": 7, "user_id": 1, "due": False, "channel_id": 100}], rental()
    run(rooms.expire(Guild([Target(1)])))
    assert db.sql("status = 'ended'")
    assert run(rooms.renew(Guild([Target(1)]), 1))["status"] == "not_found"
    assert not db.sql("voice_renew(")


@pytest.mark.parametrize("known", [True, False])
def test_channel_missing_from_cache_is_not_taken_for_deleted(db, known):
    db.rows = [{"id": 7, "user_id": 1, "due": False, "channel_id": 100}]
    db.rental = rental()
    guild = Guild([Target(1)])
    if known:
        guild.remote[100] = Channel()  # créé à l'instant, pas encore dans le cache
    else:
        guild.api_down = True
    run(rooms.expire(guild))
    assert not db.sql("status = 'ended'")


def test_unlock_without_category(db):
    guild, channel = base()
    renter = guild.get_member(1)
    run(perms.lock(guild, channel, renter))
    run(perms.unlock(guild, channel, renter, MUTE))
    assert MEMBRE not in channel.overwrites and channel.overwrites[STAFF].connect


def test_shop_buy_voice_room_goes_through_rent(db, monkeypatch):
    from utils.economy import shop

    class ShopDb(Db):
        async def fetchrow(self, sql, *a):
            self.calls.append((sql, a))
            return {"id": 3, "kind": "voice_room"}

    shop_db = ShopDb()
    monkeypatch.setattr(shop, "db_manager", shop_db)

    async def rent(guild, user_id, weeks=1):
        return {"status": "rented", "balance": 5, "infinite": False}

    monkeypatch.setattr(rooms, "rent", rent)
    assert run(shop.buy(Guild([Target(1)]), 1, 3)) == {"status": "bought", "balance": 5, "infinite": False}
    assert not shop_db.sql("wafi_buy")


def test_end_keeps_active_when_discord_refuses(db):
    db.rental = rental()
    assert run(rooms.end(Guild(channel=Channel(fail=True)), 7, "expired")) is False
    assert not db.sql("status = 'ended'")


def test_end_when_channel_already_gone(db):
    db.rental = rental()
    assert run(rooms.end(Guild(), 7, "expired")) is True
    assert db.sql("status = 'ended'")


# ── Rappels et échéance ─────────────────────────────────────────────────────

def test_late_tick_sends_only_closest_and_marks_others(db):
    member = Target(1)
    db.rows = [rental()]
    run(rooms.remind(Guild([member]), NOW))
    assert len(member.sent) == 1
    assert db.sql("reminded_2 = TRUE") and db.sql("reminded_48 = TRUE")
    assert len(db.sql("INSERT INTO user_notifications")) == 1


@pytest.mark.parametrize("row", [
    {"reminded_2": True, "reminded_24": True, "reminded_48": True},
    {"abandoned": True},
    {"expires_at": NOW + timedelta(hours=72)},
])
def test_no_reminder(db, row):
    member = Target(1)
    db.rows = [rental(**row)]
    run(rooms.remind(Guild([member]), NOW))
    assert not member.sent and not db.sql("INSERT INTO user_notifications")


def test_closed_dm_still_writes_site_notification(db):
    member = Target(1)
    member.dm_closed = True
    db.rows = [rental(expires_at=NOW + timedelta(hours=40))]
    run(rooms.remind(Guild([member]), NOW))
    assert db.sql("INSERT INTO user_notifications")


def test_due_and_orphaned_rentals_end(db):
    channel = Channel()
    db.rows, db.rental = [{"id": 7, "user_id": 1, "due": True, "channel_id": 100}], rental()
    run(rooms.expire(Guild([Target(1)], channel=channel)))
    assert channel.deleted
    channel = Channel()
    db.rows = [{"id": 7, "user_id": 1, "due": False, "channel_id": 100}]
    run(rooms.expire(Guild([], channel=channel)))  # parti pendant l'arrêt du bot
    assert channel.deleted


# ── Permissions et contrôles ────────────────────────────────────────────────

def base():
    guild = Guild([Target(1)])
    return guild, Channel(100, perms.base_overwrites(guild, guild.category, MUTE))


def test_base_protects_staff_and_mute(db):
    guild, channel = base()
    assert channel.overwrites[STAFF].connect and channel.overwrites[guild.me].connect
    assert channel.overwrites[MUTE].send_messages is False and channel.overwrites[MUTE].speak is False


def test_lock_denies_every_non_staff_role_that_allows_connect(db):
    guild, channel = base()
    renter = guild.get_member(1)
    run(perms.lock(guild, channel, renter))
    assert channel.overwrites[MEMBRE].connect is False and channel.overwrites[EVERYONE].connect is False
    assert channel.overwrites[STAFF].connect is True
    assert perms.is_locked(channel, renter)


def test_unlock_restores_category_base_and_keeps_blocks(db):
    guild, channel = base()
    renter, other = guild.get_member(1), Target(5)
    run(perms.lock(guild, channel, renter))
    run(perms.block(channel, renter, other))
    channel.category = guild.category
    run(perms.unlock(guild, channel, renter, MUTE))
    assert channel.overwrites[MEMBRE].connect is True and EVERYONE not in channel.overwrites
    assert renter not in channel.overwrites and channel.overwrites[other].connect is False


def test_member_overwrites_only_view_and_connect(db):
    guild, channel = base()
    renter, other = guild.get_member(1), Target(5)
    run(perms.lock(guild, channel, renter))
    run(perms.invite(channel, other))
    for target in (renter, other):
        allow, deny = channel.overwrites[target].pair()
        assert allow == discord.Permissions(view_channel=True, connect=True) and deny.value == 0


@pytest.mark.parametrize("target", [Target(5, roles=[STAFF]), Target(6, bot=True), Target(7, admin=True),
                                    Target(1)])
def test_block_and_expel_refuse_protected(db, target):
    guild, channel = base()
    assert run(perms.block(channel, guild.get_member(1), target)) is False
    assert run(perms.expel(channel, guild.get_member(1), target)) is False
    assert channel.overwrites_for(target).connect is not False


def test_gaining_mute_role_removes_member_allows_only(db):
    guild, channel = base()
    invited, blocked = Target(5), Target(6)
    run(perms.invite(channel, invited))
    run(perms.block(channel, guild.get_member(1), blocked))
    run(perms.revoke_allows(channel, invited))
    run(perms.revoke_allows(channel, blocked))
    assert invited not in channel.overwrites and blocked in channel.overwrites


@pytest.mark.parametrize("locked,muted,restored", [
    (True, False, True),    # mute levé : le locataire retrouve son salon verrouillé
    (True, True, False),    # toujours mute : rien
    (False, False, False),  # salon ouvert : les rôles suffisent
])
def test_restore_access_after_mute(db, locked, muted, restored):
    guild, channel = base()
    renter = guild.get_member(1)
    if locked:
        run(perms.lock(guild, channel, renter))
        run(perms.revoke_allows(channel, renter, keep_view=True))
    renter.roles = [guild.get_role(MUTE.id) or MUTE] if muted else []
    guild.channels_by_id[100] = channel
    db.rows = [{"user_id": 1, "channel_id": 100}]
    run(rooms.restore_access(guild))
    assert perms.is_locked(channel, renter) is restored


def test_restore_access_targets_one_member(db):
    guild, channel = base()
    renter = guild.get_member(1)
    run(perms.lock(guild, channel, renter))
    run(perms.revoke_allows(channel, renter, keep_view=True))
    guild.channels_by_id[100] = channel
    db.rows = [{"user_id": 1, "channel_id": 100}]
    run(rooms.restore_access(guild, user_id=2))
    assert not perms.is_locked(channel, renter)


def test_never_locked_room_in_private_category_gets_no_allow(db):
    guild, channel = base()
    channel.overwrites[EVERYONE] = discord.PermissionOverwrite(connect=False)  # héritée de la catégorie
    guild.channels_by_id[100] = channel
    db.rows = [{"user_id": 1, "channel_id": 100}]
    run(rooms.restore_access(guild))
    assert guild.get_member(1) not in channel.overwrites


def test_muted_renter_keeps_view_only_even_if_revoke_was_missed(db):
    guild, channel = base()
    renter = guild.get_member(1)
    run(perms.lock(guild, channel, renter))
    renter.roles = [MUTE]
    guild.channels_by_id[100] = channel
    db.rows = [{"user_id": 1, "channel_id": 100}]
    run(rooms.restore_access(guild))
    allow, deny = channel.overwrites[renter].pair()
    assert allow == discord.Permissions(view_channel=True) and deny.value == 0


def test_refusals(db):
    assert run(rooms.refusal(Target(2), rental(), "lock"))
    assert run(rooms.refusal(Target(1), rental(status="ended"), "lock"))
    assert run(rooms.refusal(Target(1), rental(), "lock")) is None
    muted = Target(1, roles=[MUTE])
    assert run(rooms.refusal(muted, rental(), "rename"))
    assert run(rooms.refusal(muted, rental(), "renew")) is None


def test_rename_rules(db):
    cfg = AutomodConfig(blocked_words=("interdit",))
    assert perms.rename_problem(cfg, "salon interdit")
    assert perms.rename_problem(cfg, "coucou @everyone")
    assert perms.rename_problem(cfg, "   ")
    assert perms.rename_problem(cfg, "Chez moi") is None
    limiter = perms.RenameLimiter(clock=lambda: 0)
    assert limiter.allow(100) and limiter.allow(100) and not limiter.allow(100)


# ── Journal ─────────────────────────────────────────────────────────────────

class Author:
    def __init__(self, bot):
        self.id, self.bot = 1, bot

    def __str__(self):
        return "bob"


def message(bot=False, kind=discord.ChannelType.voice):
    return NS(id=55, author=Author(bot), content="salut", channel=NS(id=100, type=kind),
              attachments=[NS(filename="a.png", url="https://x/a.png")])


def test_voice_message_is_recorded_others_ignored(db):
    run(vlog.record(message(bot=True)))
    run(vlog.record(message(kind=discord.ChannelType.text)))
    assert not db.calls
    run(vlog.record(message()))
    args = db.sql("INSERT INTO voice_rental_messages")[0][1]
    assert args[:2] == (55, 7) and "salut" in args and '"a.png"' in args[-1]


def test_edit_keeps_original_and_delete_keeps_content(db):
    run(vlog.record_edit(55, "nouveau"))
    run(vlog.record_delete([55, 56]))
    run(vlog.purge())
    assert all("original_content" not in sql for sql, _ in db.sql("UPDATE voice_rental_messages"))
    assert db.sql("deleted_at")[0][1] == ([55, 56],)
    assert "90 days" in db.sql("DELETE FROM voice_rental_messages")[0][0]
