"""Monnaie WafiPiece : gains, achats, remboursement, expiration, protège-série."""
import asyncio
import inspect
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import shop  # noqa: E402


@pytest.fixture(autouse=True)
def no_previous_reward():
    from cogs.gamification import xp
    xp._last_message_reward.clear()


@pytest.fixture
def uncapped(monkeypatch):
    from cogs.gamification import xp

    async def grant(uid, source, amount):
        return amount, amount
    monkeypatch.setattr(xp.activity, "grant", grant)


def run(coro):
    return asyncio.run(coro)


class Db:
    def __init__(self):
        self.calls, self.item, self.buy_status, self.rule_role, self.due, self.other = [], None, "bought", None, [], None

    async def fetchrow(self, sql, *a):
        self.calls.append((sql, a))
        if "FROM shop_items" in sql:
            return self.item
        if "wafi_give" in sql:
            return {"status": "sent", "new_balance": 40}
        if "wafi_buy" in sql:
            return {"status": self.buy_status, "purchase_id": 5 if self.buy_status == "bought" else None, "new_balance": 40}
        if "wafi_move" in sql:
            return {"applied": a[1] if len(a) > 2 else 1, "new_balance": 10}
        return None

    async def fetch(self, sql, *a):
        self.calls.append((sql, a))
        return self.due

    async def fetchval(self, sql, *a):
        self.calls.append((sql, a))
        if "role_rules" in sql:
            assert all(w in sql for w in ("bot_settings", "command_permissions", "site_permissions", "automod_config"))
            return self.rule_role
        return self.other

    async def execute(self, sql, *a):
        self.calls.append((sql, a))

    def sql(self, word):
        return [c for c in self.calls if word in c[0]]


class Role:
    def __init__(self, rid=7, managed=False, assignable=True, **perms):
        self.id, self.name, self.managed, self._ok = rid, "VIP", managed, assignable
        self.permissions = discord.Permissions(**perms)

    def is_assignable(self):
        return self._ok


class Member:
    def __init__(self, roles=(), fail=False):
        self.id, self.roles, self.fail, self.added, self.removed = 1, list(roles), fail, [], []

    async def add_roles(self, role, reason=None):
        if self.fail:
            raise discord.HTTPException(NS(status=403, reason="x"), "refus")
        self.added.append(role)

    async def remove_roles(self, role, reason=None):
        if self.fail:
            raise discord.HTTPException(NS(status=403, reason="x"), "refus")
        self.removed.append(role)


def guild(role=None, member=None, channels=()):
    return NS(id=1, get_role=lambda i: role if role and role.id == i else None,
              get_member=lambda i: member, channels=list(channels))


@pytest.fixture
def db(monkeypatch):
    d = Db()
    monkeypatch.setattr(shop, "db_manager", d)
    return d


ROLE_ITEM = {"id": 3, "kind": "role", "name": "VIP", "price": 50, "role_id": 7}


@pytest.mark.parametrize("source,xp,coins", [("message", 1, 1), ("voice", 3, 3)])
def test_activity_earns_with_the_daily_cap(db, source, xp, coins):
    run(shop.earn(9, xp, source))
    sql, args = db.sql("wafi_move")[0]
    assert args == (9, coins, "earn", f"Activité : {source}", None, shop.DAILY_CAP)


def test_other_sources_and_errors_earn_nothing(db, monkeypatch):
    run(shop.earn(9, 500, "level_bonus"))
    assert db.calls == []

    async def boom(*a):
        raise RuntimeError("db")
    monkeypatch.setattr(db, "fetchrow", boom)
    run(shop.earn(9, 1, "voice"))  # ne lève jamais : l'XP ne doit pas en dépendre


@pytest.mark.parametrize("role", [None, Role(managed=True), Role(assignable=False), Role(administrator=True),
                                  Role(ban_members=True), Role(manage_messages=True)])
def test_a_dangerous_or_unmanageable_role_is_never_sold_nor_debited(db, role):
    db.item = ROLE_ITEM
    assert run(shop.buy(guild(role, Member()), 1, 3))["status"] == "role_unavailable"
    assert db.sql("wafi_buy") == []


def test_a_role_driven_by_an_automatic_rule_is_not_sold(db):
    db.item, db.rule_role = ROLE_ITEM, 1
    assert run(shop.buy(guild(Role(), Member()), 1, 3))["status"] == "role_unavailable"


def test_buying_a_role_debits_then_grants(db):
    db.item = ROLE_ITEM
    m, r = Member(), Role()
    assert run(shop.buy(guild(r, m), 1, 3)) == {"status": "bought", "balance": 40, "infinite": False}
    assert m.added == [r]


def test_a_member_who_already_has_the_role_pays_nothing(db):
    db.item = ROLE_ITEM
    r = Role()
    assert run(shop.buy(guild(r, Member(roles=[r])), 1, 3))["status"] == "owned"
    assert db.sql("wafi_buy") == []


def test_discord_refusal_refunds(db):
    db.item = ROLE_ITEM
    assert run(shop.buy(guild(Role(), Member(fail=True)), 1, 3))["status"] == "failed"
    sql, args = db.sql("'refunded'")[0]
    assert args == (5,) and "wafi_move" in sql


@pytest.mark.parametrize("error", [asyncio.TimeoutError(), RuntimeError("reseau")])
def test_any_failure_to_grant_refunds(db, error):
    db.item = ROLE_ITEM
    m = Member()

    async def boom(role, reason=None):
        raise error
    m.add_roles = boom
    assert run(shop.buy(guild(Role(), m), 1, 3))["status"] == "failed"
    assert db.sql("'refunded'")


def test_a_granted_role_is_marked_as_such(db):
    db.item = ROLE_ITEM
    run(shop.buy(guild(Role(), Member()), 1, 3))
    assert db.sql("SET granted = TRUE")[0][1] == (5,)


def test_a_role_paid_but_never_given_is_given_later(db):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "name": "VIP", "prize": False}]
    r, m = Role(), Member()
    run(shop.repair_ungranted(guild(r, m)))
    assert m.added == [r] and db.sql("SET granted = TRUE")


def test_or_refunded_if_it_still_cannot_be_given(db):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "name": "VIP", "prize": False}]
    run(shop.repair_ungranted(guild(Role(), Member(fail=True))))
    assert db.sql("'refunded'") and not db.sql("SET granted = TRUE")


@pytest.mark.parametrize("status", ["funds", "owned", "unavailable"])
def test_refusals_of_the_database_are_passed_through(db, status):
    db.item, db.buy_status = ROLE_ITEM, status
    m = Member()
    assert run(shop.buy(guild(Role(), m), 1, 3))["status"] == status
    assert m.added == []


def test_unknown_item_and_non_member(db):
    assert run(shop.buy(guild(member=Member()), 1, 3))["status"] == "unavailable"
    db.item = {**ROLE_ITEM, "kind": "title", "role_id": None}
    assert run(shop.buy(guild(member=None), 1, 3))["status"] == "not_member"


def test_expiry_removes_the_role_then_marks_the_purchase(db):
    r, m = Role(), Member()
    db.due = [{"id": 5, "user_id": 1, "kind": "role", "role_id": 7}]
    run(shop.expire_due(guild(r, m)))
    assert m.removed == [r] and db.sql("'expired'")[0][1] == (5,)


def test_a_failed_removal_stays_active_to_be_retried(db):
    db.due = [{"id": 5, "user_id": 1, "kind": "role", "role_id": 7}]
    run(shop.expire_due(guild(Role(), Member(fail=True))))
    assert db.sql("'expired'") == []


def test_a_role_still_paid_by_another_purchase_is_kept(db):
    m = Member()
    db.due, db.other = [{"id": 5, "user_id": 1, "kind": "role", "role_id": 7}], 1
    run(shop.expire_due(guild(Role(), m)))
    assert m.removed == [] and db.sql("'expired'")


def test_a_departed_member_or_a_title_simply_expires(db):
    db.due = [{"id": 5, "user_id": 1, "kind": "title", "role_id": None},
              {"id": 6, "user_id": 2, "kind": "role", "role_id": 7}]
    run(shop.expire_due(guild(Role(), None)))
    assert [c[1] for c in db.sql("'expired'")] == [(5,), (6,)]


@pytest.mark.parametrize("allow", [{"view_channel": True}, {"manage_messages": True}])
def test_a_role_opening_a_channel_is_not_sold(db, allow):
    db.item = ROLE_ITEM
    r = Role()
    channel = NS(overwrites_for=lambda role: discord.PermissionOverwrite(**allow))
    assert run(shop.buy(guild(r, Member(), [channel]), 1, 3))["status"] == "role_unavailable"


def test_a_deny_overwrite_is_harmless(db):
    db.item = ROLE_ITEM
    channel = NS(overwrites_for=lambda role: discord.PermissionOverwrite(send_messages=False))
    assert run(shop.buy(guild(Role(), Member(), [channel]), 1, 3))["status"] == "bought"


@pytest.mark.parametrize("name", ["Administration", "modération"])
def test_staff_role_names_are_never_sold(db, name):
    db.item = ROLE_ITEM
    r = Role()
    r.name = name
    assert run(shop.buy(guild(r, Member()), 1, 3))["status"] == "role_unavailable"


def test_a_role_discord_did_give_is_not_refunded(db):
    db.item = ROLE_ITEM
    r, m = Role(), Member()

    async def lost_answer(role, reason=None):
        m.roles.append(role)
        raise asyncio.TimeoutError()
    m.add_roles = lost_answer
    assert run(shop.buy(guild(r, m), 1, 3))["status"] == "bought"
    assert not db.sql("'refunded'")


def test_repair_refunds_a_role_that_became_dangerous(db):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "name": "VIP", "prize": False}]
    m = Member()
    run(shop.repair_ungranted(guild(Role(administrator=True), m)))
    assert m.added == [] and db.sql("'refunded'")


# ── Protège-série ────────────────────────────────────────────────────────────

class StreakDb:
    def __init__(self, gap, shield):
        from utils.database import streak_day  # jour de Paris, quel que soit le fuseau du poste
        self.row = {"last_active_date": streak_day() - timedelta(days=gap), "current_streak": 5,
                    "max_streak": 5, "xp_multiplier": 1.0}
        self.shield, self.used = shield, 0

    async def execute(self, sql, *a):
        if "UPDATE user_streaks" in sql:
            self.row = {**self.row, "current_streak": a[1], "xp_multiplier": a[4]}

    async def fetchrow(self, sql, *a):
        return self.row

    async def fetchval(self, sql, *a):
        assert "streak_shield" in sql
        if self.shield:
            self.used += 1
            return 1
        return None


@pytest.mark.parametrize("gap,shield,streak,used", [
    (2, True, 6, 1), (2, False, 1, 0), (3, True, 1, 0), (1, True, 6, 0),
])
def test_the_shield_saves_exactly_one_missed_day(gap, shield, streak, used):
    from utils.database import StreakManager
    d = StreakDb(gap, shield)
    assert run(StreakManager(d).update_voice_streak(9))["streak"] == streak
    assert d.used == used


# ── Portefeuille infini (GroFlex) ────────────────────────────────────────────

@pytest.mark.parametrize("roles,expected", [([Role(shop.INFINITE_ROLE_ID)], True), ([Role(7)], False)])
def test_the_infinite_wallet_follows_the_role(db, roles, expected):
    assert run(shop.mark_infinite(Member(roles))) is expected
    assert db.sql("infinite")[0][1] == (1, expected)


def test_buying_refreshes_the_flag_before_paying(db):
    db.item = {**ROLE_ITEM, "kind": "title"}
    run(shop.buy(guild(None, Member()), 1, 3))
    order = [sql for sql, _ in db.calls]
    assert next(i for i, s in enumerate(order) if "infinite" in s) < next(i for i, s in enumerate(order) if "wafi_buy" in s)


def test_losing_the_role_removes_the_privilege(db):
    run(shop.sync_infinite(NS(get_role=lambda i: NS(members=[NS(id=4)]))))
    assert db.sql("infinite")[-1][1] == ([4],)


def test_the_joke_balance_shows_minus_one():
    assert shop.shown(50, False) == "**50**" and shop.shown(50, True) == "**-1** (= ∞)"


# ── Dons et boost d'XP ───────────────────────────────────────────────────────

def person(uid, age=100, joined=100, bot=False):
    now = discord.utils.utcnow()
    return NS(id=uid, bot=bot, created_at=now - timedelta(days=age), joined_at=now - timedelta(days=joined))


@pytest.mark.parametrize("giver,receiver,status", [
    (person(1), person(1), "self"),
    (person(1), person(2, bot=True), "bot"),
    (person(1, age=10), person(2), "too_new"),
    (person(1, joined=2), person(2), "too_new"),
])
def test_gifts_refused_before_touching_the_database(db, giver, receiver, status):
    assert run(shop.give(giver, receiver, 10))["status"] == status
    assert not db.sql("wafi_give")


def test_a_gift_goes_through_one_atomic_function(db):
    assert run(shop.give(person(1), person(2), 10)) == {"status": "sent", "balance": 40}
    assert db.sql("wafi_give")[0][1] == (1, 2, 10, shop.GIFT_CAP)


@pytest.mark.parametrize("active,multiplier", [(1, 2), (None, 1)])
def test_the_xp_boost_doubles_only_while_active(db, active, multiplier):
    db.other = active
    assert run(shop.xp_boost(1)) == multiplier


def test_a_boost_multiplies_xp_and_never_coins(monkeypatch, uncapped):
    from cogs.gamification import xp
    got = {}

    async def streak(uid):
        return {"xp_multiplier": 1.5}

    async def add_xp(uid, amount):
        got["xp"] = amount
        return {"leveled_up": False}

    async def boost(uid):
        return 2

    async def earn(uid, amount, source):
        got["coins_base"] = amount
    monkeypatch.setattr(xp, "streak_manager", NS(get_streak=streak))
    monkeypatch.setattr(xp, "xp_manager", NS(add_xp=add_xp))
    monkeypatch.setattr(xp.shop, "xp_boost", boost)
    monkeypatch.setattr(xp.shop, "earn", earn)
    run(xp.XPCog.award_xp(NS(), 1, 10, "message"))
    assert got == {"xp": 30, "coins_base": 10}


@pytest.mark.parametrize("outcome,expected", [
    (RuntimeError("base"), "Don impossible"),
    ({"status": "funds", "balance": 0}, "infini"),
])
def test_donner_always_answers_and_explains_the_infinite_wallet(monkeypatch, db, outcome, expected):
    from cogs.system import shop as cog
    sent = []

    async def give(*a):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def send(message, **kw):
        sent.append(message)
    monkeypatch.setattr(cog.shop, "give", give)
    user = NS(id=1, mention="@a", roles=[Role(shop.INFINITE_ROLE_ID)])
    interaction = NS(user=user, guild=NS(id=1), response=NS(send_message=send, is_done=lambda: False))
    run(cog.ShopCog.donner.callback.__wrapped__(NS(), interaction, NS(id=2, mention="@b"), 10))
    assert expected in sent[0]


def test_only_one_message_per_minute_is_rewarded(monkeypatch, uncapped):
    from cogs.gamification import xp
    clock, rewarded = [1000.0], []

    async def streak(uid):
        return None

    async def add_xp(uid, amount):
        rewarded.append(uid)
        return {"leveled_up": False}

    async def boost(uid):
        return 1

    async def earn(*a):
        pass
    monkeypatch.setattr(xp.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(xp, "streak_manager", NS(get_streak=streak))
    monkeypatch.setattr(xp, "xp_manager", NS(add_xp=add_xp))
    monkeypatch.setattr(xp.shop, "xp_boost", boost)
    monkeypatch.setattr(xp.shop, "earn", earn)

    def send(uid, source="message"):
        run(xp.XPCog.award_xp(NS(), uid, 10, source))
    send(1); send(1); send(2)          # 2e message de 1 ignoré, 2 a son propre délai
    clock[0] += 59; send(1)
    clock[0] += 1; send(1)
    send(1, "quest"); send(1, "voice")  # le délai ne concerne que les messages
    assert rewarded == [1, 2, 1, 1, 1]


@pytest.mark.parametrize("granted,xp_added,coins_earned", [((0, 2), [], [2]), ((30, 0), [30], []), ((0, 0), [], [])])
def test_xp_and_coins_are_capped_independently(monkeypatch, granted, xp_added, coins_earned):
    from cogs.gamification import xp
    got_xp, got_coins = [], []

    async def grant(*a):
        return granted

    async def nothing(uid):
        return None

    async def add_xp(uid, amount):
        got_xp.append(amount)
        return {"leveled_up": False}

    async def boost(uid):
        return 1

    async def earn(uid, amount, source):
        got_coins.append(amount)
    monkeypatch.setattr(xp.activity, "grant", grant)
    monkeypatch.setattr(xp, "streak_manager", NS(get_streak=nothing))
    monkeypatch.setattr(xp, "xp_manager", NS(add_xp=add_xp))
    monkeypatch.setattr(xp.shop, "xp_boost", boost)
    monkeypatch.setattr(xp.shop, "earn", earn)
    run(xp.XPCog.award_xp(NS(), 1, 45, "voice"))
    assert (got_xp, got_coins) == (xp_added, coins_earned)


def test_quest_coins_are_not_paid_twice_by_the_xp_path(db):
    from utils import activity
    assert run(activity.grant(1, "quest", 60)) == (60, 0)
    run(shop.earn(1, 60, "quest"))
    assert not db.sql("wafi_move")


def test_a_redeployed_quest_pays_nothing_and_the_next_period_pays(db, monkeypatch):
    """La base refuse le second paiement d'une même clé (ci/test-wafi.sql) ; ici, le bot ne verse alors rien."""
    from cogs.gamification import weekly_quests as wq
    paid, awarded, notes = set(), [], []

    async def claim_xp(uid, quest_id):
        key = (uid, {1: "lundi", 2: "lundi", 3: "mardi"}[quest_id])  # 2 : redéploiement du même jour
        if key in paid:
            return None
        paid.add(key)
        return 20

    async def award_xp(uid, amount, source):
        awarded.append(amount)

    async def create(*a):
        notes.append(a)

    async def nothing(uid):
        return None

    monkeypatch.setattr(wq, "quest_manager", NS(claim_xp=claim_xp))
    monkeypatch.setattr(wq, "notification_manager", NS(create=create))
    cog = NS(bot=NS(get_cog=lambda name: NS(award_xp=award_xp)), _check_quest_achievements=nothing)
    got = [run(wq.WeeklyQuestsCog.grant(cog, 1, {"id": i, "title": "q"})) for i in (1, 2, 3)]
    assert got == [20, None, 20]
    assert awarded == [20, 20] and len(notes) == 2


def test_catch_up_ignores_unpayable_quests():
    from utils.database import QuestManager
    seen = []

    async def fetch(sql, *a):
        seen.append(sql)
        return []

    assert run(QuestManager(NS(fetch=fetch)).pending_users()) == []
    assert "NOT EXISTS (SELECT 1 FROM quest_payouts" in seen[0]


def test_a_bump_pays_through_the_capped_move(db):
    run(shop.bump_reward(9))
    assert db.sql("wafi_move")[0][1] == (9, 5, "bump", "Bump du serveur", None, 60)


def test_expired_quests_are_switched_off_before_anything_else(db):
    from utils.database import QuestManager
    db.other = 1  # les quêtes courantes existent déjà
    run(QuestManager(db).create_weekly_quests())
    assert "week_end < $1" in db.calls[0][0] and "is_active = FALSE" in db.calls[0][0]


@pytest.mark.parametrize("prize", [True, False])
def test_a_prize_role_already_held_is_paid_in_coins_and_never_tracked(db, prize):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "prize": prize, "name": "VIP"}]
    r = Role()
    m, dms = Member(roles=[r]), []

    async def send(text):
        dms.append(text)
    m.send = send
    run(shop.repair_ungranted(guild(r, m)))
    assert bool(db.sql("'refunded'")) is prize and len(dms) == int(prize)
    assert bool(db.sql("SET granted = TRUE")) is not prize and m.removed == []


def test_a_closed_dm_does_not_block_the_compensation(db):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "prize": True, "name": "VIP"}]
    r = Role()
    m = Member(roles=[r])

    async def send(text):
        raise discord.Forbidden(NS(status=403, reason="x"), "mp fermes")
    m.send = send
    run(shop.repair_ungranted(guild(r, m)))
    assert db.sql("'refunded'")


def test_a_boost_extended_during_the_loop_is_not_marked_expired(db):
    db.due = [{"id": 5, "user_id": 1, "kind": "xp_boost", "role_id": None}]
    run(shop.expire_due(guild()))
    assert "expires_at <= NOW()" in db.sql("'expired'")[0][0]


def test_the_grant_is_recorded_before_the_role_is_given(db):
    db.item = ROLE_ITEM
    m, seen = Member(), []

    async def add_roles(role, reason=None):
        seen.extend(db.sql("SET grant_started = TRUE"))
    m.add_roles = add_roles
    run(shop.buy(guild(Role(), m), 1, 3))
    assert seen and seen[0][1] == (5,)


def test_a_prize_whose_grant_was_interrupted_is_only_marked_granted(db):
    db.due = [{"id": 5, "user_id": 1, "role_id": 7, "prize": True, "name": "VIP", "grant_started": True}]
    r = Role()
    m = Member(roles=[r])
    run(shop.repair_ungranted(guild(r, m)))
    assert db.sql("SET granted = TRUE")[0][1] == (5,)
    assert not db.sql("'refunded'") and m.removed == [] and "grant_started" in db.calls[0][0]


def test_quests_command_does_not_promise_a_reward_already_paid(monkeypatch):
    from cogs.gamification import weekly_quests as wq
    quest = {"progress": 0, "target_value": 5, "completed": False, "xp_claimed": False, "already_rewarded": True,
             "difficulty": "easy", "period": "daily", "xp_reward": 20, "icon": "x", "title": "q", "description": "d"}
    sent = []

    async def progress(uid):
        return [quest]

    async def defer():
        pass

    async def send(embed):
        sent.append(embed)
    monkeypatch.setattr(wq, "quest_manager", NS(get_user_progress=progress))
    interaction = NS(user=NS(id=1), response=NS(defer=defer), followup=NS(send=send))
    run(inspect.unwrap(wq.WeeklyQuestsCog.quests_cmd.callback)(NS(), interaction))
    name = sent[0].fields[0].name
    assert "déjà récompensée" in name and "XP" not in name


def test_progress_tells_which_quests_were_already_rewarded():
    from utils.database import QuestManager
    seen = []

    async def fetch(sql, *a):
        seen.append(sql)
        return []
    run(QuestManager(NS(fetch=fetch)).get_user_progress(1))
    assert "quest_payouts" in seen[0] and "AS already_rewarded" in seen[0]
