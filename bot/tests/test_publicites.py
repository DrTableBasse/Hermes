"""Publicités payantes en pièces : dépôt, validation du staff, publication unique."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils import ads  # noqa: E402


class DB:
    def __init__(self, row=None, config=None):
        self.row, self.config, self.calls = row, config, []

    async def fetchrow(self, sql, *a):
        self.calls.append((sql, a))
        if "automod_config" in sql:
            return None
        return self.config if "ad_config" in sql else self.row

    async def execute(self, sql, *a):
        self.calls.append((sql, a))


def sender(fail=False, past=()):
    sent = []

    async def history(limit=None, after=None, oldest_first=None):
        assert oldest_first is False  # les plus récents d'abord
        for message in past:
            yield message

    async def send(**k):
        if fail:
            raise discord.Forbidden(NS(status=403, reason="x"), "non")
        sent.append(k)
        return NS(id=55)
    return NS(id=2, send=send, sent=sent, history=history)


AD = {"id": 3, "user_id": 7, "body": "Venez @everyone", "link": "https://exemple.fr", "price": 500,
      "created_at": None}
CONFIG = {"channel_id": 1}
ME = NS(id=100)


@pytest.mark.parametrize("text,link", [("court", None), ("x" * 501, None), ("Un texte correct", "http://a.fr"),
                                       ("Un texte correct", "javascript:alert(1)"), ("Un texte correct", "https://a b"),
                                       ("Voir [discord.com/nitro](https://piege.example)", None),
                                       ("Allez sur http://piege.example vite", None),
                                       ("Rejoignez discord.gg/abc maintenant", None),
                                       ("Un texte correct", "https://discord.gg/abc")])
def test_a_bad_ad_is_never_charged(monkeypatch, text, link):
    db = DB()
    monkeypatch.setattr(ads, "db_manager", db)
    assert asyncio.run(ads.submit(None, NS(id=1), NS(id=7), text, link))["status"] == "invalid"
    assert db.calls == []


@pytest.fixture(autouse=True)
def no_staff_roles(monkeypatch):
    monkeypatch.setattr(ads.guild_settings, "get_roles", lambda guild, key: [])


def bot_with(channel):
    """Cog Tickets : `channel` est le salon créé, `None` un échec."""
    async def create_ticket_channel(*a, **k):
        if channel:
            await k["on_created"](channel)
        return (channel, 1) if channel else None
    async def fetch_user(user_id):
        return NS(id=user_id)
    return NS(get_cog=lambda name: NS(create_ticket_channel=create_ticket_channel), fetch_user=fetch_user)


def test_nothing_is_charged_while_no_channel_is_set(monkeypatch):
    db = DB()
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(id=1, get_channel=lambda i: None)
    assert asyncio.run(ads.submit(None, guild, NS(id=7), "Un texte correct", None))["status"] == "closed"
    assert not any("ad_submit" in sql for sql, _ in db.calls)


def test_a_review_that_cannot_be_sent_waits_without_refund(monkeypatch):
    db = DB(row={"status": "ok", "ad_id": 3, "new_balance": 10, "done": True}, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)

    async def infinite(m):
        return False
    monkeypatch.setattr(ads.shop, "mark_infinite", infinite)
    guild = NS(id=1, get_channel={1: sender(), 2: sender(fail=True)}.get)
    assert asyncio.run(ads.submit(bot_with(None), guild, NS(id=7), "Un texte correct", None))["status"] == "delayed"
    assert not any("ad_reject" in sql for sql, _ in db.calls)


def test_a_blocked_word_is_refused_before_any_charge(monkeypatch):
    class Words(DB):
        async def fetchrow(self, sql, *a):
            self.calls.append((sql, a))
            return {"blocked_words": ["arnaque"]} if "automod_config" in sql else CONFIG
    db = Words()
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(id=1, get_channel=lambda i: sender())
    assert asyncio.run(ads.submit(None, guild, NS(id=7), "Super ARNAQUE pas chère", None))["status"] == "blocked"
    assert not any("ad_submit" in sql for sql, _ in db.calls)


def test_publication_is_only_final_once_sent(monkeypatch):
    db = DB(row=AD, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    asyncio.run(ads.approve(NS(me=ME, get_channel={1: sender()}.get), 3, 9))
    assert "status = 'publishing'" in db.calls[0][0]
    assert "status = 'published'" in db.calls[-1][0] and db.calls[-1][1] == (3, 55)


def test_publication_pings_nobody_and_happens_once(monkeypatch):
    channel = sender()
    guild = NS(me=ME, get_channel={1: channel, 2: sender()}.get)
    db = DB(row=AD, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    assert asyncio.run(ads.approve(guild, 3, 9)) == "published"
    assert channel.sent[0]["allowed_mentions"].everyone is False and "content" not in channel.sent[0]
    db.row = None  # déjà traitée, ou sa propre annonce
    assert asyncio.run(ads.approve(guild, 3, 9)) == "unavailable"
    assert len(channel.sent) == 1


def test_a_failed_publication_goes_back_to_pending(monkeypatch):
    db = DB(row=AD, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(me=ME, get_channel={1: sender(fail=True)}.get)
    assert asyncio.run(ads.approve(guild, 3, 9)) == "failed"
    assert any("status = 'pending'" in sql and sql.startswith("UPDATE") for sql, _ in db.calls)


@pytest.mark.parametrize("ad_id,resent", [(3, False), (31, True)])
def test_an_ad_already_in_the_channel_is_not_posted_twice(monkeypatch, ad_id, resent):
    old = NS(id=44, author=ME, embeds=[ads.render(AD)])  # publication n° 3 reçue malgré l'erreur
    channel = sender(past=[old])
    db = DB(row={**AD, "id": ad_id}, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    assert asyncio.run(ads.approve(NS(me=ME, get_channel={1: channel}.get), ad_id, 9)) == "published"
    assert bool(channel.sent) is resent
    assert db.calls[-1][1] == (ad_id, 55 if resent else 44)


def test_refusing_an_ad_already_online_does_not_refund(monkeypatch):
    old = NS(id=44, author=ME, embeds=[ads.render(AD)])
    db = DB(row=AD, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(me=ME, get_channel={1: sender(past=[old])}.get)
    assert asyncio.run(ads.refuse(guild, 3, 9)) == "published"
    assert not any("ad_reject" in sql for sql, _ in db.calls)


def test_a_request_opens_a_ticket_with_the_buttons(monkeypatch):
    db = DB(row={"status": "ok", "ad_id": 3, "new_balance": 10}, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)

    async def infinite(m):
        return False
    monkeypatch.setattr(ads.shop, "mark_infinite", infinite)
    ticket = sender()
    result = asyncio.run(ads.submit(bot_with(ticket), NS(id=1, get_channel=lambda i: sender()), NS(id=7),
                                    "Un texte correct", None))
    assert result["status"] == "sent" and result["channel"] is ticket
    assert ticket.sent[0]["embed"].title == ads.REVIEW_TITLE


@pytest.mark.parametrize("status,message_id,reopened,sent", [
    ("open", 5, False, False),    # tout est là
    ("open", 404, False, True),   # message supprimé : renvoyé dans le même ticket
    ("closed", 5, True, True),    # ticket fermé ou disparu : on en rouvre un
    (None, None, True, True),     # jamais ouvert
])
def test_a_pending_request_never_stays_without_buttons(monkeypatch, status, message_id, reopened, sent):
    old, new = sender(), sender()

    async def fetch_message(i):
        if i == 404:
            raise discord.NotFound(NS(status=404, reason="x"), "supprimé")
    old.fetch_message = fetch_message

    class Pending(DB):
        async def fetch(self, sql, *a):
            return [{**AD, "review_channel_id": 2 if status else None, "review_message_id": message_id}]

        async def fetchval(self, sql, *a):
            return status

    async def find_member(guild, user_id):
        return NS(id=user_id)
    monkeypatch.setattr(ads, "db_manager", Pending())
    monkeypatch.setattr(ads.automod_actions, "find_member", find_member)
    asyncio.run(ads.resend_lost_reviews(bot_with(new), NS(get_channel={2: old}.get), None))
    assert bool(new.sent) is reopened
    assert bool(old.sent or new.sent) is sent


def test_a_departed_member_still_gets_a_ticket_for_the_staff(monkeypatch):
    new = sender()

    class Pending(DB):
        async def fetch(self, sql, *a):
            return [{**AD, "review_channel_id": None, "review_message_id": None}]

    async def gone(guild, user_id):
        return None
    monkeypatch.setattr(ads, "db_manager", Pending())
    monkeypatch.setattr(ads.automod_actions, "find_member", gone)
    asyncio.run(ads.resend_lost_reviews(bot_with(new), NS(get_channel=lambda i: None), None))
    assert new.sent


def test_has_link_catches_bare_domains_but_not_plain_sentences():
    assert ads.has_link("viens sur exemple.com ce soir") and ads.has_link("site.fr/page")
    assert not ads.has_link("Fin de partie.Il est tard. On joue en v1.0 ce soir.")
