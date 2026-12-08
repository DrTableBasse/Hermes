"""Purge RGPD sur base réelle (job CI ``db:export``, base JETABLE : elle est vidée avant chaque test).

On construit une règle à la fois, à partir de ``purge_rules.PURGE`` : pour chaque règle, une ligne du
membre X (ou une ligne d'un autre qui cite X), puis on cherche X (identifiant, pseudo, surnom) dans un
parcours SQL de toutes les tables. Le binaire ``pg_dump`` n'est pas utilisé : ``SELECT t::text``.
"""
import itertools
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import database
from rgpd import purge, purge_loop, purge_rules

live = pytest.mark.skipif(os.getenv("HERMES_TEST_DB") != "1", reason="HERMES_TEST_DB=1 absent")

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
YEAR = timedelta(days=365)
X, Y, P, W, B, K, ORPHAN, H = (910000000000000000 + i for i in range(1, 9))
PSEUDO_X, NICK_X = "Xavier-Zorglub", "Zorglub-surnom"
# Nom du compte du site de X, porté aussi par H (présent) : H ne doit rien perdre.
HOMO = "Homonyme-Sam"

# Tables qui ont leur propre durée de conservation (journaux, messages de salons loués) : hors parcours.
OWN_RETENTION = {"audit_events", "site_requests", "voice_rental_messages", "bot_heartbeats", "schema_migrations"}
SANCTION_TABLES = {"warn", "automod_logs", "automod_cases", "appeals", "voice_rental_bans", "admin_logs"}
# Où l'identifiant de X peut encore figurer après l'étape 1 : sanctions, tickets de sanction (et la
# transcription d'un autre), ligne réduite de user_voice_data, cas « kicked » de member_checks.
ALLOWED_AFTER_STAGE1 = SANCTION_TABLES | {"tickets", "member_checks", "user_voice_data"}
# Où le pseudo ou le surnom de X peut encore figurer après l'étape 1 : la transcription du ticket d'un autre
# et la ligne d'admin_logs qui le désigne comme cible (sanction).
ALLOWED_PSEUDO_AFTER_STAGE1 = {"tickets", "admin_logs"}
# Après l'étape 2 : seule la transcription du ticket d'un autre (limite assumée, spec § 8).
ALLOWED_AFTER_STAGE2 = {"tickets"}

OLD = datetime(2020, 1, 1, tzinfo=timezone.utc)
RECENT = NOW - timedelta(days=1)
OVERRIDES: dict[str, dict] = {
    "ad_requests": {"status": "rejected"},
    "wafi_events": {"status": "done", "kind": "raffle", "max_per_user": 1},
    "tickets": {"status": "closed", "channel_deleted_at": OLD},
    "voice_rentals": {"status": "ended"},
    "automod_cases": {"status": "lifted"},
    "appeals": {"status": "accepted"},
    "community_events": {"status": "done", "starts_at": OLD, "ends_at": OLD + timedelta(hours=1)},
    "member_checks": {"status": "approved"},
    "birthdays": {"day": 1, "month": 1},
    "endorsements": {"category": lambda: next(_categories)},
    "community_event_signups": {"answer": "yes"},
    "article_votes": {"vote_type": 1},
    "suggestion_votes": {"vote": 1},
    "leaderboard_snapshots": {"metric_type": "xp", "period_type": "weekly"},
    "wafi_stakes": {"qty": 1, "paid": 1},
    "member_tenure": {"source": "join_event"},
    "tenure_milestones": {"years": 1},
    "community_event_reminders": {"kind": "day"},
    "live_sources": {"platform": "twitch"},
    "lfg_posts": {"slots": 2},
    "role_rules": {"role_id": 1},
}

_counter = itertools.count(1000)
_categories = itertools.cycle(["helpful", "funny", "creative", "inclusive"])
_meta_cache: dict[str, tuple] = {}


@pytest.fixture
async def pool():
    await database.init_pool()
    yield
    await database.close_pool()


async def _meta(table: str):
    if table not in _meta_cache:
        quoted = '"' + table + '"'
        columns = await database.fetch(
            "SELECT a.attname AS name, format_type(a.atttypid, a.atttypmod) AS typ, a.attnotnull AS notnull, "
            "a.atthasdef AS hasdef, a.attidentity <> '' AS ident FROM pg_attribute a "
            "WHERE a.attrelid = $1::regclass AND a.attnum > 0 AND NOT a.attisdropped", quoted)
        fks = await database.fetch(
            "SELECT a.attname AS col, c.confrelid::regclass::text AS ptable, pa.attname AS pcol "
            "FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
            "JOIN pg_attribute pa ON pa.attrelid = c.confrelid AND pa.attnum = c.confkey[1] "
            "WHERE c.contype = 'f' AND c.conrelid = $1::regclass AND array_length(c.conkey, 1) = 1", quoted)
        _meta_cache[table] = (columns, {f["col"]: (f["ptable"].strip('"'), f["pcol"]) for f in fks})
    return _meta_cache[table]


def _filler(typ: str):
    n = next(_counter)
    if typ.endswith("[]"):
        return []
    if typ.startswith(("character", "text")):
        return f"v{n}"
    if typ in ("integer", "smallint", "bigint", "numeric"):
        return n
    if typ == "boolean":
        return False
    if typ.startswith("timestamp"):
        return RECENT  # récent : les identifiants de remplissage ne deviennent pas des orphelins à purger
    if typ == "date":
        return RECENT.date()
    if typ == "jsonb":
        return "{}"
    if typ == "uuid":
        return str(uuid.uuid4())
    raise AssertionError(f"type sans valeur de remplissage : {typ}")


async def ins(table: str, **vals) -> dict:
    """Insère une ligne : colonnes demandées, puis valeurs neutres pour les colonnes obligatoires
    (clé étrangère vers un membre : Y ; vers une autre table : une ligne parente créée à la volée)."""
    vals = {**{k: (v() if callable(v) else v) for k, v in OVERRIDES.get(table, {}).items()}, **vals}
    columns, fks = await _meta(table)
    for c in columns:
        name = c["name"]
        if name in vals or not c["notnull"] or c["hasdef"] or c["ident"]:
            continue
        if name in fks:
            ptable, pcol = fks[name]
            vals[name] = Y if ptable == "user_voice_data" else (await ins(ptable))[pcol]
        else:
            vals[name] = _filler(c["typ"])
    types = {c["name"]: c["typ"] for c in columns}
    names = list(vals)
    sql = ('INSERT INTO "' + table + '" (' + ", ".join('"' + n + '"' for n in names) + ") VALUES ("
           + ", ".join(f"${i + 1}::{types[n]}" for i, n in enumerate(names)) + ") RETURNING *")
    return dict(await database.fetchrow(sql, *[vals[n] for n in names]))


async def public_tables() -> list[str]:
    rows = await database.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
    return [r["tablename"] for r in rows]


async def dump(skip=OWN_RETENTION) -> dict[str, list[str]]:
    """Parcours SQL de toutes les tables publiques : une ligne = son texte (``t::text``)."""
    out = {}
    for table in await public_tables():
        if table not in skip:
            out[table] = [r["t"] for r in await database.fetch('SELECT t::text AS t FROM "' + table + '" t')]
    return out


def mention(text: str, *needles: str) -> bool:
    return any(n in text for n in needles)


def where(snapshot: dict[str, list[str]], *needles: str) -> dict[str, list[str]]:
    found = {t: [r for r in rows if mention(r, *needles)] for t, rows in snapshot.items()}
    return {t: rows for t, rows in found.items() if rows}


async def build_world(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    (tmp_path / "gallery").mkdir()
    tables = [t for t in await public_tables() if t != "schema_migrations"]
    await database.execute("TRUNCATE " + ", ".join('"' + t + '"' for t in tables) + " RESTART IDENTITY CASCADE")
    await database.execute("INSERT INTO bot_heartbeats VALUES (date_trunc('minute', now()))")

    left_x = NOW - 2 * YEAR - timedelta(days=1)
    members = {
        Y: ("Yvon", True, None), P: ("Pierre", False, left_x),            # P : départ noté, mais Discord le dit présent
        W: ("Wilfrid", False, NOW - YEAR), B: ("Bruno", False, left_x),
        K: ("Kevin", False, NOW - 3 * YEAR - timedelta(days=1)),
        X: (PSEUDO_X, False, left_x), H: ("Hector", True, None),
    }
    for uid, (name, is_member, left) in members.items():
        await ins("user_voice_data", user_id=uid, username=name, is_member=is_member, left_at=left,
                  nickname={X: NICK_X, H: HOMO}.get(uid), discord_avatar="avatar-" + name,
                  total_time=500, last_seen=OLD)

    # Une ligne par règle : X (ou une ligne d'un autre qui le cite), puis des lignes pour les autres membres.
    for table, rules in purge_rules.PURGE.items():
        for column, rule in rules.items():
            if rule in ("delete", "sanction", "anonymize", "staff"):
                await ins(table, **{column: X})
                # Les autres membres : leurs lignes ; pour une colonne « équipe », Y est lui aussi cité.
                for other in ((Y,) if rule == "staff" else (Y, P, W, B, K)):
                    await ins(table, **{column: other})
            elif rule == "name":
                for form in (PSEUDO_X, str(X)):
                    await ins(table, **{column: form})
                await ins(table, **{column: "Yvon"})
                await ins(table, **{column: HOMO})   # H, présent, porte le même nom que le compte de X

    # Compte du site.
    await ins("admin_logs", actor_id=H, actor_name=HOMO)
    await ins("user", id=f"u-{X}", name=HOMO, discordId=str(X), email="x@example.org", createdAt=OLD, updatedAt=OLD)
    await ins("session", userId=f"u-{X}", updatedAt=OLD)
    await ins("account", userId=f"u-{X}")
    await ins("user", id=f"u-{Y}", name="Yvon", discordId=str(Y), createdAt=OLD, updatedAt=OLD)
    await ins("session", userId=f"u-{Y}")
    # Pièces et événements clos.
    await ins("wallets", user_id=X, balance=50)
    await ins("wallets", user_id=Y, balance=70)
    await ins("wafi_ledger", user_id=X, delta=5, reason="x")
    await ins("wafi_ledger", user_id=Y, delta=5, reason="y")
    await ins("wafi_stakes", user_id=X)
    await ins("birthday_payouts", user_id=X, year=2020)
    await ins("wafi_events", winner_id=X)
    # Galerie : un fichier pour X, un pour Y.
    for uid, name in ((X, "x.png"), (Y, "y.png")):
        (tmp_path / "gallery" / name).write_bytes(b"png")
        await ins("gallery_items", author_id=uid, file_name=name, kind="image")
    # Compte rendu d'événement avec X dans la liste des présents.
    await ins("community_events", report=json.dumps({"attended": [X, Y], "peak": 2}))
    # Tickets : normal, de sanction (cas automod), de contestation, ouvert (B), et transcription d'un autre.
    ch_sanction, ch_appeal, ch_other = (next(_counter) for _ in range(3))
    await ins("tickets", user_id=X)
    await ins("tickets", user_id=X, channel_id=ch_sanction)
    await ins("automod_cases", user_id=X, ticket_channel_id=ch_sanction)
    await ins("tickets", user_id=X, channel_id=ch_appeal)
    await ins("appeals", user_id=X, ticket_channel_id=ch_appeal)
    await ins("tickets", user_id=B, status="open", channel_deleted_at=None)
    await ins("tickets", user_id=Y, channel_id=ch_other, transcript_html=f"<p>{PSEUDO_X} a écrit ici</p>")
    await ins("member_checks", user_id=X, status="kicked")
    await ins("admin_logs", target_id=X, target_name=PSEUDO_X, details=json.dumps({"qui": PSEUDO_X}))
    await ins("audit_events", actor_id=X, actor_name=PSEUDO_X, source="site")

    async def bot_post(path, json=None, timeout=1.5):
        ids = json["ids"]
        return {"present": [i for i in ids if i in (Y, P)], "banned": [i for i in ids if i == K]}

    monkeypatch.setattr(purge, "bot_post", bot_post)
    return SimpleNamespace(tmp=tmp_path, before=await dump(), ch_sanction=ch_sanction, ch_appeal=ch_appeal)


@pytest.fixture
async def world(pool, tmp_path, monkeypatch):
    return await build_world(tmp_path, monkeypatch)


@live
async def test_etape1_ne_laisse_que_les_sanctions(world):
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted is None and report.stage1 >= 2   # X et K ; P est présent, B est bloqué
    assert report.skipped == [(B, "ticket_ouvert")]
    after = await dump()
    assert set(where(after, str(X))) <= ALLOWED_AFTER_STAGE1, set(where(after, str(X))) - ALLOWED_AFTER_STAGE1
    assert set(where(after, PSEUDO_X, NICK_X)) <= ALLOWED_PSEUDO_AFTER_STAGE1
    # Les lignes de sanction de X sont toujours là.
    for table in SANCTION_TABLES:
        assert where(after, str(X)).get(table), table
    # Dans les tickets : seuls les tickets de sanction et la transcription d'un autre.
    for row in where(after, str(X), PSEUDO_X).get("tickets", []):
        assert str(world.ch_sanction) in row or str(world.ch_appeal) in row or "a écrit ici" in row, row
    # Les tickets de sanction restent (étape 2), le ticket ordinaire de X est parti.
    tickets = await database.fetch("SELECT channel_id FROM tickets WHERE user_id = $1", X)
    assert {t["channel_id"] for t in tickets} == {world.ch_sanction, world.ch_appeal}
    # La ligne user_voice_data est réduite.
    reduced = await database.fetchrow("SELECT * FROM user_voice_data WHERE user_id = $1", X)
    assert reduced["purged_at"] is not None and reduced["is_member"] is False
    assert reduced["left_at"] is not None
    assert reduced["username"] != PSEUDO_X and reduced["nickname"] is None and reduced["discord_avatar"] is None
    assert reduced["total_time"] == 0 and reduced["last_seen"] is None
    # Seul le kicked de member_checks reste.
    assert await database.fetchval("SELECT array_agg(status) FROM member_checks WHERE user_id = $1", X) == ["kicked"]


@live
async def test_etape2_ne_laisse_rien(world):
    await purge.run_once(NOW, apply=True)
    report = await purge.run_once(NOW + YEAR, apply=True)
    assert report.aborted is None and report.stage2 >= 1
    after = await dump()
    left = where(after, str(X), PSEUDO_X, NICK_X)
    assert set(left) <= ALLOWED_AFTER_STAGE2, left
    for row in left.get("tickets", []):
        assert "a écrit ici" in row
    assert await database.fetchval("SELECT count(*) FROM user_voice_data WHERE user_id = $1", X) == 0
    # Un membre banni (K) garde ses sanctions à 3 ans.
    for table in SANCTION_TABLES:
        assert where(after, str(K)).get(table), table


@live
async def test_aucune_cascade_imprevue(world):
    await purge.run_once(NOW, apply=True)
    await purge.run_once(NOW + YEAR, apply=True)
    after = await dump()
    for table, rows in world.before.items():
        gone = [r for r in rows if r not in after[table]]
        # Une ligne disparue ou modifiée désigne X (ou W, que le second passage a lui-même purgé à 2 ans).
        for row in gone:
            if table == "user_voice_data" and str(P) in row:
                continue  # P : Discord le dit présent, left_at remis à NULL
            assert mention(row, str(X), PSEUDO_X, NICK_X, str(K), str(W), "Wilfrid"), (table, row)
        assert len(after[table]) <= len(rows) or table in ("user_voice_data",), table
    # Le contenu lu par d'autres reste, sans auteur.
    for table, column in (("articles", "author_id"), ("article_comments", "user_id"), ("suggestions", "user_id"),
                          ("media", "uploaded_by"), ("community_events", "organizer_id")):
        assert len(after[table]) == len(world.before[table]), table
    assert await database.fetchval("SELECT count(*) FROM article_comments WHERE user_id = $1", X) == 0


@live
async def test_les_autres_sont_intacts(world):
    await purge.run_once(NOW, apply=True)
    after = await dump()
    ignore = (str(X), PSEUDO_X, NICK_X, str(K))
    for table, rows in world.before.items():
        for row in rows:
            if mention(row, *ignore):
                continue
            if table == "user_voice_data" and str(P) in row:
                continue  # left_at remis à NULL : voulu
            assert row in after[table], (table, row)
    # K (banni) garde ses sanctions ; P (présent sur Discord) retrouve left_at NULL.
    for table in SANCTION_TABLES:
        assert where(after, str(K)).get(table), table
    assert await database.fetchval("SELECT left_at FROM user_voice_data WHERE user_id = $1", P) is None
    # B (ticket ouvert) : sauté avec sa raison, rien d'effacé.
    assert (B, "ticket_ouvert") in (await purge.run_once(NOW, apply=False)).skipped


@live
async def test_essai_sur_base_reelle_n_efface_rien(world):
    report = await purge.run_once(NOW, apply=False)
    assert report.stage1 >= 1 and sum(report.rows.values()) > 0
    assert await dump() == world.before
    assert (world.tmp / "gallery" / "x.png").exists()


@live
async def test_fichier_de_galerie_supprime_apres_le_commit(world):
    await purge.run_once(NOW, apply=True)
    assert not (world.tmp / "gallery" / "x.png").exists()
    assert (world.tmp / "gallery" / "y.png").exists()


@live
async def test_fichier_de_galerie_absent(world):
    (world.tmp / "gallery" / "x.png").unlink()
    report = await purge.run_once(NOW, apply=True)
    assert report.skipped == [(B, "ticket_ouvert")]
    assert await database.fetchval("SELECT count(*) FROM gallery_items WHERE author_id = $1", X) == 0


@live
async def test_orphelin_compte_du_site_seul(world):
    await ins("user", id=f"u-{ORPHAN}", name="Fantome", discordId=str(ORPHAN), createdAt=OLD,
              updatedAt=NOW - 2 * YEAR - timedelta(days=1))
    await ins("session", userId=f"u-{ORPHAN}", createdAt=OLD, updatedAt=NOW - 2 * YEAR - timedelta(days=1))
    await ins("account", userId=f"u-{ORPHAN}")
    assert await database.fetchval("SELECT count(*) FROM user_voice_data WHERE user_id = $1", ORPHAN) == 0
    report = await purge.run_once(NOW, apply=True)
    assert report.aborted is None
    for table, column in (("user", "id"), ("session", "userId"), ("account", "userId")):
        assert await database.fetchval(f'SELECT count(*) FROM "{table}" WHERE "{column}" = $1', f"u-{ORPHAN}") == 0
    # Le compte récent de Y n'est pas touché.
    assert await database.fetchval('SELECT count(*) FROM "user" WHERE id = $1', f"u-{Y}") == 1


@live
async def test_orphelin_sans_date_n_est_pas_candidat(world):
    await database.execute("INSERT INTO wallets (user_id, balance) VALUES ($1, 1)", ORPHAN)
    ids = {c.user_id for c in await purge.candidates(NOW + 10 * YEAR)}
    assert ORPHAN not in ids
    assert ORPHAN in await purge.undated_orphans()
    # Un identifiant qui a aussi une ligne datée n'est pas « sans date » ; un membre connu non plus.
    assert not {X, Y, P} & set(await purge.undated_orphans())
    await database.execute("INSERT INTO activity_daily (user_id, day) VALUES ($1, $2)", ORPHAN, OLD.date())
    assert ORPHAN not in await purge.undated_orphans()


@live
async def test_candidats(world):
    found = {c.user_id: c for c in await purge.candidates(NOW)}
    assert set(found) == {X, P, B, K}
    assert found[X].stage == 1 and not found[X].orphan and found[X].username == PSEUDO_X
    later = {c.user_id: c for c in await purge.candidates(NOW + YEAR + timedelta(days=2))}
    assert set(later) == {X, P, B, K, W}
    await purge.run_once(NOW, apply=True)
    stage2 = {c.user_id: c.stage for c in await purge.candidates(NOW + YEAR + timedelta(days=2))}
    assert stage2[X] == 2 and stage2[K] == 2 and stage2[W] == 1


NAME_COLUMNS = [(t, c) for t, rules in purge_rules.PURGE.items() for c, rule in rules.items() if rule == "name"]


@live
async def test_homonyme_epargne(world):
    """Un autre membre porte le même nom que le compte de X : ses mentions restent (compté, pas effacé)."""
    async def kept() -> dict:
        return {(t, c): await database.fetchval(f'SELECT count(*) FROM "{t}" WHERE "{c}" = $1', HOMO)
                for t, c in NAME_COLUMNS}

    await ins("admin_logs", actor_id=Y, actor_name=PSEUDO_X)
    before = await kept()
    assert all(before.values()), before
    report = await purge.run_once(NOW, apply=True)
    assert await kept() == before
    assert report.homonyms >= 1 and purge.handlers.HOMONYMES not in report.rows
    # Le pseudo propre de X, lui, est bien effacé de ces colonnes (sauf la ligne d'un autre acteur, plus bas).
    for t, c in NAME_COLUMNS:
        expected = 1 if (t, c) == ("admin_logs", "actor_name") else 0
        assert await database.fetchval(f'SELECT count(*) FROM "{t}" WHERE "{c}" = $1', PSEUDO_X) == expected, (t, c)
    # admin_logs : un autre acteur (Y) dont le nom est le pseudo de X : la ligne n'est pas touchée.
    assert await database.fetchval("SELECT count(*) FROM admin_logs WHERE actor_id = $1 AND actor_name = $2",
                                   Y, PSEUDO_X) == 1
    # admin_logs : l'acteur H (id connu) garde son nom.
    assert await database.fetchval("SELECT count(*) FROM admin_logs WHERE actor_id = $1 AND actor_name = $2",
                                   H, HOMO) == 1


@live
async def test_pseudo_discord_identique_a_celui_d_un_autre_epargne(world):
    """Un pseudo d'avant les pseudos uniques peut égaler celui d'un autre membre : celui-ci garde ses mentions,
    l'identifiant en texte reste effacé."""
    await database.execute("UPDATE user_voice_data SET username = $2 WHERE user_id = $1", H, PSEUDO_X)

    async def n(form):
        return {(t, c): await database.fetchval(f'SELECT count(*) FROM "{t}" WHERE "{c}" = $1', form)
                for t, c in NAME_COLUMNS}

    pseudo_before = await n(PSEUDO_X)
    assert all(pseudo_before.values())
    report = await purge.run_once(NOW, apply=True)
    assert await n(PSEUDO_X) == pseudo_before
    assert not any((await n(str(X))).values())
    assert report.homonyms >= 1


@live
async def test_orphelin_date_figee_sur_deux_passages(world):
    """Étape 1 d'un orphelin : une ligne réduite fige sa date ; les passages suivants ne recalculent rien et
    l'étape 2 vient 3 ans après son départ, pas 3 ans après sa plus vieille sanction."""
    left = NOW - 2 * YEAR - timedelta(days=1)
    await ins("user", id=f"u-{ORPHAN}", name="Fantome", discordId=str(ORPHAN), createdAt=OLD, updatedAt=left)
    await ins("session", userId=f"u-{ORPHAN}", createdAt=OLD, updatedAt=left)
    await ins("admin_logs", target_id=ORPHAN, created_at=NOW - 5 * YEAR)   # sanction très ancienne

    first = await purge.run_once(NOW, apply=True)
    assert first.stage1 >= 1
    row = await database.fetchrow("SELECT * FROM user_voice_data WHERE user_id = $1", ORPHAN)
    assert row["is_member"] is False and row["purged_at"] is not None and row["left_at"] == left
    assert await database.fetchval('SELECT count(*) FROM "user" WHERE "discordId" = $1', str(ORPHAN)) == 0

    await purge.run_once(NOW + timedelta(days=1), apply=True)   # lendemain : rien de plus pour lui
    assert await database.fetchval("SELECT count(*) FROM admin_logs WHERE target_id = $1", ORPHAN) == 1
    assert (await database.fetchrow("SELECT left_at FROM user_voice_data WHERE user_id = $1", ORPHAN))["left_at"] == left

    await purge.run_once(NOW + YEAR + timedelta(days=2), apply=True)    # 3 ans + 1 j après son départ
    assert await database.fetchval("SELECT count(*) FROM admin_logs WHERE target_id = $1", ORPHAN) == 0
    assert await database.fetchval("SELECT count(*) FROM user_voice_data WHERE user_id = $1", ORPHAN) == 0


@live
async def test_check_sur_base_reelle_ne_signale_rien(pool):
    from rgpd.__main__ import _findings
    assert await _findings() == []


@live
async def test_bloqueur_ticket(pool):
    now = datetime.now(timezone.utc)
    cases = {
        "ouvert": dict(status="open", channel_deleted_at=None, closed_at=None),
        "v1_ferme_sans_dates": dict(status="closed", channel_deleted_at=None, closed_at=None),
        "ferme_hier_salon_present": dict(status="closed", channel_deleted_at=None, closed_at=now - timedelta(days=1)),
        "ferme_il_y_a_un_mois": dict(status="closed", channel_deleted_at=None, closed_at=now - timedelta(days=30)),
        "ferme_salon_supprime": dict(status="closed", channel_deleted_at=now, closed_at=now),
        "statut_inattendu": dict(status="resolved", channel_deleted_at=None, closed_at=None),
    }
    expected = {"ouvert": True, "v1_ferme_sans_dates": False, "ferme_hier_salon_present": True,
                "ferme_il_y_a_un_mois": False, "ferme_salon_supprime": False, "statut_inattendu": False}
    for index, (name, values) in enumerate(cases.items()):
        owner = 920000000000000000 + index   # un membre par cas
        await ins("tickets", user_id=owner, **values)
        async with database.get_conn() as conn:
            assert ("ticket_ouvert" in await purge.blockers(conn, owner)) == expected[name], name


# Tables dont l'identifiant de membre n'a pas de date d'activité utilisable pour dater un orphelin.
ORPHAN_EXCLUDED = {
    "user_voice_data": "un identifiant avec une ligne user_voice_data n'est jamais un orphelin",
    "user": "traité à part (createdAt, updatedAt et sessions)", "session": "traité avec user",
    "account": "traité avec user",
    "push_state": "sans membre", "bump_reminder_state": "sans membre",
    "media": "uploaded_by a une clé étrangère vers user_voice_data : jamais un orphelin",
}


@live
async def test_sources_des_orphelins_completes(pool):
    """Toute table de PURGE qui porte un identifiant de membre ET une date est une source de date d'orphelin
    (ou figure dans ORPHAN_EXCLUDED avec sa raison) : sinon une activité récente passerait inaperçue."""
    rows = await database.fetch(
        "SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'public'")
    columns: dict[str, dict[str, str]] = {}
    for r in rows:
        columns.setdefault(r["table_name"], {})[r["column_name"]] = r["data_type"]
    covered = {src[0].split()[0] for src in purge._ORPHAN_SOURCES} | {t for t, _ in purge._UNDATED_SOURCES}
    missing = []
    for table, rules in purge_rules.PURGE.items():
        id_columns = [c for c, rule in rules.items()
                      if rule in ("delete", "sanction", "anonymize") or rule.startswith("custom:")
                      and rule not in ("custom:own_retention", "custom:follows_row")]
        has_date = any(t.startswith(("timestamp", "date")) or c == "create_time"
                       for c, t in columns[table].items())
        if id_columns and has_date and table not in covered and table not in ORPHAN_EXCLUDED:
            missing.append(table)
    assert missing == [], missing
    assert covered <= set(purge_rules.PURGE), covered - set(purge_rules.PURGE)


@live
async def test_rapport_et_apercu_sur_base_reelle(world, monkeypatch, capsys):
    from rgpd import __main__ as cli
    monkeypatch.setenv("RGPD_PURGE", "actif")
    # L'aperçu : une ligne par candidat, rien d'effacé (même en mode actif).
    monkeypatch.setattr(database, "init_pool", _noop)
    monkeypatch.setattr(database, "close_pool", _noop)
    assert await cli._purge_apercu() == 0
    out = capsys.readouterr().out
    assert str(X) in out and PSEUDO_X in out and "sauté : ticket_ouvert" in out
    assert await dump() == world.before
    # Le passage réel écrit une ligne sans identifiant.
    await purge_loop.run_and_report(NOW)
    row = await database.fetchrow("SELECT * FROM audit_events WHERE kind = 'rgpd' AND action = 'purge'")
    assert row["source"] == "site" and row["target_id"] is None and row["actor_id"] is None
    details = json.loads(row["details"]) if isinstance(row["details"], str) else row["details"]
    assert set(details) == {"etape1", "etape2", "sautes"} and details["etape1"] >= 2


async def _noop():
    return None
