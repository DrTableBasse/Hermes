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


def sender(fail=False):
    sent = []

    async def send(**k):
        if fail:
            raise discord.Forbidden(NS(status=403, reason="x"), "non")
        sent.append(k)
        return NS(id=55)
    return NS(send=send, sent=sent)


AD = {"id": 3, "user_id": 7, "body": "Venez @everyone", "link": "https://exemple.fr", "price": 500}
CONFIG = {"channel_id": 1, "review_channel_id": 2}


@pytest.mark.parametrize("text,link", [("court", None), ("x" * 501, None), ("Un texte correct", "http://a.fr"),
                                       ("Un texte correct", "javascript:alert(1)"), ("Un texte correct", "https://a b"),
                                       ("Voir [discord.com/nitro](https://piege.example)", None),
                                       ("Allez sur http://piege.example vite", None),
                                       ("Rejoignez discord.gg/abc maintenant", None),
                                       ("Un texte correct", "https://discord.gg/abc")])
def test_a_bad_ad_is_never_charged(monkeypatch, text, link):
    db = DB()
    monkeypatch.setattr(ads, "db_manager", db)
    assert asyncio.run(ads.submit(NS(id=1), NS(id=7), text, link))["status"] == "invalid"
    assert db.calls == []


def test_nothing_is_charged_while_no_channel_is_set(monkeypatch):
    db = DB()
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(id=1, get_channel=lambda i: None)
    assert asyncio.run(ads.submit(guild, NS(id=7), "Un texte correct", None))["status"] == "closed"
    assert not any("ad_submit" in sql for sql, _ in db.calls)


def test_a_review_that_cannot_be_sent_is_refunded(monkeypatch):
    db = DB(row={"status": "ok", "ad_id": 3, "new_balance": 10, "done": True}, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)

    async def infinite(m):
        return False
    monkeypatch.setattr(ads.shop, "mark_infinite", infinite)
    guild = NS(id=1, get_channel={1: sender(), 2: sender(fail=True)}.get)
    assert asyncio.run(ads.submit(guild, NS(id=7), "Un texte correct", None))["status"] == "failed"
    assert any("ad_reject" in sql and a[0] == 3 for sql, a in db.calls)


def test_a_blocked_word_is_refused_before_any_charge(monkeypatch):
    class Words(DB):
        async def fetchrow(self, sql, *a):
            self.calls.append((sql, a))
            return {"blocked_words": ["arnaque"]} if "automod_config" in sql else CONFIG
    db = Words()
    monkeypatch.setattr(ads, "db_manager", db)
    guild = NS(id=1, get_channel=lambda i: sender())
    assert asyncio.run(ads.submit(guild, NS(id=7), "Super ARNAQUE pas chère", None))["status"] == "blocked"
    assert not any("ad_submit" in sql for sql, _ in db.calls)


def test_publication_is_only_final_once_sent(monkeypatch):
    db = DB(row=AD, config=CONFIG)
    monkeypatch.setattr(ads, "db_manager", db)
    asyncio.run(ads.approve(NS(get_channel={1: sender()}.get), 3, 9))
    assert "status = 'publishing'" in db.calls[0][0]
    assert "status = 'published'" in db.calls[-1][0] and db.calls[-1][1] == (3, 55)


def test_one_failing_expiry_does_not_block_the_others(monkeypatch):
    done = []

    async def execute(sql, *a):
        pass

    async def fetch(sql, *a):
        return [{"id": 1}, {"id": 2}]

    async def reject(i, actor=None):
        if i == 1:
            raise RuntimeError("base")
        done.append(i)

    monkeypatch.setattr(ads, "db_manager", NS(execute=execute, fetch=fetch))
    monkeypatch.setattr(ads, "reject", reject)
    asyncio.run(ads.expire_old())
    assert done == [2]


def test_publication_pings_nobody_and_happens_once(monkeypatch):
    channel = sender()
    guild = NS(get_channel={1: channel, 2: sender()}.get)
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
    guild = NS(get_channel={1: sender(fail=True)}.get)
    assert asyncio.run(ads.approve(guild, 3, 9)) == "failed"
    assert any("status = 'pending'" in sql and sql.startswith("UPDATE") for sql, _ in db.calls)
