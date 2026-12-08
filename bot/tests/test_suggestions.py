"""Suggestions : règles, quotas, votes, décisions, fils de discussion."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import discord
import pytest

from utils import settings, suggestions

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def http_error(status=500):
    return discord.HTTPException(N(status=status, reason="x"), "x")


class Message:
    def __init__(self, channel, i, **kw):
        self.channel, self.id = channel, i
        self.content = kw.get("content", "")
        self.author = kw.get("author", N(id=5, bot=False, display_name="Auteur", display_avatar=N(url="u")))
        self.attachments, self.reactions = kw.get("attachments", []), kw.get("reactions", [])
        self.created_at, self.jump_url = NOW, f"https://discord.com/channels/1/{channel.id}/{i}"
        self.edits = []

    async def edit(self, **kw):
        if self.channel.broken_edit:
            raise http_error()
        self.edits.append(kw)

    async def delete(self):
        self.channel.deleted.append(self.id)

    async def create_thread(self, name, auto_archive_duration):
        if self.channel.no_thread:
            raise http_error()
        thread = Thread(5000 + self.id, name)
        self.channel.guild.channels[thread.id] = thread
        return thread


class Thread:
    def __init__(self, i, name):
        self.id, self.name, self.sent, self.edits = i, name, [], []

    async def send(self, content=None, **kw):
        self.sent.append(content)

    async def edit(self, **kw):
        self.edits.append(kw)


class Channel:
    def __init__(self, i, public=True, nsfw=False):
        self.id, self.nsfw, self._public = i, nsfw, public
        self.mention, self.sent, self.deleted, self.store = f"<#{i}>", [], [], {}
        self.broken = self.broken_edit = self.no_thread = False
        self.guild = None

    def permissions_for(self, role):
        return N(view_channel=self._public)

    async def send(self, content=None, **kw):
        if self.broken:
            raise http_error()
        message = Message(self, 1000 + len(self.sent))
        self.sent.append((content, kw))
        self.store[message.id] = message
        return message

    def get_partial_message(self, i):
        return self.store.setdefault(i, Message(self, i))

    async def fetch_message(self, i):
        return self.store[i]


class Guild:
    id = 1

    def __init__(self, *channels):
        self.channels = {c.id: c for c in channels}
        self.members = {}
        for c in channels:
            c.guild = self

    def get_channel(self, i):
        return self.channels.get(i)

    get_channel_or_thread = get_channel

    def get_member(self, i):
        return self.members.get(i)


def member(i, staff=False, name="Membre"):
    m = N(id=i, bot=False, display_name=name, guild_permissions=N(administrator=staff), roles=[], sent=[])

    async def send(text, **kw):
        m.sent.append(text)

    m.send = send
    return m


@pytest.fixture
def world(monkeypatch):
    s = N(suggestions={}, votes={}, muted=set(), blocked=False, recent=0)
    monkeypatch.setattr(settings, "_cache", {"suggestion_channel": "10"})

    async def is_muted(m):
        return m.id in s.muted

    async def blocked(guild_id, text):
        return s.blocked

    monkeypatch.setattr("utils.voice_rooms.is_muted", is_muted)
    monkeypatch.setattr(suggestions, "TextChannelType", Channel)
    monkeypatch.setattr(suggestions.ads, "has_blocked_word", blocked)
    monkeypatch.setattr(suggestions, "is_staff", lambda m: m.guild_permissions.administrator)

    # suggestions
    async def recent_count(user):
        return s.recent + len([x for x in s.suggestions.values() if x["user_id"] == user])

    async def insert(guild_id, user_id, content):
        i = len(s.suggestions) + 1
        s.suggestions[i] = dict(id=i, user_id=user_id, content=content, status="open", staff_note=None,
                                channel_id=None, message_id=None, thread_id=None)
        return i

    async def get(i):
        return s.suggestions.get(i)

    async def set_message(i, c, m):
        s.suggestions[i].update(channel_id=c, message_id=m)

    async def set_thread(i, t):
        s.suggestions[i]["thread_id"] = t

    async def delete(i):
        s.suggestions.pop(i, None)

    async def counts(i):
        v = [x for (sid, _), x in s.votes.items() if sid == i]
        return v.count(1), v.count(-1)

    async def cast(i, user, vote):
        previous = s.votes.get((i, user))
        if previous == vote:
            del s.votes[(i, user)]
            return "removed"
        s.votes[(i, user)] = vote
        return "added" if previous is None else "changed"

    async def decide(i, status, staff, note):
        if i not in s.suggestions:
            return False
        s.suggestions[i].update(status=status, staff_note=note)
        return True

    for name, fn in dict(recent_count=recent_count, insert=insert, get=get, set_message=set_message, set_thread=set_thread, delete=delete,
                         counts=counts, cast=cast, decide=decide).items():
        monkeypatch.setattr(suggestions, name, fn)

    suggestion_channel, board, public = Channel(10), Channel(30), Channel(40)
    guild = Guild(suggestion_channel, board, public, Channel(41, public=False), Channel(42, nsfw=True))
    return s, guild


# ── Suggestions ──────────────────────────────────────────────────────────────

def test_suggestion_is_published_with_votes_and_buttons(world):
    s, guild = world
    result = run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))
    assert result == {"status": "ok", "id": 1}
    _, kwargs = guild.channels[10].sent[0]
    assert kwargs["embed"].title == "💡 Suggestion n° 1" and len(kwargs["view"].children) == 2
    assert kwargs["allowed_mentions"].users is False and s.suggestions[1]["message_id"] == 1000


@pytest.mark.parametrize("text, tweak, status", [
    ("court", None, "invalid"), ("x" * 1001, None, "invalid"),
    ("Va voir https://exemple.com pour la liste", None, "invalid"),
    ("Une suggestion tout à fait correcte", "blocked", "invalid"),
    ("Une suggestion tout à fait correcte", "muted", "forbidden"),
    ("Une suggestion tout à fait correcte", "quota", "quota"),
])
def test_suggestion_refusals_publish_nothing(world, text, tweak, status):
    s, guild = world
    if tweak == "blocked":
        s.blocked = True
    elif tweak == "muted":
        s.muted.add(7)
    elif tweak == "quota":
        s.recent = suggestions.DAILY_LIMIT
    assert run(suggestions.propose(guild, member(7), text))["status"] == status
    assert guild.channels[10].sent == [] and s.suggestions == {}


def test_suggestion_needs_a_configured_channel_and_survives_a_refused_send(world, monkeypatch):
    s, guild = world
    guild.channels[10].broken = True
    assert run(suggestions.propose(guild, member(7), "Une suggestion tout à fait correcte"))["status"] == "failed"
    assert s.suggestions == {}  # rien ne reste sans message
    monkeypatch.setattr(settings, "_cache", {})
    assert run(suggestions.propose(guild, member(7), "Une suggestion tout à fait correcte"))["status"] == "not_configured"


def test_votes_toggle_change_and_exclude_the_author(world):
    s, guild = world
    run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))
    voter = member(8)
    assert run(suggestions.vote(guild, voter, 1, 1)) == "Vote enregistré."
    assert run(suggestions.vote(guild, voter, 1, -1)) == "Vote modifié."
    assert (s.votes[(1, 8)]) == -1
    assert run(suggestions.vote(guild, voter, 1, -1)) == "Vote retiré." and (1, 8) not in s.votes
    assert "propre suggestion" in run(suggestions.vote(guild, member(7), 1, 1))
    assert "introuvable" in run(suggestions.vote(guild, voter, 99, 1))
    embed = guild.channels[10].store[1000].edits[-1]["embed"]
    assert "👍 0 · 👎 0" in embed.fields[1].value


def test_staff_decision_closes_votes_and_tells_the_author(world):
    s, guild = world
    author = member(7)
    guild.members[7] = author
    run(suggestions.propose(guild, author, "Un salon pour les screenshots"))
    assert run(suggestions.set_status(guild, member(8), 1, "approved", None)) == "Réservé au staff."
    assert run(suggestions.set_status(guild, member(9, staff=True), 1, "approved", "Bonne idée")).startswith("Suggestion n° 1")
    last = guild.channels[10].store[1000].edits[-1]
    assert last["view"] is None and last["embed"].fields[-1].value == "Bonne idée"
    assert "Approuvée" in author.sent[0]
    assert "Les votes sont clos" in run(suggestions.vote(guild, member(8), 1, 1))
    assert run(suggestions.set_status(guild, member(9, staff=True), 1, "open", None)) == "Statut inconnu."


# ── Fils de discussion des suggestions ───────────────────────────────────────

def test_each_suggestion_gets_a_thread_named_after_it(world):
    s, guild = world
    run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))
    thread = guild.channels[s.suggestions[1]["thread_id"]]
    assert thread.name == "Suggestion 1 · Un salon pour les screenshots"
    run(suggestions.propose(guild, member(7), "x" * 300))
    assert len(guild.channels[s.suggestions[2]["thread_id"]].name) == 100


def test_suggestion_survives_a_refused_thread(world):
    s, guild = world
    guild.channels[10].no_thread = True
    assert run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))["status"] == "ok"
    assert s.suggestions[1]["thread_id"] is None and s.suggestions[1]["message_id"] == 1000


def test_final_decision_is_announced_then_locks_the_thread_but_review_does_not(world):
    s, guild = world
    run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))
    thread = guild.channels[s.suggestions[1]["thread_id"]]
    staff = member(9, staff=True)
    run(suggestions.set_status(guild, staff, 1, "considered", None))
    assert thread.sent == ["🔎 À l'étude"] and thread.edits == []
    run(suggestions.set_status(guild, staff, 1, "rejected", "Hors sujet"))
    assert thread.sent[-1] == "❌ Refusée : Hors sujet"
    assert thread.edits[-1]["locked"] is True and thread.edits[-1]["archived"] is True


def test_channel_overwrites_let_everyone_read_and_answer_in_threads_only():
    role = lambda: N(default_role="everyone", me="bot")  # noqa: E731
    guild = role()
    existing = {"everyone": discord.PermissionOverwrite(add_reactions=True), "other": discord.PermissionOverwrite(manage_messages=True)}
    result = suggestions.channel_overwrites(guild, existing, "mute")
    everyone = result["everyone"]
    assert everyone.view_channel and everyone.send_messages is False and everyone.add_reactions is True
    assert everyone.create_public_threads is False and everyone.create_private_threads is False
    assert everyone.send_messages_in_threads is True
    assert result["other"].manage_messages is True  # les autres droits sont gardés
    assert result["bot"].manage_threads and result["bot"].create_public_threads and result["bot"].send_messages
    assert result["mute"].send_messages_in_threads is False
    assert "mute" not in suggestions.channel_overwrites(guild, existing, None)


# ── Auteur anonymisé par la purge RGPD (user_id NULL) ────────────────────────

def test_suggestion_without_author_is_shown_as_former_member(world):
    s, guild = world
    run(suggestions.propose(guild, member(7), "Un salon pour les screenshots"))
    s.suggestions[1]["user_id"] = None
    voter = member(8)
    assert run(suggestions.vote(guild, voter, 1, 1)) == "Vote enregistré."
    embed = guild.channels[10].store[1000].edits[-1]["embed"]
    assert embed.footer.text == "Proposée par Ancien membre"
    assert run(suggestions.set_status(guild, member(9, staff=True), 1, "approved", None)).startswith("Suggestion n° 1")
    assert guild.channels[10].store[1000].edits[-1]["embed"].footer.text == "Proposée par Ancien membre"
