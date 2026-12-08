"""Export RGPD : la liste ``rgpd.registry`` contre une base réellement reconstruite.

Les tests sur base réelle ne tournent qu'avec ``HERMES_TEST_DB=1`` (job CI ``db:export``) :
variables PG_HOST, PG_PORT, PG_USER, PG_PASSWORD, PG_DB d'une base JETABLE.
"""
import io
import json
import os
import zipfile
from datetime import datetime, timezone

import pytest

import database
from rgpd import purge_rules, registry
from rgpd.export import build_export

live = pytest.mark.skipif(os.getenv("HERMES_TEST_DB") != "1", reason="HERMES_TEST_DB=1 absent")


@pytest.fixture
async def pool():
    await database.init_pool()
    yield
    await database.close_pool()


async def live_columns() -> dict[str, set[str]]:
    columns: dict[str, set[str]] = {}
    for row in await database.fetch(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"):
        columns.setdefault(row["table_name"], set()).add(row["column_name"])
    return columns


@live
async def test_toutes_les_colonnes_sont_classees(pool):
    assert registry.unclassified(await live_columns()) == []


@live
async def test_toutes_les_colonnes_ont_une_regle_de_purge(pool):
    columns = await live_columns()
    assert purge_rules.unclassified_purge(columns) == []
    # Une règle ne doit pas viser une colonne qui n'existe plus.
    stale = [f"{table}.{column}" for table, rules in purge_rules.PURGE.items() for column in rules
             if column not in columns.get(table, set())]
    assert stale == []


@live
async def test_chaque_requete_s_execute(pool):
    for source in registry.SOURCES:
        await database.fetch(source.sql, 1)


def test_aucun_secret_dans_les_sources():
    for s in registry.SOURCES:
        for column in s.columns:
            assert (s.table, column) not in registry.FORBIDDEN


def test_cles_uniques():
    keys = [(s.file, s.key) for s in registry.SOURCES if s.key != "actions_equipe"]
    assert len(keys) == len(set(keys))


def test_colonne_ou_table_non_classee_signalee():
    columns = {"nouvelle_table": {"user_id"}, "wallets": {"user_id", "balance", "infinite", "nouvelle"}}
    assert registry.unclassified(columns) == ["nouvelle_table", "wallets.nouvelle"]


# ── Contenu réel de l'archive ────────────────────────────────────────────────

ME, OTHER, STAFF = 900000000000000001, 900000000000000002, 900000000000000003
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
_CLEANUP = (
    ("endorsements", "from_user_id"), ("warn", "user_id"), ("push_subscriptions", "user_id"),
    ("user_sessions", "user_id"), ("ad_requests", "user_id"), ("suggestions", "user_id"),
    ("gallery_items", "author_id"), ("wafi_events", "created_by"), ("role_rules", "created_by"),
    ("bot_settings", "updated_by"), ("site_pages", "updated_by"), ("site_permissions", "granted_by"),
    ("channel_templates", "applied_by"), ("live_sources", "created_by"), ("user_voice_data", "user_id"),
)


async def _clean():
    for table, column in _CLEANUP:
        await database.execute(f"DELETE FROM {table} WHERE {column} = ANY($1::bigint[])", [ME, OTHER, STAFF])
    await database.execute('DELETE FROM "user" WHERE id LIKE \'rgpd-%\'')


@pytest.fixture
async def members(pool):
    await _clean()
    for user_id, name in ((ME, "membre-exporte"), (OTHER, "TIERS-pseudo"), (STAFF, "membre-equipe")):
        await database.execute("INSERT INTO user_voice_data (user_id, username) VALUES ($1, $2)", user_id, name)
    yield
    await _clean()


async def _files(discord_id: int) -> dict[str, str]:
    archive = zipfile.ZipFile(io.BytesIO(await build_export(discord_id, NOW)))
    return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


@live
async def test_secrets_et_tiers_absents(members):
    for user_id, key in ((ME, "rgpd-me"), (OTHER, "rgpd-other")):
        await database.execute('INSERT INTO "user" (id, name, "discordId") VALUES ($1, $1, $2)', key, str(user_id))
        await database.execute(
            'INSERT INTO account (id, "accountId", "providerId", "userId", "accessToken", "refreshToken", '
            '"idToken", password) VALUES ($1, $2, \'discord\', $1, \'SECRET-a\', \'SECRET-r\', \'SECRET-i\', '
            "'SECRET-p')", key, str(user_id))
        await database.execute(
            'INSERT INTO session (id, "expiresAt", token, "userId") VALUES ($1, NOW(), $2, $1)',
            key, f"SECRET-s-{key}")
        await database.execute(
            "INSERT INTO user_sessions (user_id, access_token, refresh_token, expires_at) "
            "VALUES ($1, 'SECRET-ua', 'SECRET-ur', NOW())", user_id)
        await database.execute(
            "INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) "
            "VALUES ($1, $2, 'SECRET-k', 'SECRET-au')", user_id, f"https://SECRET-e/{key}")
    await database.execute(
        "INSERT INTO warn (user_id, reason, create_time, moderator_id) VALUES ($1, 'motif-attendu', 1, $2)",
        ME, OTHER)
    await database.execute(
        "INSERT INTO endorsements (from_user_id, to_user_id, category) VALUES ($1, $2, 'funny')", OTHER, ME)
    # Action du membre dans le ticket puis dans le salon loué d'un autre : leur nom porte son pseudo.
    await database.execute(
        "INSERT INTO tickets (guild_id, channel_id, user_id, ticket_number) VALUES (1, 900100, $1, 1)", OTHER)
    await database.execute(
        "INSERT INTO voice_rentals (user_id, paid, channel_id, status, expires_at) "
        "VALUES ($1, 0, 900101, 'ended', NOW())", OTHER)
    for channel in (900100, 900101):
        await database.execute(
            "INSERT INTO audit_events (kind, action, source, actor_id, channel_id, channel_name, details) "
            "VALUES ('message', 'edit', 'discord', $1, $2, 'salon-TIERS-pseudo', '{}'::jsonb)", ME, channel)

    files = await _files(ME)

    for name, content in files.items():
        for forbidden in ("SECRET-", "TIERS-pseudo", str(OTHER), "rgpd-other"):
            assert forbidden not in content, f"{forbidden} dans {name}"
    assert "motif-attendu" in files["moderation.json"]
    assert json.loads(files["contributions.json"])["recommandations_recues"][0]["categorie"] == "funny"
    assert json.loads(files["compte.json"])["sessions_du_site"]


@live
async def test_actions_de_l_equipe_retrouvees(members):
    inserts = (
        "INSERT INTO warn (user_id, reason, create_time, moderator_id) VALUES ($2, 'x', 1, $1)",
        "INSERT INTO ad_requests (user_id, body, price, status, decided_by, decided_at) "
        "VALUES ($2, 'x', 0, 'rejected', $1, NOW())",
        "INSERT INTO suggestions (guild_id, user_id, content, decided_by, decided_at) "
        "VALUES (1, $2, 'x', $1, NOW())",
        "INSERT INTO gallery_items (message_id, author_id, approved_by, kind) VALUES (900001, $2, $1, 'image')",
    )
    for sql in inserts:
        await database.execute(sql, STAFF, OTHER)
    for sql in (
        "INSERT INTO wafi_events (kind, title, max_per_user, closes_at, created_by, channel_id) "
        "VALUES ('raffle', 'x', 1, NOW(), $1, 1)",
        "INSERT INTO role_rules (condition_type, condition_value, role_id, created_by) "
        "VALUES ('rgpd', '1', 1, $1)",
        "INSERT INTO bot_settings (key, value, updated_by) VALUES ('rgpd_cle', 'SECRET-valeur', $1)",
        "INSERT INTO site_pages (slug, updated_by, updated_at) VALUES ('rgpd-page', $1, NOW())",
        "INSERT INTO site_permissions (discord_role_id, permission, granted_by) VALUES (1, 'rgpd.droit', $1)",
        "INSERT INTO channel_templates (channel_id, template, applied_by) VALUES (900001, 'rgpd', $1)",
        "INSERT INTO live_sources (guild_id, platform, external_id, display_name, discord_channel_id, "
        "created_by, updated_by, updated_at) VALUES (1, 'twitch', 'rgpd', 'TIERS-chaine', 900001, $1, $1, NOW())",
    ):
        await database.execute(sql, STAFF)

    files = await _files(STAFF)

    actions = json.loads(files["journaux.json"])["actions_equipe"]
    assert sorted(a["quoi"] for a in actions) == sorted([
        "avertissement donné", "publicité tranchée", "suggestion tranchée", "élément de galerie approuvé",
        "tombola ou pari créé (date de clôture)", "règle de rôle créée", "réglage du bot : rgpd_cle",
        "page du site modifiée : rgpd-page", "droit accordé : rgpd.droit", "modèle de salon appliqué : rgpd",
        "alerte live créée : twitch", "alerte live modifiée : twitch",
    ])
    assert [a["quoi"] for a in actions if not a["quand"]] == []
    for name, content in files.items():
        for forbidden in ("SECRET-", "TIERS-", str(OTHER)):
            assert forbidden not in content, f"{forbidden} dans {name}"
