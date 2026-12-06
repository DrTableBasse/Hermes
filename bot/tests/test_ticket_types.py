"""Types de tickets : lecture, validation des réponses, création unique."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.tickets import ticket_types as tt  # noqa: E402

run = asyncio.run


def field(label="Sujet", required=True, long=False, placeholder=None):
    return tt.TicketField(label, required, long, placeholder)


def make_type(fields=None, enabled=True, prefix="support", type_id=1):
    return tt.TicketType(
        id=type_id, slug="support", label="Support", emoji="🛠️", description="d", prefix=prefix,
        position=1, enabled=enabled,
        fields=fields if fields is not None else [field("Sujet"), field("Description", long=True)],
    )


# ── validation ──────────────────────────────────────────────────────────────

def test_valid_answers_are_paired_with_their_labels_and_trimmed():
    clean, errors = tt.validate_answers(make_type(), ["  Mon rang  ", "Il est faux\n"])
    assert errors == [] and clean == [("Sujet", "Mon rang"), ("Description", "Il est faux")]


def test_required_field_left_empty_is_an_error_naming_the_field():
    clean, errors = tt.validate_answers(make_type(), ["   ", "ok"])
    assert errors and "Sujet" in errors[0]


def test_optional_field_may_be_empty():
    t = make_type([field("Sujet"), field("Lien", required=False)])
    clean, errors = tt.validate_answers(t, ["a", ""])
    assert errors == [] and clean == [("Sujet", "a"), ("Lien", "")]


def test_short_answers_are_capped_at_100_and_long_ones_at_1000():
    t = make_type()
    assert tt.validate_answers(t, ["x" * 100, "y" * 1000])[1] == []
    assert tt.validate_answers(t, ["x" * 101, "y"])[1]
    assert tt.validate_answers(t, ["x", "y" * 1001])[1]


def test_wrong_number_of_answers_is_refused():
    assert tt.validate_answers(make_type(), ["a"])[1]
    assert tt.validate_answers(make_type(), ["a", "b", "c"])[1]


def test_control_characters_are_removed_but_mentions_are_kept_as_text():
    clean, errors = tt.validate_answers(make_type(), ["a\x00b\x07", "@everyone ligne1\nligne2"])
    assert errors == []
    assert clean[0][1] == "ab" and clean[1][1] == "@everyone ligne1\nligne2"


# ── lecture ─────────────────────────────────────────────────────────────────

class FakeDb:
    def __init__(self, rows=(), val=None, row=None):
        self.rows, self.val, self.row, self.calls = list(rows), val, row, []

    async def fetch(self, q, *a):
        self.calls.append((q, a))
        return self.rows

    async def fetchval(self, q, *a):
        self.calls.append((q, a))
        return self.val

    async def fetchrow(self, q, *a):
        self.calls.append((q, a))
        return self.row


def row(slug="support", fields=None, enabled=True, tid=1):
    raw = fields if fields is not None else [
        {"label": "Sujet", "required": True, "long": False, "placeholder": None}]
    return {"id": tid, "slug": slug, "label": slug.title(), "emoji": "🛠️", "description": "",
            "prefix": slug, "position": tid, "enabled": enabled, "fields": json.dumps(raw)}


def test_load_types_parses_json_fields_and_asks_only_for_enabled_by_default(monkeypatch):
    db = FakeDb(rows=[row("support"), row("autre", tid=2)])
    monkeypatch.setattr(tt, "db_manager", db)
    types = run(tt.load_types(1))
    assert [t.slug for t in types] == ["support", "autre"]
    assert types[0].fields == [tt.TicketField("Sujet", True, False, None)]
    sql = db.calls[0][0]
    assert "enabled" in sql and "ORDER BY position, id" in sql
    run(tt.load_types(1, only_enabled=False))
    assert "enabled = TRUE" not in db.calls[1][0]


def test_load_types_accepts_fields_already_decoded(monkeypatch):
    r = row()
    r["fields"] = json.loads(r["fields"])
    monkeypatch.setattr(tt, "db_manager", FakeDb(rows=[r]))
    assert run(tt.load_types(1))[0].fields[0].label == "Sujet"


def test_get_type_returns_none_when_missing(monkeypatch):
    monkeypatch.setattr(tt, "db_manager", FakeDb(row=None))
    assert run(tt.get_type(9)) is None


def test_open_panel_ticket_only_counts_tickets_with_a_type(monkeypatch):
    db = FakeDb(val=1)
    monkeypatch.setattr(tt, "db_manager", db)
    assert run(tt.has_open_panel_ticket(1, 7)) is True
    sql = db.calls[0][0]
    assert "type_id IS NOT NULL" in sql and "status = 'open'" in sql
    db.val = None
    assert run(tt.has_open_panel_ticket(1, 7)) is False


# ── création ────────────────────────────────────────────────────────────────

def env(monkeypatch, *, ticket_type="default", open_ticket=False, create_returns="chan"):
    st = NS(created=[], concurrent=False)
    t = make_type() if ticket_type == "default" else ticket_type

    async def get_type(type_id):
        return t

    async def has_open(guild_id, user_id):
        return open_ticket or bool(st.created)

    async def create_ticket_channel(guild, member, subject, description, **kw):
        await asyncio.sleep(0.01)
        st.created.append((subject, description, kw))
        return (NS(id=500), 20) if create_returns == "chan" else None

    monkeypatch.setattr(tt, "get_type", get_type)
    monkeypatch.setattr(tt, "has_open_panel_ticket", has_open)
    bot = NS(get_cog=lambda name: NS(create_ticket_channel=create_ticket_channel) if name == "Tickets" else None)
    guild, member = NS(id=1), NS(id=7)
    return st, bot, guild, member


def test_missing_or_disabled_type_is_unavailable_and_creates_nothing(monkeypatch):
    for t in (None, make_type(enabled=False)):
        st, bot, guild, member = env(monkeypatch, ticket_type=t)
        assert run(tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"])).status == "unavailable"
        assert st.created == []


def test_invalid_answers_report_errors_and_create_nothing(monkeypatch):
    st, bot, guild, member = env(monkeypatch)
    result = run(tt.create_ticket_from_type(bot, guild, member, 1, ["", "b"]))
    assert result.status == "invalid" and result.errors and st.created == []


def test_member_with_an_open_panel_ticket_gets_already(monkeypatch):
    st, bot, guild, member = env(monkeypatch, open_ticket=True)
    assert run(tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"])).status == "already"
    assert st.created == []


def test_creation_passes_prefix_type_and_answers_once(monkeypatch):
    st, bot, guild, member = env(monkeypatch)
    result = run(tt.create_ticket_from_type(bot, guild, member, 1, ["Mon rang", "Il est faux"]))
    assert result.status == "opened" and result.channel.id == 500
    subject, description, kw = st.created[0]
    assert subject.startswith("Support") and "Mon rang" in subject
    assert kw["prefix"] == "support" and kw["type_id"] == 1
    assert kw["answers"] == [("Sujet", "Mon rang"), ("Description", "Il est faux")]
    assert "Il est faux" in description


def test_failed_channel_creation_is_reported(monkeypatch):
    st, bot, guild, member = env(monkeypatch, create_returns=None)
    assert run(tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"])).status == "failed"


def test_missing_tickets_cog_is_a_failure_not_a_crash(monkeypatch):
    st, bot, guild, member = env(monkeypatch)
    bot = NS(get_cog=lambda name: None)
    assert run(tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"])).status == "failed"


def test_two_simultaneous_requests_from_one_member_create_a_single_ticket(monkeypatch):
    st, bot, guild, member = env(monkeypatch)

    async def both():
        return await asyncio.gather(
            tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"]),
            tt.create_ticket_from_type(bot, guild, member, 1, ["a", "b"]),
        )

    results = run(both())
    assert sorted(r.status for r in results) == ["already", "opened"] and len(st.created) == 1


def test_a_type_without_fields_is_not_offered(monkeypatch):
    monkeypatch.setattr(tt, "db_manager", FakeDb(rows=[row("vide", fields=[]), row("support", tid=2)]))
    assert [t.slug for t in run(tt.load_types(1))] == ["support"]
