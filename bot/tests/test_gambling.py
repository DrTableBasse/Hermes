import asyncio
import inspect
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import discord
import pytest

from cogs.economy import gambling


def run(coro):
    return asyncio.run(coro)


def event(**over):
    base = dict(id=4, kind="bet", title="Qui gagne ?", options=["Rouge", "Bleu"], item_name=None, ticket_price=1,
                max_per_user=20, status="open", expired=False, closes_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                pot=30, winning=None, winner_id=None, announced=False, channel_id=1, message_id=2)
    return {**base, **over}


def test_a_bet_shows_each_choice_with_its_share_and_one_button_per_choice():
    async def go():
        embed = gambling.render(event(), {0: 20, 1: 10})
        assert "**1. Rouge** — 20 🪙 (67 %)" in embed.description and "Pot : **30**" in embed.description
        view = gambling.view_for(event())
        assert [i.custom_id for i in view.children] == ["wafi:4:0", "wafi:4:1"]
    run(go())


def test_closed_or_finished_events_have_no_button_and_say_how_they_ended():
    assert gambling.view_for(event(expired=True)) is None
    assert gambling.view_for(event(status="done")) is None
    assert "✅ **2. Bleu**" in gambling.render(event(status="done", winning=1), {0: 20, 1: 10}).description
    assert "rendues" in gambling.render(event(status="done", winning=1), {0: 20}).description
    won = gambling.render(event(kind="raffle", status="done", winner_id=7, item_name="Titre"), {0: 3})
    assert "<@7>" in won.description and "Titre" in won.description


def test_the_longest_announcement_fits_discord_limits():
    embed = gambling.render(event(title="é" * 150, options=["x" * 60] * 4, max_per_user=100, pot=999999),
                            {i: 99999 for i in range(4)})
    assert len(embed.title) <= 256 and len(embed.description) <= 4096


def test_an_outcome_is_announced_only_once(monkeypatch):
    sent, marked = [], []

    async def get(_):
        return event(status="done", winning=0, announced=bool(marked), message_id=None)

    async def totals(_):
        return {0: 30}

    async def claim(i):
        if marked:
            return False
        marked.append(i)
        return True

    async def send(**kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(gambling.events, "get", get)
    monkeypatch.setattr(gambling.events, "totals", totals)
    monkeypatch.setattr(gambling.events, "claim_announcement", claim)
    bot = NS(get_channel=lambda _: NS(send=send))
    run(gambling.announce(bot, 4))
    run(gambling.announce(bot, 4))
    assert len(sent) == 1 and marked == [4]


def test_a_non_number_stakes_nothing(monkeypatch):
    calls, replies = [], []

    async def stake(*a):
        calls.append(a)

    async def reply(text, **kwargs):
        replies.append(text)

    monkeypatch.setattr(gambling.events, "stake", stake)

    async def go():
        modal = gambling.AmountModal(event(), 0)
        modal.amount._value = "-5"
        await modal.on_submit(NS(response=NS(send_message=reply)))
    run(go())
    assert calls == [] and replies == ["Entre un nombre entier."]


@pytest.mark.parametrize("failure", [RuntimeError("reseau"), asyncio.TimeoutError(), None])
def test_a_failed_announcement_is_retried_then_sent_once(monkeypatch, failure):
    sent, claimed, attempts = [], [], []

    async def get(_):
        return event(status="done", winning=0, message_id=None)

    async def totals(_):
        return {0: 30}

    async def claim(i):
        if claimed:
            return False
        claimed.append(i)
        return True

    async def release(i):
        claimed.remove(i)

    async def send(**kwargs):
        sent.append(kwargs)

    async def broken(**kwargs):
        raise failure

    monkeypatch.setattr(gambling.events, "get", get)
    monkeypatch.setattr(gambling.events, "totals", totals)
    monkeypatch.setattr(gambling.events, "claim_announcement", claim)
    monkeypatch.setattr(gambling.events, "release_announcement", release)

    def channel(_):
        attempts.append(1)
        if len(attempts) > 1:
            return NS(send=send)
        return None if failure is None else NS(send=broken)  # None : salon absent du cache

    async def unreachable(_):
        raise RuntimeError("reseau")

    bot = NS(get_channel=channel, fetch_channel=unreachable)
    for _ in range(3):
        run(gambling.announce(bot, 4))
    assert len(sent) == 1 and claimed == [4]


def test_cancelling_a_raffle_passes_the_staff_member(monkeypatch):
    calls = []

    async def cancel(event_id, actor=None):
        calls.append((event_id, actor))

    async def finish(self, interaction, event_id, kind, action):
        await action()

    monkeypatch.setattr(gambling.events, "cancel", cancel)
    monkeypatch.setattr(gambling.GamblingCog, "_finish", finish)
    cog = gambling.GamblingCog(None)
    run(inspect.unwrap(gambling.GamblingCog.raffle_cancel.callback)(cog, NS(user=NS(id=9)), 4))
    assert calls == [(4, 9)]


def _error(cls, status):
    return cls(NS(status=status, reason="x"), "x")


NOT_FOUND, FORBIDDEN = _error(discord.NotFound, 404), _error(discord.Forbidden, 403)
SERVER = _error(discord.HTTPException, 500)


@pytest.mark.parametrize("cached,send_error,fetch_error,abandoned", [
    (False, None, NOT_FOUND, True), (False, None, FORBIDDEN, True), (False, None, SERVER, False),
    (True, FORBIDDEN, None, True), (True, NOT_FOUND, NOT_FOUND, True), (True, NOT_FOUND, None, False),
    (True, SERVER, None, False),
])
def test_only_a_definitive_failure_abandons_the_announcement(monkeypatch, caplog, cached, send_error,
                                                            fetch_error, abandoned):
    released = []

    async def get(_):
        return event(status="done", winning=0, message_id=None)

    async def totals(_):
        return {0: 30}

    async def claim(_):
        return True

    async def release(i):
        released.append(i)

    async def send(**kwargs):
        if send_error:
            raise send_error

    async def fetch_channel(_):
        if fetch_error:
            raise fetch_error
        return NS(send=send)

    monkeypatch.setattr(gambling.events, "get", get)
    monkeypatch.setattr(gambling.events, "totals", totals)
    monkeypatch.setattr(gambling.events, "claim_announcement", claim)
    monkeypatch.setattr(gambling.events, "release_announcement", release)
    run(gambling.announce(NS(get_channel=lambda _: NS(send=send) if cached else None,
                             fetch_channel=fetch_channel), 4))
    assert released == ([] if abandoned else [4])
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1
