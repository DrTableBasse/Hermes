"""Rôles à louer : exception de salon, rappel avant la fin, rôle rendu définitif."""
import asyncio
import inspect
import os
import sys
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord  # noqa: E402
import pytest  # noqa: E402

from utils.economy import shop  # noqa: E402

VIP = 1336395680209698997
OPENS = "Ce rôle ouvre un salon ou y donne des pouvoirs."


def guild_for(role_id, channel_allow, server_perms=None):
    role = NS(id=role_id, name="r", managed=False, is_assignable=lambda: True,
              permissions=server_perms or discord.Permissions.none())
    overwrite = discord.PermissionOverwrite(**channel_allow)
    return NS(get_role=lambda i: role, channels=[NS(overwrites_for=lambda r: overwrite)])


@pytest.mark.parametrize("role_id,allow,server,expected", [
    (VIP, {"view_channel": True, "send_messages": True}, None, None),
    (123, {"view_channel": True}, None, OPENS),
    (VIP, {"view_channel": True, "manage_messages": True}, None, OPENS),
    (VIP, {}, discord.Permissions(kick_members=True), "Ce rôle donne des pouvoirs de modération ou d'administration."),
])
def test_listed_role_may_open_a_channel_but_never_give_powers(monkeypatch, role_id, allow, server, expected):
    async def unused(*a):
        return None
    monkeypatch.setattr(shop, "db_manager", NS(fetchval=unused))
    assert asyncio.run(shop.role_problem(guild_for(role_id, allow, server), role_id)) == expected


END = datetime(2027, 1, 3, 12, tzinfo=timezone.utc)


def test_reminder_survives_closed_dms_and_departed_members(monkeypatch):
    sent = []

    async def fetch(sql, *a):
        return [{"user_id": i, "name": "Princesse", "expires_at": END} for i in (1, 2, 4, 3)]

    async def closed(text):
        raise discord.Forbidden(NS(status=403, reason="x"), "fermé")

    async def timeout(text):
        raise TimeoutError

    async def ok(text):
        sent.append(text)

    members = {1: NS(id=1, send=closed), 4: NS(id=4, send=timeout), 3: NS(id=3, send=ok)}
    monkeypatch.setattr(shop, "db_manager", NS(fetch=fetch))
    asyncio.run(shop.remind_expiring(NS(get_member=members.get)))
    assert len(sent) == 1 and "« Princesse »" in sent[0]
    assert discord.utils.format_dt(END, "R") in sent[0]


def test_make_permanent_returns_the_role_names(monkeypatch):
    async def fetch(sql, *a):
        # Super-Membre seulement, même échu mais pas encore retiré par la boucle.
        assert a == (7, VIP) and "role_id = $2" in sql and "NOW()" not in sql
        return [{"name": "Princesse"}]
    monkeypatch.setattr(shop, "db_manager", NS(fetch=fetch))
    assert asyncio.run(shop.make_permanent(7)) == ["Princesse"]


@pytest.mark.parametrize("names,expected", [
    ([], "Aucun Super-Membre loué en cours pour Zed."),
    (["A", "B"], "✅ Définitif pour Zed : A, B. Les pièces ne sont pas rendues."),
])
def test_role_definitif_answer(monkeypatch, names, expected):
    from cogs.economy import shop as cog
    said = []

    async def defer(**k):
        pass

    async def send(message, **k):
        said.append(message)

    async def make(user_id):
        return names

    monkeypatch.setattr(cog, "shop", NS(make_permanent=make))
    interaction = NS(user=NS(id=9), response=NS(defer=defer), followup=NS(send=send))
    command = inspect.unwrap(cog.ShopCog.role_definitif.callback)
    asyncio.run(command(NS(), interaction, NS(id=2, display_name="Zed")))
    assert said == [expected]
