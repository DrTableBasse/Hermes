"""Migration 049 : ancienneté des membres (member_tenure, tenure_milestones, idempotence)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SQL_PATH = os.path.join(ROOT, "db", "migrations", "049_member_tenure.sql")
INIT_PATH = os.path.join(ROOT, "db", "init.sql")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_migration_049_idempotent_and_in_init():
    sql = _read(SQL_PATH)
    statements = [s.strip() for s in re.split(r";\s*(?:\n|$)", sql) if s.strip()]
    statements = [re.sub(r"--[^\n]*", "", s).strip() for s in statements]
    statements = [s for s in statements if s]
    assert statements, "migration vide"
    for statement in statements:
        assert re.match(
            r"(CREATE TABLE IF NOT EXISTS|CREATE INDEX IF NOT EXISTS)\b", statement
        ), statement[:80]
    assert "CREATE TABLE IF NOT EXISTS member_tenure" in sql
    assert "CREATE TABLE IF NOT EXISTS tenure_milestones" in sql
    init = _read(INIT_PATH)
    assert "CREATE TABLE IF NOT EXISTS member_tenure" in init
    assert "CREATE TABLE IF NOT EXISTS tenure_milestones" in init


def test_member_tenure_columns_and_constraints():
    sql = _read(SQL_PATH)
    assert re.search(r"user_id\s+BIGINT\s+PRIMARY KEY", sql)
    assert re.search(r"joined_at\s+TIMESTAMPTZ\s+NOT NULL", sql)
    assert re.search(
        r"source\s+TEXT\s+NOT NULL\s+CHECK \(source IN \('discord_backfill', 'join_event'\)\)", sql
    )
    assert re.search(r"recorded_at\s+TIMESTAMPTZ\s+NOT NULL DEFAULT now\(\)", sql)


def test_tenure_milestones_columns_and_primary_key():
    sql = _read(SQL_PATH)
    assert re.search(r"user_id\s+BIGINT\s+NOT NULL", sql)
    assert re.search(r"years\s+SMALLINT\s+NOT NULL\s+CHECK \(years > 0\)", sql)
    assert re.search(r"announced\s+BOOLEAN\s+NOT NULL", sql)
    assert "PRIMARY KEY (user_id, years)" in sql


def test_rgpd_erasure_comment_at_top():
    sql = _read(SQL_PATH)
    head = sql[:400]
    assert "effaçable sur demande (RGPD)" in head
    assert "DELETE FROM member_tenure" in head
    assert "tenure_milestones" in head
