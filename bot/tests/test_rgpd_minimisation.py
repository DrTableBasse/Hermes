"""Minimisation : /confess dit qui peut retrouver l'auteur, les adresses e-mail sont effacées."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_confess_says_that_administrators_can_find_the_author():
    source = _read("cogs", "fun", "confess.py")
    description = source.split('name="confess", description="')[1].split('"')[0]
    assert "administrateurs" in description and len(description) <= 100
    assert "anonymement" not in source


def test_stored_email_addresses_are_erased():
    migration = _read("..", "db", "migrations", "062_efface_emails.sql")
    assert """SET "email" = COALESCE("discordId", "id") || '@discord.invalid'""" in migration
    assert """NOT LIKE '%@discord.invalid'""" in migration
    assert '"accessToken" = NULL, "refreshToken" = NULL' in migration
