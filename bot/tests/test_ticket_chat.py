"""Discussion d'un ticket depuis le site : lecture de l'historique du salon et envoi par le bot."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402

from utils.tickets import ticket_chat as tc  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def person(mid=1, name="Jean", content="Bonjour", bot=False, attachments=(), embeds=(), uid=7):
    return NS(id=mid, author=NS(id=uid, bot=bot, display_name=name,
                                display_avatar=NS(url=f"https://cdn/{uid}.png")),
              clean_content=content, content=content, attachments=list(attachments),
              embeds=list(embeds), created_at=NOW)


def site_embed(name="Ricardo", text="Salut", uid="42"):
    emb = discord.Embed(description=text)
    emb.set_author(name=name, icon_url="https://cdn/a.png")
    emb.set_footer(text=f"{tc.SITE_FOOTER} · {uid}")
    return emb


def test_a_person_message_is_serialized_with_author_and_attachments():
    att = NS(url="https://cdn/f.png", filename="f.png", content_type="image/png")
    out = tc.serialize_message(person(content="Salut", attachments=[att]))
    assert out == {
        "id": "1", "author_id": "7", "author_name": "Jean", "avatar_url": "https://cdn/7.png",
        "content": "Salut", "from_site": False, "created_at": NOW.isoformat(),
        "attachments": [{"url": "https://cdn/f.png", "filename": "f.png", "image": True}],
    }


def test_a_message_posted_from_the_site_is_recognized_and_keeps_its_author():
    msg = person(mid=5, name="Hermes", bot=True, embeds=[site_embed("Ricardo", "Coucou", "42")], uid=99)
    out = tc.serialize_message(msg)
    assert out["from_site"] is True and out["author_name"] == "Ricardo"
    assert out["content"] == "Coucou" and out["author_id"] == "42"


def test_other_bot_messages_are_ignored():
    assert tc.serialize_message(person(name="Hermes", bot=True, embeds=[discord.Embed(title="Ticket")])) is None
    assert tc.serialize_message(person(name="Hermes", bot=True)) is None


def test_empty_content_without_attachment_is_ignored():
    assert tc.serialize_message(person(content="")) is None


class Chan:
    def __init__(self, messages):
        self.messages, self.sent, self.kw = messages, [], None

    def history(self, **kw):
        self.kw = kw

        async def gen():
            for m in self.messages:
                yield m
        return gen()

    async def send(self, **kw):
        self.sent.append(kw)
        return NS(id=777)


class Db:
    def __init__(self, row):
        self.row = row

    async def fetchrow(self, sql, *a):
        return self.row


def guild_with(chan):
    return NS(id=1, get_channel=lambda cid: chan if cid == 55 else None)


def test_fetch_returns_oldest_first_without_noise_and_limits_to_50(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([person(1), person(2, name="Hermes", bot=True), person(3, content="Re")])
    out = run(tc.fetch_messages(guild_with(chan), 55, after=None))
    assert [m["id"] for m in out["messages"]] == ["1", "3"]
    assert chan.kw["limit"] == 50 and chan.kw["oldest_first"] is True and chan.kw["after"] is None
    assert out["status"] == "open"


def test_fetch_after_passes_a_snowflake_object(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([])
    run(tc.fetch_messages(guild_with(chan), 55, after=123))
    assert chan.kw["after"].id == 123


def test_fetch_refuses_a_channel_that_is_not_a_ticket(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db(None))
    assert run(tc.fetch_messages(guild_with(Chan([])), 55, after=None)) is None


def test_post_sends_an_embed_with_no_mentions_possible(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([])
    res = run(tc.post_site_message(guild_with(chan), 55, author_id=42, name="Ricardo",
                                   avatar_url="https://cdn/a.png", content="@everyone <@&5> salut"))
    assert res == {"status": "sent", "id": "777"}
    sent = chan.sent[0]
    assert "content" not in sent or not sent["content"]
    am = sent["allowed_mentions"]
    assert am.everyone is False and am.roles is False and am.users is False
    emb = sent["embed"]
    assert emb.author.name == "Ricardo" and emb.description == "@everyone <@&5> salut"
    assert emb.footer.text == f"{tc.SITE_FOOTER} · 42"


def test_post_to_a_closed_or_unknown_ticket_is_refused_without_sending(monkeypatch):
    chan = Chan([])
    monkeypatch.setattr(tc, "db_manager", Db({"status": "closed"}))
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, "x")) == {"status": "closed", "id": None}
    monkeypatch.setattr(tc, "db_manager", Db(None))
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, "x"))["status"] == "unknown"
    assert chan.sent == []


def test_post_cleans_control_characters_and_rejects_empty_or_too_long(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([])
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, " \x00 "))["status"] == "invalid"
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, "a" * 1001))["status"] == "invalid"
    assert chan.sent == []


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPG = b"\xff\xd8\xff\xe0" + b"0" * 20
GIF = b"GIF89a" + b"0" * 20
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 20


def test_images_are_recognized_by_their_bytes_not_their_name():
    assert tc.sniff_image(PNG) == "png" and tc.sniff_image(JPG) == "jpg"
    assert tc.sniff_image(GIF) == "gif" and tc.sniff_image(WEBP) == "webp"
    assert tc.sniff_image(b"<svg onload=alert(1)>") is None
    assert tc.sniff_image(b"%PDF-1.4") is None
    assert tc.sniff_image(b"") is None


def test_post_with_an_image_attaches_it_and_allows_an_empty_text(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([])
    res = run(tc.post_site_message(guild_with(chan), 55, 42, "Ricardo", None, "", image=PNG))
    assert res["status"] == "sent"
    sent = chan.sent[0]
    assert sent["file"].filename == "image.png"
    assert sent["embed"].image.url == "attachment://image.png"


def test_post_refuses_a_fake_or_oversized_image(monkeypatch):
    monkeypatch.setattr(tc, "db_manager", Db({"status": "open"}))
    chan = Chan([])
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, "x", image=b"not an image"))["status"] == "invalid"
    big = PNG + b"0" * tc.IMAGE_MAX
    assert run(tc.post_site_message(guild_with(chan), 55, 42, "R", None, "x", image=big))["status"] == "invalid"
    assert chan.sent == []


def test_a_site_message_keeps_the_attachment_of_the_bot_message():
    att = NS(url="https://cdn/image.png", filename="image.png", content_type="image/png")
    msg = person(mid=6, name="Hermes", bot=True, embeds=[site_embed("Ricardo", "", "42")], attachments=[att], uid=99)
    out = tc.serialize_message(msg)
    assert out["from_site"] is True
    assert out["attachments"] == [{"url": "https://cdn/image.png", "filename": "image.png", "image": True}]


def test_a_site_image_lives_only_in_the_embed_once_discord_has_consumed_it():
    emb = site_embed("Ricardo", "", "42")
    emb.set_image(url="https://cdn.discordapp.com/attachments/1/2/image.png?ex=abc")
    out = tc.serialize_message(person(mid=8, name="Hermes", bot=True, embeds=[emb], attachments=[], uid=99))
    assert out["attachments"] == [{"url": "https://cdn.discordapp.com/attachments/1/2/image.png?ex=abc",
                                   "filename": "image.png", "image": True}]
