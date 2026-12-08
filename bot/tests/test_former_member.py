"""Modérateur ou auteur anonymisé par la purge RGPD (colonne à NULL) : « Ancien membre »."""
import asyncio
from types import SimpleNamespace as N

from cogs.moderation import audit as audit_cog, warn as warn_cog
from utils import command_manager
from utils.embed_style import FORMER_MEMBER, user_mention


def run(coro):
    return asyncio.run(coro)


def test_mention_of_a_known_or_anonymised_member():
    assert user_mention(5) == "<@5>" and user_mention(None) == FORMER_MEMBER == "Ancien membre"


class Interaction:
    def __init__(self):
        self.sent = []
        self.response = N(send_message=self._send, defer=self._defer)
        self.user, self.command, self.guild_id = N(id=1), N(qualified_name="warns"), 1

    async def _send(self, **kw):
        self.sent.append(kw)

    async def _defer(self, **kw):
        pass


def test_warns_command_names_an_anonymised_moderator(monkeypatch):
    async def warns(user_id):
        return [{"id": 1, "reason": "Spam", "create_time": 5, "moderator_id": None}]

    async def enabled(*a, **kw):
        return True

    monkeypatch.setattr(warn_cog.warn_manager, "get_user_warns", warns)
    monkeypatch.setattr(command_manager.CommandStatusManager, "get", enabled)
    interaction = Interaction()
    member = N(id=7, display_name="M", display_avatar=N(url="https://x/a.png"))
    run(warn_cog.WarnCog(None).warns.callback(warn_cog.WarnCog(None), interaction, member))
    field = interaction.sent[0]["embed"].fields[0].value
    assert "Ancien membre" in field and "<@None>" not in field


def test_audit_line_names_an_anonymised_moderator():
    line = audit_cog.warn_line({"create_time": 5, "reason": "Spam", "moderator_id": None})
    assert line.endswith("par Ancien membre")
    assert audit_cog.warn_line({"create_time": 5, "reason": "Spam", "moderator_id": 3}).endswith("par <@3>")
