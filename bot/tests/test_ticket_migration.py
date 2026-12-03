"""Migration 033 : types de tickets (colonnes, cinq types de départ, idempotence)."""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SQL_PATH = os.path.join(ROOT, "db", "migrations", "033_ticket_types.sql")

EXPECTED_PREFIXES = {
    "support": "support", "partenariat": "partenariat", "signalement": "signalement",
    "candidature": "candidature", "autre": "ticket",
}


def _sql() -> str:
    with open(SQL_PATH, encoding="utf-8") as f:
        return f.read()


def _field_blocks(sql: str) -> list[list[dict]]:
    return [json.loads(m) for m in re.findall(r"'(\[\{.*?\}\])'::jsonb", sql, flags=re.S)]


def test_migration_adds_the_columns_idempotently():
    sql = _sql()
    for column in ("slug", "prefix", "position", "enabled", "fields"):
        assert re.search(rf"ADD COLUMN IF NOT EXISTS {column}\b", sql), column
    assert re.search(r"ALTER TABLE tickets\s+ADD COLUMN IF NOT EXISTS answers JSONB", sql)
    assert "CREATE UNIQUE INDEX IF NOT EXISTS" in sql


def test_the_five_starting_types_are_seeded_with_their_prefixes():
    sql = _sql()
    for slug, prefix in EXPECTED_PREFIXES.items():
        assert re.search(rf"'{slug}'\s*,\s*'{prefix}'", sql), (slug, prefix)
    assert "ON CONFLICT (slug) DO NOTHING" in sql
    assert "WHERE NOT EXISTS" in sql  # la ligne de panneau n'est créée qu'une fois


def test_every_field_set_respects_the_discord_modal_limits():
    blocks = _field_blocks(_sql())
    assert len(blocks) == 5
    for fields in blocks:
        assert 1 <= len(fields) <= 5
        for field in fields:
            assert set(field) == {"label", "required", "long", "placeholder"}
            assert 1 <= len(field["label"]) <= 45
            assert isinstance(field["required"], bool) and isinstance(field["long"], bool)
        assert any(f["required"] for f in fields)


def test_legacy_types_are_disabled_before_they_get_a_slug():
    sql = _sql()
    disable = sql.index("SET enabled = FALSE WHERE slug IS NULL")
    assert disable < sql.index("SET slug = 'type-'")
