"""Alertes live : saisie, lecture des flux, annonce unique, premier passage muet, mentions limitées."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import discord
import pytest

from utils import live_alerts as live
from utils import live_keys


@pytest.fixture(autouse=True)
def fake_keys(monkeypatch):
    """Pas de base ici : clés Twitch présentes, aucune clé YouTube."""
    keys = N(twitch=("id", "secret"), youtube=None)

    async def twitch():
        return keys.twitch

    async def youtube():
        return keys.youtube

    monkeypatch.setattr(live_keys, "twitch", twitch)
    monkeypatch.setattr(live_keys, "youtube", youtube)
    return keys


NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
UC = "UC" + "a" * 22


def run(coro):
    return asyncio.run(coro)


def http_error():
    return discord.HTTPException(N(status=500, reason="x"), "x")


@pytest.mark.parametrize("raw, expected", [
    ("Squeezie", "squeezie"), ("https://www.twitch.tv/Squeezie/", "squeezie"), ("twitch.tv/zerator", "zerator"),
    ("ab", None), ("a b", None), ("https://evil.com/squeezie", None), ("x" * 26, None),
])
def test_twitch_input(raw, expected):
    assert live.parse_twitch(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    (UC, ("id", UC)), (f"https://www.youtube.com/channel/{UC}", ("id", UC)),
    ("@Squeezie", ("handle", "Squeezie")), ("https://youtube.com/@Squeezie", ("handle", "Squeezie")),
    ("Squeezie", None), ("https://evil.com/@x", None), ("@a", None), ("UCshort", None),
])
def test_youtube_input(raw, expected):
    assert live.parse_youtube(raw) == expected


def feed(*videos):
    entries = "".join(
        f"<entry><yt:videoId>{i}</yt:videoId><title>{t}</title><published>{p}</published></entry>"
        for i, t, p in videos)
    return ('<?xml version="1.0"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
            'xmlns="http://www.w3.org/2005/Atom"><title>Chaîne</title><author><name>Chef</name></author>'
            f"{entries}</feed>")


def test_feed_is_read_newest_first_and_garbage_is_ignored():
    xml = feed(("old", "Vieille", "2026-12-01T10:00:00+00:00"), ("new", "Neuve", "2026-12-10T11:00:00+00:00"),
               ("bad", "Date", "pas une date"))
    items = live.parse_youtube_feed(xml)
    assert [i["id"] for i in items] == ["new", "old"] and items[0]["author"] == "Chef"
    assert live.parse_youtube_feed("<pas du xml") is None and live.parse_youtube_feed("x" * (live.MAX_BODY + 1)) is None
    assert live.parse_youtube_feed(feed()) == []  # une chaîne sans vidéo n'est pas une panne


class Channel:
    def __init__(self, i=10):
        self.id, self.sent, self.broken = i, [], False

    async def send(self, content=None, **kw):
        if self.broken:
            raise http_error()
        self.sent.append((content, kw))


class Role:
    def __init__(self, i):
        self.id, self.mention = i, f"<@&{i}>"


class Guild:
    id = 1

    def __init__(self, channel, role=None):
        self.channel, self.role = channel, role

    def get_channel(self, i):
        return self.channel if self.channel and i == self.channel.id else None

    def get_role(self, i):
        return self.role if self.role and i == self.role.id else None


@pytest.fixture
def world(monkeypatch):
    s = N(sources=[], claimed=set(), seeded=set(), twitch=[], feeds={}, token_calls=0)

    async def sources(platform=None):
        return [dict(x) for x in s.sources if platform in (None, x["platform"])]

    async def claim(source_id, item):
        if (source_id, item) in s.claimed:
            return False
        s.claimed.add((source_id, item))
        return True

    async def release(source_id, item):
        s.claimed.discard((source_id, item))

    async def mark_seeded(source_id):
        s.seeded.add(source_id)
        for x in s.sources:
            if x["id"] == source_id:
                x["seeded"] = True

    async def twitch_get(path, params):
        return {"data": s.twitch} if s.twitch is not None else None

    async def request(method, url, **kw):
        channel_id = kw["params"]["channel_id"]
        body = s.feeds.get(channel_id)
        return (200, body) if body is not None else (500, "")

    monkeypatch.setattr(live, "sources", sources)
    monkeypatch.setattr(live, "claim", claim)
    monkeypatch.setattr(live, "release", release)
    monkeypatch.setattr(live, "mark_seeded", mark_seeded)
    monkeypatch.setattr(live, "twitch_get", twitch_get)
    monkeypatch.setattr(live, "_request", request)
    return s


def source(i, platform, external, role=None, seeded=False, channel=10, message=None, enabled=True):
    return {"id": i, "platform": platform, "external_id": external, "display_name": f"Nom{i}",
            "discord_channel_id": channel, "ping_role_id": role, "seeded": seeded, "message": message,
            "enabled": enabled}


STREAM = {"id": "9001", "user_login": "zerator", "type": "live", "title": "Soirée DBD", "game_name": "Dead by Daylight",
          "viewer_count": 42, "thumbnail_url": "https://static-cdn.jtvnw.net/live_user_zerator-{width}x{height}.jpg"}


def test_twitch_live_is_announced_once_with_a_role_mention_only(world):
    world.sources = [source(1, "twitch", "zerator", role=77)]
    world.twitch = [STREAM]
    channel = Channel()
    guild = Guild(channel, Role(77))
    run(live.check_twitch(guild))
    run(live.check_twitch(guild))  # même diffusion : rien de plus
    assert len(channel.sent) == 1
    content, kwargs = channel.sent[0]
    assert content == "<@&77> 🔴 **Nom1** est en live sur Twitch !"
    assert kwargs["allowed_mentions"].everyone is False and kwargs["allowed_mentions"].users is False
    embed = kwargs["embed"]
    assert embed.url == "https://twitch.tv/zerator" and embed.title == "Soirée DBD"
    assert "1280x720" in embed.image.url and [f.value for f in embed.fields] == ["Dead by Daylight", "42"]
    world.twitch = [{**STREAM, "id": "9002"}]  # nouvelle diffusion : nouvelle alerte
    run(live.check_twitch(guild))
    assert len(channel.sent) == 2


def test_twitch_ignores_reruns_outages_and_missing_credentials(world, fake_keys):
    world.sources = [source(1, "twitch", "zerator")]
    channel = Channel()
    guild = Guild(channel)
    world.twitch = [{**STREAM, "type": ""}]
    run(live.check_twitch(guild))
    world.twitch = None  # panne ou jeton refusé
    run(live.check_twitch(guild))
    assert channel.sent == []
    world.twitch = [STREAM]
    fake_keys.twitch = None
    run(live.check_twitch(guild))
    assert channel.sent == []


def test_refused_send_is_retried_and_missing_channel_is_not_lost(world):
    world.sources = [source(1, "twitch", "zerator")]
    world.twitch = [STREAM]
    channel = Channel()
    guild = Guild(channel)
    channel.broken = True
    run(live.check_twitch(guild))
    assert channel.sent == [] and world.claimed == set()  # rendue : nouvel essai au passage suivant
    channel.broken = False
    run(live.check_twitch(guild))
    assert len(channel.sent) == 1
    gone = Guild(None)
    world.twitch = [{**STREAM, "id": "9003"}]
    run(live.check_twitch(gone))
    assert (1, "9003") not in world.claimed


def test_two_alerts_for_one_streamer_each_post_to_their_own_channel(world):
    world.sources = [source(1, "twitch", "zerator", channel=10), source(2, "twitch", "zerator", channel=11)]
    world.twitch = [STREAM]
    one, two = Channel(10), Channel(11)

    class Both(Guild):
        def get_channel(self, i):
            return {10: one, 11: two}.get(i)

    run(live.check_twitch(Both(one)))
    assert len(one.sent) == 1 and len(two.sent) == 1


def test_youtube_first_pass_is_silent_then_only_new_recent_videos_are_announced(world):
    world.sources = [source(1, "youtube", UC)]
    world.feeds[UC] = feed(("v1", "Première", "2026-12-10T10:00:00+00:00"))
    channel = Channel()
    guild = Guild(channel)
    run(live.check_youtube(guild, NOW))
    assert channel.sent == [] and 1 in world.seeded  # l'existant est noté sans être annoncé
    world.feeds[UC] = feed(("v1", "Première", "2026-12-10T10:00:00+00:00"),
                           ("v2", "Deuxième", "2026-12-10T11:30:00+00:00"),
                           ("v0", "Trop vieille", "2026-12-01T11:30:00+00:00"))
    run(live.check_youtube(guild, NOW))
    run(live.check_youtube(guild, NOW))
    assert [kw["embed"].title for _, kw in channel.sent] == ["Deuxième"]
    assert channel.sent[0][1]["embed"].url == "https://www.youtube.com/watch?v=v2"


def test_youtube_outage_keeps_the_source_unseeded_and_is_shared_between_alerts(world):
    world.sources = [source(1, "youtube", UC), source(2, "youtube", UC, channel=11)]
    channel = Channel()
    run(live.check_youtube(Guild(channel), NOW))  # flux indisponible (500)
    assert world.seeded == set()
    world.feeds[UC] = feed(("v1", "Une", "2026-12-10T10:00:00+00:00"))
    run(live.check_youtube(Guild(channel), NOW))
    assert world.seeded == {1, 2}


def test_expired_twitch_token_is_renewed_once(monkeypatch):
    monkeypatch.setitem(live._token, "value", "vieux")
    monkeypatch.setitem(live._token, "expires", 9e12)
    calls = []

    async def request(method, url, **kw):
        calls.append((method, url.rsplit("/", 1)[-1], (kw.get("headers") or {}).get("Authorization")))
        if method == "POST":
            return 200, json.dumps({"access_token": "neuf", "expires_in": 3600})
        return (401, "") if kw["headers"]["Authorization"] == "Bearer vieux" else (200, json.dumps({"data": [1]}))

    monkeypatch.setattr(live, "_request", request)
    assert run(live.twitch_get("streams", [("user_login", "x")])) == {"data": [1]}
    assert [c[2] for c in calls if c[0] == "GET"] == ["Bearer vieux", "Bearer neuf"]
    assert run(live.twitch_get("streams", [])) == {"data": [1]} and sum(c[0] == "POST" for c in calls) == 1


def test_twitch_refused_credentials_give_nothing(monkeypatch):
    monkeypatch.setitem(live._token, "value", None)

    async def request(method, url, **kw):
        return 400, ""

    monkeypatch.setattr(live, "_request", request)
    assert run(live.twitch_get("streams", [])) is None


def test_youtube_handle_needs_an_api_key(monkeypatch, fake_keys):
    assert run(live.youtube_resolve("handle", "Squeezie")) is None
    fake_keys.youtube = "k"
    seen = []

    async def request(method, url, **kw):
        seen.append((kw["params"], kw["headers"]))
        return 200, json.dumps({"items": [{"id": UC, "snippet": {"title": "Squeezie"}}]})

    monkeypatch.setattr(live, "_request", request)
    assert run(live.youtube_resolve("handle", "Squeezie")) == (UC, "Squeezie")
    assert seen[0][0]["forHandle"] == "@Squeezie" and seen[0][1] == {"X-Goog-Api-Key": "k"}


class TextChannel(discord.TextChannel):
    def __init__(self, writable=True):
        self.writable = writable

    def permissions_for(self, member):
        return N(view_channel=True, send_messages=self.writable, embed_links=True)


def test_adding_an_alert_checks_channel_role_keys_and_duplicates(monkeypatch, fake_keys):
    added = []

    async def add_source(*args):
        added.append(args)
        return None if len(added) > 1 else 5

    async def twitch_user(login):
        return {"login": login, "display_name": "ZeratoR"} if login == "zerator" else None

    monkeypatch.setattr(live, "add_source", add_source)
    monkeypatch.setattr(live, "twitch_user", twitch_user)
    roles = {7: N(is_default=lambda: False, permissions=N(administrator=False)),
             8: N(is_default=lambda: False, permissions=N(administrator=True))}
    channels = {10: TextChannel(), 11: TextChannel(writable=False), 12: N()}
    guild = N(id=1, me=None, get_channel=channels.get, get_role=roles.get)

    def add(platform="twitch", raw="zerator", channel=10, role=None):
        return run(live.add_alert(guild, platform, raw, channel, role, 42))["status"]

    assert [add(channel=c) for c in (11, 12, 99)] == ["bad_channel"] * 3
    assert [add(role=r) for r in (8, 99)] == ["bad_role"] * 2
    assert add(raw="inconnu") == "not_found" and add(platform="youtube", raw="@pseudo") == "handle_needs_key"
    assert added == []
    assert run(live.add_alert(guild, "twitch", "zerator", 10, 7, 42)) == {"status": "ok", "id": 5, "name": "ZeratoR"}
    assert added == [(1, "twitch", "zerator", "ZeratoR", 10, 7, 42, None)]
    assert add() == "duplicate"
    fake_keys.twitch = None
    assert add() == "no_keys"


def test_unreadable_or_empty_feed_never_seeds_the_source(world):
    world.sources = [source(1, "youtube", UC)]
    channel = Channel()
    guild = Guild(channel)
    for body in ("<html>erreur", feed()):
        world.feeds[UC] = body
        run(live.check_youtube(guild, NOW))
        assert world.seeded == set()  # sinon toutes les vidéos récentes seraient annoncées au passage suivant
    world.feeds[UC] = feed(("v1", "Une", "2026-12-10T10:00:00+00:00"))
    run(live.check_youtube(guild, NOW))
    assert world.seeded == {1} and channel.sent == []


def test_a_response_received_in_several_pieces_is_read_whole(monkeypatch):
    class Content:
        async def iter_chunked(self, size):
            for piece in (b"<feed>", b"suite", b"</feed>"):
                yield piece

    class Context:
        def __init__(self, value):
            self.value = value

        async def __aenter__(self):
            return self.value

        async def __aexit__(self, *exc):
            return False

    session = N(request=lambda method, url, **kw: Context(N(status=200, content=Content())))
    monkeypatch.setattr(live.aiohttp, "ClientSession", lambda **kw: Context(session))
    assert run(live._request("GET", "https://example.test")) == (200, "<feed>suite</feed>")


def test_dedicated_message_replaces_variables_without_markdown_or_a_second_preview(world):
    world.sources = [source(1, "twitch", "zerator", message="{streamer} lance « {titre} » sur {jeu} : {lien} {inconnu}")]
    world.sources[0]["display_name"] = "le_vrai_zera"
    world.twitch = [STREAM]
    channel = Channel()
    run(live.check_twitch(Guild(channel)))
    content, kwargs = channel.sent[0]
    assert content == (r"le\_vrai\_zera lance « Soirée DBD » sur Dead by Daylight : <https://twitch.tv/zerator> "
                       "{inconnu}")
    assert kwargs["embed"].description is None and kwargs["embed"].author.name == "le_vrai_zera"


def test_a_typed_mention_never_pings_anyone(world):
    world.sources = [source(1, "twitch", "zerator", message="@everyone <@&5> <@1> regardez !")]
    world.twitch = [STREAM]
    channel = Channel()
    run(live.check_twitch(Guild(channel)))
    content, kwargs = channel.sent[0]
    mentions = kwargs["allowed_mentions"]
    assert content.startswith("@everyone") and mentions.everyone is False and mentions.users is False
    assert mentions.roles is False  # aucun rôle réglé : aucun rôle ne peut sonner


def test_youtube_message_has_no_game_and_defaults_without_link(world):
    world.sources = [source(1, "youtube", UC, seeded=True, message="{streamer} : {titre} {jeu}!")]
    world.feeds[UC] = feed(("v2", "Deuxième", "2026-12-10T11:30:00+00:00"))
    channel = Channel()
    run(live.check_youtube(Guild(channel), NOW))
    assert channel.sent[0][0] == "Nom1 : Deuxième !"
    assert live.render_message(None, "youtube", streamer="X") == "📺 **X** a publié une vidéo ou un live sur YouTube."


def test_a_paused_card_is_not_announced_then_resumes(world):
    world.sources = [source(1, "twitch", "zerator", enabled=False), source(2, "youtube", UC, enabled=False)]
    world.twitch = [STREAM]
    world.feeds[UC] = feed(("v1", "Une", "2026-12-10T10:00:00+00:00"))
    channel = Channel()
    run(live.check_twitch(Guild(channel)))
    run(live.check_youtube(Guild(channel), NOW))
    assert channel.sent == [] and world.claimed == set() and world.seeded == set()
    world.sources[0]["enabled"] = True
    run(live.check_twitch(Guild(channel)))
    assert len(channel.sent) == 1  # le live en cours est annoncé à la reprise


def test_content_is_cut_to_discord_limit(world):
    world.sources = [source(1, "twitch", "zerator", role=77, message="{titre}" * 200)]
    world.twitch = [{**STREAM, "title": "x" * 100}]
    channel = Channel()
    run(live.check_twitch(Guild(channel, Role(77))))
    assert len(channel.sent[0][0]) == 2000


def test_adding_reports_a_platform_outage_and_a_too_long_message(monkeypatch, fake_keys):
    async def down(login):
        raise live.PlatformDown

    monkeypatch.setattr(live, "twitch_user", down)
    guild = N(id=1, me=None, get_channel={10: TextChannel()}.get, get_role={}.get)
    assert run(live.add_alert(guild, "twitch", "zerator", 10, None, 42))["status"] == "unreachable"
    assert run(live.add_alert(guild, "twitch", "zerator", 10, None, 42, "x" * 1001))["status"] == "bad_message"


def test_twitch_user_distinguishes_missing_from_outage(monkeypatch):
    answers = iter([{"data": []}, None])

    async def get(path, params):
        return next(answers)

    monkeypatch.setattr(live, "twitch_get", get)
    assert run(live.twitch_user("personne")) is None
    with pytest.raises(live.PlatformDown):
        run(live.twitch_user("zerator"))


def test_youtube_resolve_distinguishes_missing_from_outage(monkeypatch):
    answers = iter([(404, ""), (0, ""), (503, ""), (429, ""), (403, "")])

    async def request(method, url, **kw):
        return next(answers)

    monkeypatch.setattr(live, "_request", request)
    assert run(live.youtube_resolve("id", UC)) is None
    for _ in range(4):
        with pytest.raises(live.PlatformDown):
            run(live.youtube_resolve("id", UC))


def test_updating_a_card_checks_everything_and_rewrites_it(monkeypatch):
    calls = []

    async def update_source(*args):
        calls.append(args)
        return "ok" if args[0] == 3 else "not_found"

    monkeypatch.setattr(live, "update_source", update_source)
    roles = {7: N(is_default=lambda: False, permissions=N(administrator=False)),
             8: N(is_default=lambda: False, permissions=N(administrator=True))}
    guild = N(id=1, me=None, get_channel={10: TextChannel(), 11: TextChannel(writable=False)}.get, get_role=roles.get)

    def update(source_id=3, channel=10, role=None, message=None, enabled=True):
        return run(live.update_alert(guild, source_id, channel, role, message, enabled, 42))["status"]

    assert update(channel=11) == "bad_channel" and update(role=8) == "bad_role"
    assert update(message="x" * 1001) == "bad_message" and calls == []
    assert update(role=7, message="  Coucou  ", enabled=False) == "ok"
    assert calls == [(3, 10, 7, "Coucou", False, 42)]
    assert update(message="   ") == "ok" and calls[-1][3] is None  # vide : message par défaut
    assert update(source_id=9) == "not_found"


# ── Recherche de chaîne et logos ─────────────────────────────────────────────

LOGO = "https://static-cdn.jtvnw.net/jtv_user_pictures/a.png"


def helix(monkeypatch, answers):
    calls = []

    async def get(path, params):
        calls.append((path, params))
        return answers.get(path)

    monkeypatch.setattr(live, "twitch_get", get)
    live._avatars.clear()
    return calls


def test_search_returns_logos_with_the_exact_login_first(monkeypatch):
    calls = helix(monkeypatch, {"search/channels": {"data": [
        {"broadcaster_login": "zeratorfan", "display_name": "ZeratorFan", "thumbnail_url": "http://x/a.png",
         "is_live": False},
        {"broadcaster_login": "zerator", "display_name": "ZeratoR", "thumbnail_url": LOGO, "is_live": True},
    ]}})
    result = run(live.search_twitch(" https://twitch.tv/ZeratoR "))
    assert result == {"status": "ok", "results": [
        {"login": "zerator", "name": "ZeratoR", "avatar": LOGO, "live": True},
        {"login": "zeratorfan", "name": "ZeratorFan", "avatar": None, "live": False}]}
    assert calls == [("search/channels", [("query", "zerator"), ("first", "8")])]


def test_search_refusals(monkeypatch, fake_keys):
    helix(monkeypatch, {})
    assert run(live.search_twitch("zera")) == {"status": "unreachable", "results": []}
    fake_keys.twitch = None
    assert run(live.search_twitch("zera")) == {"status": "no_keys", "results": []}


def test_listing_adds_twitch_logos_once_and_survives_an_outage(monkeypatch):
    row = {"id": 1, "platform": "twitch", "external_id": "zerator", "display_name": "ZeratoR",
           "discord_channel_id": 5, "ping_role_id": None, "message": None, "enabled": True}

    async def sources(platform=None):
        return [row, {**row, "id": 2, "platform": "youtube", "external_id": "UC"}]

    monkeypatch.setattr(live, "sources", sources)
    calls = helix(monkeypatch, {"users": {"data": [{"login": "zerator", "profile_image_url": LOGO}]}})
    first, second = run(live.listing()), run(live.listing())
    assert [a["avatar"] for a in first] == [LOGO, None] and second == first
    assert calls == [("users", [("login", "zerator")])]  # gardé en mémoire
    helix(monkeypatch, {})
    assert [a["avatar"] for a in run(live.listing())] == [None, None]


def test_a_slow_twitch_never_delays_the_listing(monkeypatch):
    async def slow(path, params):
        await asyncio.sleep(5)

    monkeypatch.setattr(live, "twitch_get", slow)
    monkeypatch.setattr(live, "_AVATAR_WAIT", 0.05)
    live._avatars.clear()
    assert run(asyncio.wait_for(live.twitch_avatars(["zerator"]), 1)) == {"zerator": None}


def test_a_bare_address_is_an_empty_search_not_an_outage(monkeypatch):
    calls = helix(monkeypatch, {})
    assert run(live.search_twitch("https://www.twitch.tv/")) == {"status": "ok", "results": []}
    assert calls == []
