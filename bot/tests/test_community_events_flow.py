"""Événements : cycle de vie rejoué à partir de la base (base et Discord factices)."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import community_events as ce, community_events_flow as flow  # noqa: E402
from utils.tenure import PARIS  # noqa: E402

START = datetime(2026, 12, 10, 21, tzinfo=PARIS)
END = START + timedelta(hours=2)
MIN = timedelta(minutes=1)
CATEGORY, ANNOUNCE, THREAD = 10, 20, 30


def http_error(cls=discord.HTTPException, status=500):
    return cls(N(status=status, reason="x"), "x")


def run(coro):
    return asyncio.run(coro)


class Store:
    """Reproduit les écritures de ``utils.community_events``."""

    def __init__(self):
        self.events, self.people, self.reminders, self.rows, self.notifications = {}, {}, set(), [], []
        self.transcripts = {}
        self.cfg = {"announce_channel_id": ANNOUNCE, "category_id": CATEGORY, "max_minutes": 240,
                    "member_creation": True, "member_weekly_max": 3, "member_day_max": 1, "day_max": 3}
        self.staff, self.muted, self.blocked = {9}, set(), False
        self.fail_set_voice = False

    def add(self, **changes):
        event = dict(id=len(self.events) + 1, guild_id=1, title="Soirée @everyone", description="", game_key=None,
                     game_name=None, starts_at=START, ends_at=END, capacity=None, organizer_id=9,
                     status="scheduled", channel_id=ANNOUNCE, message_id=1000, thread_id=THREAD,
                     voice_channel_id=None, start_announced=False, warned=False, closed_at=None, report=None,
                     report_published=False)
        event.update(changes)
        self.events[event["id"]] = event
        self.people[event["id"]] = []
        return event

    def join(self, event, user, answer="yes", at=START - timedelta(days=3)):
        self.people[event["id"]].append(
            {"user_id": user, "answer": answer, "signed_at": at, "yes_at": at if answer == "yes" else None})

    async def config(self):
        return dict(self.cfg)

    async def count_between(self, start, end, organizer_id=None, exclude_id=None):
        return sum(1 for e in self.events.values()
                   if e["status"] != "cancelled" and start <= e["starts_at"] < end
                   and organizer_id in (None, e["organizer_id"]) and e["id"] != exclude_id)

    async def count_created_since(self, organizer_id, since):
        return sum(1 for e in self.events.values() if e["organizer_id"] == organizer_id)

    async def game_name(self, key):
        return "War Dogs" if key == "war-dogs" else None

    async def get(self, i):
        return dict(self.events[i]) if i in self.events else None

    async def create(self, guild_id, title, description, game_key, starts_at, ends_at, capacity, organizer_id):
        return self.add(title=title, starts_at=starts_at, ends_at=ends_at, capacity=capacity,
                        message_id=None, thread_id=None, channel_id=None, organizer_id=organizer_id)["id"]

    async def delete(self, i):
        del self.events[i]

    async def pending(self):
        return [i for i, e in self.events.items() if e["status"] == "scheduled" or e["voice_channel_id"]
                or (e["status"] == "done" and not e["report_published"])
                or (e["status"] in ("done", "cancelled") and e["thread_id"])]

    async def events_role_ids(self):
        return [555]

    async def set_announce_channel(self, channel_id):
        self.cfg["announce_channel_id"] = channel_id

    async def save_transcript(self, i, entries):
        self.transcripts[i] = entries

    async def clear_thread(self, i):
        self.events[i]["thread_id"] = None

    async def purge_transcripts(self):
        pass

    async def set_message(self, i, channel_id, message_id):
        self.events[i].update(channel_id=channel_id, message_id=message_id)

    async def set_thread(self, i, thread_id):
        self.events[i]["thread_id"] = thread_id

    async def set_voice(self, i, channel_id):
        if self.fail_set_voice:
            raise RuntimeError("base indisponible")
        e = self.events[i]
        if e["voice_channel_id"] or e["status"] != "scheduled":
            return False
        e["voice_channel_id"] = channel_id
        return True

    async def clear_voice(self, i):
        self.events[i]["voice_channel_id"] = None

    async def by_voice(self, channel_id):
        return next((dict(e) for e in self.events.values()
                     if e["voice_channel_id"] == channel_id and e["status"] == "scheduled"), None)

    def _claim(self, i, flag):
        if self.events[i][flag]:
            return False
        self.events[i][flag] = True
        return True

    async def claim_start(self, i):
        return self._claim(i, "start_announced")

    async def claim_warning(self, i):
        return self._claim(i, "warned")

    async def release_warning(self, i):
        self.events[i]["warned"] = False

    async def update(self, i, title, description, game_key, starts_at, ends_at, capacity):
        e = self.events[i]
        e["warned"] = e["warned"] and e["ends_at"] == ends_at
        e["start_announced"] = e["start_announced"] and e["starts_at"] == starts_at
        e.update(title=title, description=description, game_key=game_key, starts_at=starts_at,
                 ends_at=ends_at, capacity=capacity)

    async def extend(self, i, ends_at):
        self.events[i].update(ends_at=ends_at, warned=False)

    async def cancel(self, i):
        e = self.events.get(i)
        if not e or e["status"] != "scheduled":
            return False
        e["status"] = "cancelled"
        return True

    async def close(self, i, closed_at, report):
        e = self.events[i]
        if e["status"] != "scheduled":
            return False
        e.update(status="done", closed_at=closed_at, report=report)
        return True

    async def claim_report(self, i):
        return self.events[i]["status"] == "done" and self._claim(i, "report_published")

    async def release_report(self, i):
        self.events[i]["report_published"] = False

    async def signup(self, i, user, answer):
        self.join(self.events[i], user, answer)
        return "ok"

    async def signups(self, i):
        return [dict(r) for r in self.people[i]]

    async def sent_reminders(self, i):
        return {(u, k) for e, u, k in self.reminders if e == i}

    async def claim_reminder(self, i, user, kind):
        if (i, user, kind) in self.reminders:
            return False
        self.reminders.add((i, user, kind))
        return True

    async def notify_start(self, i, user, title, description):
        if await self.claim_reminder(i, user, "start"):
            self.notifications.append((user, description))

    async def presence(self, i):
        return [dict(r) for r in self.rows if r["event_id"] == i]

    async def open_presence(self, i, user, at):
        e = self.events[i]
        if e["status"] == "scheduled" and at < e["ends_at"] and not any(
                r["event_id"] == i and r["user_id"] == user and r["left_at"] is None for r in self.rows):
            self.rows.append({"event_id": i, "user_id": user, "joined_at": at, "left_at": None})

    async def close_presence(self, i, user, at):
        for r in self.rows:
            if r["event_id"] == i and r["left_at"] is None and user in (None, r["user_id"]):
                r["left_at"] = max(r["joined_at"], min(at, self.events[i]["ends_at"]))


class Member:
    def __init__(self, i, bot=False, closed_dms=False):
        self.id, self.bot, self.closed_dms, self.dms = i, bot, closed_dms, []
        self.guild, self.roles = None, []

    async def send(self, content=None, **kwargs):
        assert kwargs["allowed_mentions"].users is False
        if self.closed_dms:
            raise http_error(discord.Forbidden, 403)
        self.dms.append(content)


class Message:
    def __init__(self, channel, i):
        self.channel, self.id = channel, i

    async def edit(self, **kwargs):
        if self.channel.message_gone:
            raise http_error(discord.NotFound, 404)
        assert kwargs["allowed_mentions"].users is False
        self.channel.edits.append(kwargs)

    async def create_thread(self, **kwargs):
        return N(id=THREAD)


class Channel:
    def __init__(self, i, name="salon", category_id=None, guild=None):
        self.id, self.name, self.category_id, self.guild = i, name, category_id, guild
        self.sent, self.edits, self.members = [], [], []
        self.message_gone = self.broken = False
        self.messages, self.history_broken, self.delete_broken = [], False, False

    async def history(self, limit=100, oldest_first=False):
        if self.history_broken:
            raise http_error()
        for m in self.messages:
            yield m

    async def send(self, content=None, **kwargs):
        if self.broken:
            raise http_error()
        self.sent.append((content, kwargs))
        return Message(self, 1000 + len(self.sent))

    def get_partial_message(self, i):
        return Message(self, i)

    async def delete(self, reason=None):
        if self.delete_broken:
            raise http_error()
        self.guild.channels.pop(self.id)
        self.guild.deleted.append(self.id)


class Category(Channel):
    overwrites = {}


class Guild:
    id, owner_id, chunked = 1, 777, True

    def __init__(self):
        self.me = Member(1)
        self.members, self.channels, self.deleted, self.created = {}, {}, [], []
        self.channels[CATEGORY] = Category(CATEGORY)
        self.channels[ANNOUNCE] = Channel(ANNOUNCE, guild=self)
        self.channels[THREAD] = Channel(THREAD, guild=self)

    async def fetch_member(self, i):
        raise discord.NotFound(N(status=404, reason="absent"), "absent")

    def member(self, i, **kw):
        self.members[i] = Member(i, **kw)
        self.members[i].guild = self
        return self.members[i]

    def get_member(self, i):
        return self.members.get(i)

    def get_channel(self, i):
        return self.channels.get(i)

    get_channel_or_thread = get_channel

    async def fetch_channel(self, i):
        raise http_error(discord.NotFound, 404)

    def get_role(self, i):
        return None

    @property
    def voice_channels(self):
        return [c for c in self.channels.values() if c.category_id == CATEGORY]

    async def create_voice_channel(self, name, category, overwrites, reason):
        i = 5000 + len(self.created)
        channel = Channel(i, name, category.id, self)
        self.channels[i] = channel
        self.created.append((channel, overwrites))
        return channel


@pytest.fixture
def world(monkeypatch):
    store, guild = Store(), Guild()
    for name in dir(Store):
        if not name.startswith("_") and name not in ("add", "join"):
            monkeypatch.setattr(ce, name, getattr(store, name))

    async def no_mute(_):
        return None

    async def right(member):
        return member.id in store.staff

    async def muted(member):
        return member.id in store.muted

    async def blocked(guild_id, text):
        return store.blocked

    monkeypatch.setattr(flow, "CategoryType", Category)
    monkeypatch.setattr(flow, "base_overwrites", lambda g, c, m: {"base": True})
    monkeypatch.setattr(flow, "mute_role_id", no_mute)
    monkeypatch.setattr(ce, "has_events_right", right)
    monkeypatch.setattr(flow, "is_muted", muted)
    monkeypatch.setattr(flow.ads, "has_blocked_word", blocked)
    return store, guild


def tick(guild, at):
    run(flow.tick(guild, at))


def test_reminders_and_channel_survive_restarts_without_duplicates(world):
    store, guild = world
    event = store.add()
    yes, maybe = guild.member(101), guild.member(102)
    guild.member(103, closed_dms=True)
    for user, answer in ((101, "yes"), (102, "maybe"), (103, "yes")):
        store.join(event, user, answer)
    for at in (START - timedelta(hours=24), START - timedelta(hours=23)):
        tick(guild, at)
    assert len(yes.dms) == 1 and maybe.dms == [] and guild.created == []
    tick(guild, START - 60 * MIN)
    tick(guild, START - 59 * MIN)
    assert len(yes.dms) == 2 and len(maybe.dms) == 1 and "20:30" in maybe.dms[0]
    tick(guild, START - 30 * MIN)
    tick(guild, START - 29 * MIN)
    assert len(guild.created) == 1 and guild.created[0][1] == {"base": True}
    assert guild.created[0][0].name.endswith("· n°1")
    tick(guild, START)
    tick(guild, START + MIN)
    sent = guild.channels[THREAD].sent
    mentions = [(c, k) for c, k in sent if c and c.startswith("<@")]
    assert len(mentions) == 1 and mentions[0][0] == "<@101> <@103>"
    assert sorted(u.id for u in mentions[0][1]["allowed_mentions"].users) == [101, 103]
    assert all(k["allowed_mentions"].users is False for c, k in sent if not (c or "").startswith("<@"))
    assert sorted(u for u, _ in store.notifications) == [101, 103]
    assert f"/channels/1/{guild.created[0][0].id}" in store.notifications[0][1]


def test_crash_between_channel_creation_and_write_reuses_the_channel(world):
    store, guild = world
    store.add()
    store.fail_set_voice = True
    tick(guild, START - 20 * MIN)
    store.fail_set_voice = False
    tick(guild, START - 19 * MIN)
    assert len(guild.created) == 1 and store.events[1]["voice_channel_id"] == guild.created[0][0].id


def test_voice_presence_warning_close_and_report(world):
    store, guild = world
    event = store.add()
    store.join(event, 101)
    one, two, robot = guild.member(101), guild.member(102), guild.member(900, bot=True)
    tick(guild, START - 30 * MIN)
    channel = guild.created[0][0]
    run(flow.voice_change(one, None, channel, START))
    run(flow.voice_change(robot, None, channel, START))
    run(flow.voice_change(two, None, channel, START + 5 * MIN))
    channel.members = [one, two, robot]
    tick(guild, START + 6 * MIN)
    run(flow.voice_change(two, channel, None, START + 9 * MIN))
    channel.members = [one, robot]
    tick(guild, END - 10 * MIN)
    tick(guild, END - 9 * MIN)
    assert [c for c, _ in channel.sent] == ["⏳ Fermeture dans 10 min."]
    tick(guild, END)
    tick(guild, END + MIN)
    done = store.events[1]
    assert done["status"] == "done" and done["voice_channel_id"] is None and channel.id in guild.deleted
    assert done["report"] == {"attended": [101], "yes_total": 1, "yes_attended": 1, "peak": 2,
                              "duration_seconds": 7200}
    reports = [k for c, k in guild.channels[ANNOUNCE].sent if "embed" in k]
    assert len(reports) == 1 and reports[0]["allowed_mentions"].users is False
    assert THREAD not in guild.channels and done["thread_id"] is None and 1 in store.transcripts


def test_bot_stopped_past_the_end_closes_presences_at_the_end(world):
    store, guild = world
    store.add()
    one = guild.member(101)
    tick(guild, START - 30 * MIN)
    run(flow.voice_change(one, None, guild.created[0][0], START))
    tick(guild, END + timedelta(hours=5))
    assert store.rows[0]["left_at"] == END and store.events[1]["report"]["attended"] == [101]
    assert guild.created[0][0].id in guild.deleted


def test_restart_resynchronises_presences(world):
    store, guild = world
    store.add()
    one, two = guild.member(101), guild.member(102)
    tick(guild, START - 30 * MIN)
    channel = guild.created[0][0]
    run(flow.voice_change(one, None, channel, START))
    channel.members = [two]  # pendant l'arrêt : 101 est parti, 102 est arrivé
    tick(guild, START + 20 * MIN)
    by_user = {r["user_id"]: r for r in store.rows}
    assert by_user[101]["left_at"] == START + 20 * MIN and by_user[102]["left_at"] is None


@pytest.mark.parametrize("listener", [True, False])
def test_channel_deleted_by_hand_closes_with_report(world, listener):
    store, guild = world
    store.add()
    tick(guild, START - 30 * MIN)
    channel = guild.created[0][0]
    guild.channels.pop(channel.id)
    if listener:
        run(flow.channel_deleted(guild, channel.id, START + 30 * MIN))
    else:
        tick(guild, START + 30 * MIN)
    assert store.events[1]["status"] == "done" and store.events[1]["report"]["duration_seconds"] == 1800
    assert len(guild.created) == 1


def test_postponed_event_removes_the_channel_and_keeps_sent_reminders(world):
    store, guild = world
    event = store.add()
    store.join(event, 101)
    one = guild.member(101)
    tick(guild, START - timedelta(hours=24))
    tick(guild, START - 30 * MIN)
    channel = guild.created[0][0]
    later = START + timedelta(days=2)
    result = run(flow.modify(guild, 1, {"starts_at": later}, now=START - 29 * MIN))
    assert result["status"] == "ok" and channel.id in guild.deleted
    assert store.events[1]["status"] == "scheduled" and store.events[1]["voice_channel_id"] is None
    assert "Horaire modifié" in one.dms[-1]
    run(flow.channel_deleted(guild, channel.id, START - 28 * MIN))  # écho de notre suppression
    count = len(one.dms)
    tick(guild, later - timedelta(hours=24))
    assert len(one.dms) == count  # le rappel de la veille n'est pas rejoué


def test_modify_refusals(world):
    store, guild = world
    event = store.add()
    store.join(event, 101)
    store.join(event, 102)
    now = START - timedelta(days=1)
    for changes in ({"capacity": 1}, {"minutes": 300}, {"starts_at": now - MIN}, {"title": " "}):
        assert run(flow.modify(guild, 1, changes, now=now))["status"] == "invalid"
    assert run(flow.modify(guild, 1, {"starts_at": START + MIN}, now=START + MIN))["status"] == "invalid"


def test_cancel_warns_signups_and_removes_the_channel(world):
    store, guild = world
    event = store.add()
    store.join(event, 101, "maybe")
    one = guild.member(101)
    tick(guild, START - 30 * MIN)
    assert run(flow.cancel(guild, 1, now=START - 20 * MIN))["status"] == "ok"
    assert "annulé" in one.dms[-1] and guild.created[0][0].id in guild.deleted
    assert guild.channels[ANNOUNCE].edits[-1]["view"] is None
    assert run(flow.cancel(guild, 1))["status"] == "invalid"


def test_extension_is_reserved_and_capped(world):
    store, guild = world
    store.add(ends_at=START + timedelta(hours=3, minutes=45))
    organizer, other = guild.member(9), guild.member(101)
    warned = START + timedelta(hours=3, minutes=36)
    assert "Réservé" in run(flow.extend(guild, 1, other, now=warned))
    assert "✅" in run(flow.extend(guild, 1, organizer, now=warned))
    assert store.events[1]["ends_at"] == START + timedelta(hours=4)
    assert "déjà" in run(flow.extend(guild, 1, organizer, now=warned))  # second clic
    assert store.events[1]["ends_at"] == START + timedelta(hours=4)
    assert "maximale" in run(flow.extend(guild, 1, organizer, now=START + timedelta(hours=3, minutes=55)))


def create(guild, actor=9, **changes):
    values = dict(title="Soirée <@123>", description="@everyone", game_key=None, starts_at=START,
                  minutes=60, capacity=None, now=START - timedelta(days=1))
    values.update(changes)
    if actor not in guild.members:
        guild.member(actor)
    return run(flow.create(guild, actor, **values))


@pytest.mark.parametrize("key", ["announce_channel_id", "category_id"])
def test_nothing_is_created_without_settings(world, key):
    store, guild = world
    store.cfg[key] = None
    assert create(guild)["status"] == "not_configured" and store.events == {}


def test_create_publishes_without_mentions(world):
    store, guild = world
    assert create(guild) == {"status": "ok", "id": 1}
    _, kwargs = guild.channels[ANNOUNCE].sent[0]
    assert kwargs["allowed_mentions"].users is False and kwargs["allowed_mentions"].everyone is False
    assert [i.custom_id for i in kwargs["view"].children] == ["cevent:yes:1", "cevent:maybe:1", "cevent:no:1"]
    assert store.events[1]["thread_id"] == THREAD


def test_failed_announcement_creates_nothing(world):
    store, guild = world
    guild.channels[ANNOUNCE].broken = True
    assert create(guild)["status"] == "failed" and store.events == {}


def test_deleted_announcement_does_not_block_signup_or_close(world):
    store, guild = world
    store.add()
    guild.member(101)
    guild.channels[ANNOUNCE].message_gone = True
    assert run(flow.signup(guild, 1, 101, "yes", now=START - MIN)) == "ok"
    assert run(flow.signup(guild, 1, 555, "yes")) == "not_member"
    tick(guild, END)
    assert store.events[1]["status"] == "done" and store.events[1]["report_published"]


def test_failed_report_is_retried(world):
    store, guild = world
    store.add()
    guild.channels[ANNOUNCE].broken = True
    tick(guild, END)
    assert not store.events[1]["report_published"] and THREAD in guild.channels  # le fil reste tant que le compte rendu manque
    guild.channels[ANNOUNCE].broken = False
    tick(guild, END + MIN)
    assert store.events[1]["report_published"] and len(guild.channels[ANNOUNCE].sent) == 1
    assert THREAD not in guild.channels


def test_missing_announcement_is_published_once_after_a_crash(world):
    store, guild = world
    store.add(message_id=None, thread_id=None, channel_id=None)
    tick(guild, START - timedelta(days=1))
    tick(guild, START - timedelta(days=1))
    assert len(guild.channels[ANNOUNCE].sent) == 1
    assert store.events[1]["message_id"] and store.events[1]["thread_id"] == THREAD


def test_failed_refresh_is_retried(world):
    store, guild = world
    store.add()
    channel = guild.channels[ANNOUNCE]
    real, channel.get_partial_message = channel.get_partial_message, lambda i: (_ for _ in ()).throw(http_error())
    run(flow.refresh(guild, 1, START - timedelta(days=1)))
    assert 1 in flow._stale
    channel.get_partial_message = real
    tick(guild, START - timedelta(days=1))
    assert channel.edits and 1 not in flow._stale


def test_orphan_voice_channel_of_a_closed_event_is_removed(world):
    store, guild = world
    store.add(status="cancelled")
    guild.channels[6000] = Channel(6000, "🎉 Soirée · n°1", CATEGORY, guild)
    guild.channels[6001] = Channel(6001, "Autre salon", CATEGORY, guild)
    tick(guild, START)
    assert 6000 in guild.deleted and 6001 not in guild.deleted


# ── Événements créés par les membres ─────────────────────────────────────────

MEMBER = 200
DAY = timedelta(days=1)


def post(guild, actor=MEMBER, **changes):
    return create(guild, actor, **changes)


def test_member_creates_and_becomes_organizer(world):
    store, guild = world
    assert post(guild)["status"] == "ok" and store.events[1]["organizer_id"] == MEMBER


def test_unknown_or_muted_member_cannot_create(world):
    store, guild = world
    assert run(flow.create(guild, 555, title="T", description="", game_key=None, starts_at=START, minutes=60,
                           capacity=None, now=START - DAY))["status"] == "forbidden"
    store.muted.add(MEMBER)
    assert post(guild)["status"] == "forbidden" and store.events == {}
    assert post(guild, 9)["status"] == "ok"  # le staff, lui, passe


def test_fourth_event_of_the_week_is_refused(world):
    store, guild = world
    for i in range(3):  # lundi, mercredi, vendredi
        assert post(guild, starts_at=START + DAY * (i * 2 - 3), now=START - 5 * DAY)["status"] == "ok"
    refused = post(guild, starts_at=START + DAY * 2)  # samedi, même semaine
    assert refused["status"] == "quota" and "3 événements cette semaine" in refused["error"]
    assert post(guild, starts_at=START + DAY * 4)["status"] == "ok"  # lundi suivant : autre semaine
    assert len(store.events) == 4


def test_two_events_the_same_day_are_refused(world):
    store, guild = world
    assert post(guild)["status"] == "ok"
    refused = post(guild, starts_at=START + timedelta(hours=1))
    assert refused["status"] == "quota" and refused["error"] == "Tu as déjà un événement ce jour-là."
    assert post(guild, starts_at=START + DAY)["status"] == "ok"


def test_fourth_event_of_the_day_is_refused_for_members_only(world):
    store, guild = world
    for user in (201, 202, 203):
        assert post(guild, user)["status"] == "ok"
    refused = post(guild, 204)
    assert refused["status"] == "quota" and refused["error"] == "Ce jour-là compte déjà 3 événements."
    assert post(guild, 9)["status"] == "ok"  # le staff est exempt


def test_staff_has_no_limits(world):
    store, guild = world
    for i in range(5):
        assert post(guild, 9, starts_at=START + timedelta(hours=i))["status"] == "ok"
    assert len(store.events) == 5


def test_cancelled_events_do_not_count(world):
    store, guild = world
    assert post(guild)["status"] == "ok"
    assert post(guild)["status"] == "quota"
    assert run(flow.cancel(guild, 1, actor_id=MEMBER))["status"] == "ok"
    assert post(guild)["status"] == "ok"


def test_week_runs_monday_to_sunday_across_a_clock_change():
    # Passage à l'heure d'été : dimanche 29 mars 2026. Lundi 23 mars 00:00 (+01) au 30 mars 00:00 (+02).
    monday, nxt = ce.week_bounds(datetime(2026, 3, 29, 23, 30, tzinfo=PARIS))
    assert monday == datetime(2026, 3, 22, 23, tzinfo=timezone.utc)
    assert nxt == datetime(2026, 3, 29, 22, tzinfo=timezone.utc)
    start, end = ce.day_bounds(datetime(2026, 3, 29, 12, tzinfo=PARIS))
    assert end - start == timedelta(hours=23)
    # Lundi 00:00 (+02) appartient à la nouvelle semaine, dimanche 23:59 à l'ancienne.
    assert ce.week_bounds(datetime(2026, 3, 30, 0, 0, tzinfo=PARIS))[0] == nxt
    assert ce.week_bounds(datetime(2026, 3, 29, 23, 59, tzinfo=PARIS))[0] == monday


def test_clock_change_week_counts_every_day(world):
    store, guild = world
    base = datetime(2026, 3, 22, 20, tzinfo=PARIS)  # dimanche avant le changement : semaine précédente
    now = datetime(2026, 3, 1, tzinfo=PARIS)
    assert post(guild, starts_at=base, now=now)["status"] == "ok"
    for day in (23, 25, 29):  # lundi, mercredi, dimanche 23:30 de la même semaine
        starts = datetime(2026, 3, day, 23, 30 if day == 29 else 20, tzinfo=PARIS)
        assert post(guild, starts_at=starts, now=now)["status"] == "ok", day
    # Lundi 30 mars 00:30 (+02) : nouvelle semaine, trois places libres encore.
    assert post(guild, starts_at=datetime(2026, 3, 30, 0, 30, tzinfo=PARIS), now=now)["status"] == "ok"
    assert post(guild, starts_at=datetime(2026, 3, 27, 20, tzinfo=PARIS), now=now)["status"] == "quota"


def test_closed_creation_and_zero_limits_refuse_members_not_staff(world):
    store, guild = world
    for key, value in (("member_creation", False), ("day_max", 0), ("member_weekly_max", 0)):
        store.cfg.update(member_creation=True, day_max=3, member_weekly_max=3)
        store.cfg[key] = value
        assert post(guild)["status"] == "quota" and store.events == {}, key
        assert post(guild, 9)["status"] == "ok"
        store.events.clear()


def test_limits_are_adjustable(world):
    store, guild = world
    store.cfg.update(member_weekly_max=1)
    assert post(guild)["status"] == "ok"
    assert "1 événement cette semaine" in post(guild, starts_at=START + DAY)["error"]
    store.cfg.update(member_weekly_max=5, member_day_max=2)
    assert post(guild, starts_at=START + timedelta(hours=1))["status"] == "ok"
    assert "2 événements ce jour-là" in post(guild, starts_at=START + timedelta(hours=2))["error"]


@pytest.mark.parametrize("text", ["https://exemple.fr", "voir www.exemple.fr", "[ici](http://x.fr)",
                                   "discord.gg/abcdef", "discord.com/invite/abcdef"])
def test_members_cannot_post_links_but_staff_can(world, text):
    store, guild = world
    assert post(guild, title=f"Soirée {text}")["status"] == "invalid"
    assert post(guild, description=f"Infos : {text}")["status"] == "invalid" and store.events == {}
    assert post(guild, 9, description=text)["status"] == "ok"


def test_members_cannot_use_blocked_words(world):
    store, guild = world
    store.blocked = True
    assert post(guild)["status"] == "invalid" and "mot interdit" in post(guild)["error"]
    assert post(guild, 9)["status"] == "ok"


def test_member_modifies_only_own_events(world):
    store, guild = world
    post(guild)
    guild.member(201)
    other = run(flow.modify(guild, 1, {"title": "Autre"}, actor_id=201, now=START - DAY))
    assert other["status"] == "forbidden" and store.events[1]["title"] != "Autre"
    assert run(flow.cancel(guild, 1, actor_id=201))["status"] == "forbidden"
    assert run(flow.modify(guild, 1, {"title": "Mieux"}, actor_id=MEMBER, now=START - DAY))["status"] == "ok"
    guild.member(9)
    assert run(flow.modify(guild, 1, {"title": "Staff"}, actor_id=9, now=START - DAY))["status"] == "ok"
    assert run(flow.cancel(guild, 1, actor_id=9))["status"] == "ok"


def test_member_modification_filters_links_staff_exempt(world):
    store, guild = world
    post(guild)
    bad = run(flow.modify(guild, 1, {"description": "https://x.fr"}, actor_id=MEMBER, now=START - DAY))
    assert bad["status"] == "invalid"
    guild.member(9)
    assert run(flow.modify(guild, 1, {"description": "https://x.fr"}, actor_id=9, now=START - DAY))["status"] == "ok"


def test_moving_to_a_full_day_or_week_is_refused(world):
    store, guild = world
    for user in (201, 202, 203):
        post(guild, user, starts_at=START + DAY)  # vendredi plein
    post(guild)  # jeudi
    moved = run(flow.modify(guild, 4, {"starts_at": START + DAY + timedelta(hours=1)}, actor_id=MEMBER,
                            now=START - DAY))
    assert moved["status"] == "quota" and "3 événements" in moved["error"]
    assert store.events[4]["starts_at"] == START
    # Même jour : son propre événement ne compte pas contre lui.
    ok = run(flow.modify(guild, 4, {"starts_at": START + timedelta(hours=1)}, actor_id=MEMBER, now=START - DAY))
    assert ok["status"] == "ok"
    guild.member(9)  # le staff déplace sans limite
    assert run(flow.modify(guild, 4, {"starts_at": START + DAY}, actor_id=9, now=START - DAY))["status"] == "ok"


def test_moving_to_a_day_with_another_own_event_is_refused(world):
    store, guild = world
    post(guild)
    post(guild, starts_at=START + DAY)
    moved = run(flow.modify(guild, 2, {"starts_at": START + timedelta(hours=1)}, actor_id=MEMBER, now=START - DAY))
    assert moved["status"] == "quota" and "ce jour-là" in moved["error"]


def test_duration_cap_applies_to_members(world):
    store, guild = world
    assert post(guild, minutes=241)["status"] == "invalid"


def test_muted_organizer_cannot_modify_or_cancel(world):
    store, guild = world
    assert post(guild)["status"] == "ok"
    store.muted.add(MEMBER)
    assert run(flow.modify(guild, 1, {"title": "Autre"}, actor_id=MEMBER, now=START - DAY))["status"] == "forbidden"
    assert run(flow.cancel(guild, 1, actor_id=MEMBER))["status"] == "forbidden"


def test_member_missing_from_cache_is_fetched(world):
    store, guild = world
    found = guild.member(MEMBER)
    del guild.members[MEMBER]

    async def fetch(i):
        return found
    guild.fetch_member = fetch
    assert post(guild)["status"] == "ok"


def test_create_then_cancel_loop_is_capped(world):
    store, guild = world
    for i in range(flow.CREATION_BURST):  # des jours différents, chacun annulé aussitôt
        event = post(guild, starts_at=START + DAY * (i * 6))
        assert event["status"] == "ok", i
        store.events[event["id"]]["status"] = "cancelled"
    refused = post(guild, starts_at=START + DAY * 27)
    assert refused["status"] == "quota" and "annulés compris" in refused["error"]


def test_stage_channel_takes_no_thread_and_mentions_go_to_the_channel():
    stage = object.__new__(discord.StageChannel)
    assert not flow._takes_threads(stage) and not flow._takes_threads(object.__new__(discord.VoiceChannel))
    assert flow._takes_threads(object.__new__(discord.TextChannel))


def message(content, author=5, name="Membre", bot=False, kind=discord.MessageType.default, files=()):
    return N(type=kind, content=content, created_at=START, embeds=[], attachments=[N(filename=f) for f in files],
             author=N(id=author, display_name=name, bot=bot))


def test_thread_is_transcribed_then_deleted_when_the_event_ends(world):
    store, guild = world
    store.add()
    guild.channels[THREAD].messages = [
        message("Salut tout le monde", files=("photo.png",)),
        message("Début", kind=discord.MessageType.thread_created),
        message("🎬 C'est parti !", author=1, name="Hermes", bot=True)]
    tick(guild, END)
    tick(guild, END + MIN)
    entries = store.transcripts[1]
    assert [e["content"] for e in entries] == ["Salut tout le monde", "🎬 C'est parti !"]
    assert entries[0]["attachments"] == ["photo.png"] and entries[1]["bot"] is True
    assert THREAD not in guild.channels and store.events[1]["thread_id"] is None


def test_cancelled_event_thread_is_transcribed_and_deleted(world):
    store, guild = world
    store.add(status="cancelled")
    guild.channels[THREAD].messages = [message("Dommage")]
    tick(guild, START - 5 * DAY)
    assert store.transcripts[1][0]["content"] == "Dommage" and THREAD not in guild.channels


def test_unreadable_or_undeletable_thread_is_retried_without_losing_the_transcript(world):
    store, guild = world
    store.add(status="cancelled")
    thread = guild.channels[THREAD]
    thread.messages = [message("Garde-moi")]
    thread.history_broken = True
    tick(guild, START)
    assert 1 not in store.transcripts and THREAD in guild.channels and store.events[1]["thread_id"] == THREAD
    thread.history_broken, thread.delete_broken = False, True
    tick(guild, START + MIN)
    assert store.transcripts[1][0]["content"] == "Garde-moi" and store.events[1]["thread_id"] == THREAD
    thread.delete_broken = False
    tick(guild, START + 2 * MIN)
    assert THREAD not in guild.channels and store.events[1]["thread_id"] is None


def test_announce_channel_permissions_for_a_read_only_channel_with_open_threads():
    guild = N(default_role="everyone", me="bot")
    animator, mute = "animator", "mute"
    overwrites = flow.announce_overwrites(guild, None, [animator], mute)
    everyone = overwrites["everyone"]
    assert everyone.view_channel and everyone.send_messages is False and everyone.create_public_threads is False
    assert everyone.create_private_threads is False and everyone.send_messages_in_threads is True
    assert overwrites[animator].send_messages and overwrites[animator].create_public_threads
    assert overwrites["bot"].manage_threads and overwrites["bot"].create_public_threads
    assert overwrites[mute].send_messages is False and overwrites[mute].send_messages_in_threads is False


def test_announce_channel_is_created_in_the_animation_category_and_becomes_the_announce_channel(world, monkeypatch):
    store, guild = world
    created = []
    class Role:
        def __init__(self, i):
            self.id = i

    animator = Role(555)
    guild.default_role = Role(1)
    guild.get_role = lambda i: animator if i == 555 else None
    guild.channels[flow.ANNOUNCE_CATEGORY_ID] = Category(flow.ANNOUNCE_CATEGORY_ID)
    guild.channels[flow.ANNOUNCE_CATEGORY_ID].overwrites = {}

    async def create_text_channel(name, **kwargs):
        created.append((name, kwargs))
        return N(id=999, name=name)

    guild.create_text_channel = create_text_channel
    monkeypatch.setattr(flow.settings, "get_role", lambda g, key: None)
    result = run(flow.create_announce_channel(guild))
    assert result == {"status": "ok", "id": "999", "name": "annonces-animations"}
    name, kwargs = created[0]
    assert kwargs["category"] is guild.channels[flow.ANNOUNCE_CATEGORY_ID]
    assert kwargs["overwrites"][guild.default_role].send_messages is False
    assert kwargs["overwrites"][animator].create_public_threads is True
    assert store.cfg["announce_channel_id"] == 999


def test_announce_channel_needs_the_category(world):
    store, guild = world
    assert run(flow.create_announce_channel(guild))["status"] == "invalid"


# ── Organisateur anonymisé par la purge RGPD (organizer_id NULL) ─────────────

def test_event_without_organizer_is_shown_as_former_member_and_kept_by_staff(world):
    from utils import community_events_views as views
    store, guild = world
    store.add(organizer_id=None)
    description = views.render(store.events[1], []).description
    assert "Ancien membre" in description and "<@None>" not in description
    other, _staff = guild.member(101), guild.member(9)
    # Personne ne devient organisateur par défaut : refus pour un membre, rien pour le bouton.
    assert run(flow.modify(guild, 1, {"title": "Autre"}, actor_id=101, now=START - DAY))["status"] == "forbidden"
    assert run(flow.cancel(guild, 1, actor_id=101))["status"] == "forbidden"
    assert "Réservé" in run(flow.extend(guild, 1, other, now=START + MIN))
    assert run(flow.cancel(guild, 1, actor_id=9))["status"] == "ok"  # le staff garde la main
