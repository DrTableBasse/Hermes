"""Auteur anonymisé par la purge RGPD (colonne à NULL) : les lecteurs affichent « Ancien membre »."""
from datetime import datetime, timezone

import pytest

from labels import FORMER_MEMBER
from middleware import auth_middleware

NOW = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _fresh():
    from limiter import limiter
    limiter.reset()


def _joins(fake_db, table):
    return [sql for _, sql, _ in fake_db.calls if table in sql]


# ── Avertissements : moderator_id NULL ───────────────────────────────────────

def test_avertissements_modérateur_anonymisé(session_with, fake_db):
    client = session_with({"moderation.view"})
    fake_db.on("FROM warn w", [{"id": 1, "user_id": 7, "reason": "r", "create_time": 5, "moderator_id": None,
                                "username": "u", "nickname": None, "discord_avatar": None,
                                "moderator_username": None}])
    warn = client.get("/admin/warns").json()["warns"][0]
    assert warn["moderator_id"] is None and warn["moderator_username"] == FORMER_MEMBER


def test_avertissements_d_un_membre_modérateur_anonymisé(session_with, fake_db):
    client = session_with({"moderation.view"})
    fake_db.on("FROM warn w", [{"id": 1, "user_id": 7, "reason": "r", "create_time": 5, "moderator_id": None,
                                "moderator_username": None}])
    warn = client.get("/admin/warns/7").json()["warns"][0]
    assert warn["moderator_id"] is None and warn["moderator_username"] == FORMER_MEMBER


def test_avertissement_modérateur_connu_inchangé(session_with, fake_db):
    client = session_with({"moderation.view"})
    fake_db.on("FROM warn w", [{"id": 1, "user_id": 7, "reason": "r", "create_time": 5, "moderator_id": 3,
                                "username": "u", "nickname": None, "discord_avatar": None,
                                "moderator_username": "Modo"}])
    warn = client.get("/admin/warns").json()["warns"][0]
    assert warn["moderator_id"] == "3" and warn["moderator_username"] == "Modo"


# ── Articles : author_id NULL ────────────────────────────────────────────────

ARTICLE = {"id": 9, "author_id": None, "published": True, "title": "t", "slug": "t", "content": "c",
           "cover_image_url": None, "created_at": NOW, "updated_at": NOW}


def test_article_sans_auteur_affiche_ancien_membre(client, fake_db):
    fake_db.on("FROM articles WHERE slug", ARTICLE)
    body = client.get("/articles/t").json()
    assert body["author"]["username"] == FORMER_MEMBER and body["author"]["discord_avatar"] is None


def test_liste_d_articles_sans_auteur(client, fake_db):
    fake_db.on("COUNT(*) FROM articles", 1)
    fake_db.on("FROM articles a", [ARTICLE])
    body = client.get("/articles").json()
    assert body["articles"][0]["author"]["username"] == FORMER_MEMBER
    # Aucun NULL n'est envoyé dans la recherche des auteurs.
    authors = [c for c in fake_db.calls if "FROM user_voice_data" in c[1]]
    assert all(None not in a[2][0] for a in authors)


@pytest.fixture
def as_user(client, monkeypatch):
    def _as(sub, *, is_admin=False, redacteur=True):
        async def fake_session(token):
            return {"sub": sub, "is_admin": is_admin, "is_redacteur": redacteur,
                    "permissions": frozenset({"articles.write", "articles.publish"} if redacteur else ())}

        monkeypatch.setattr(auth_middleware, "_fetch_session", fake_session)
        client.cookies.set("better-auth.session_token", "tok")
    return _as


def test_article_sans_auteur_refuse_un_redacteur_mais_pas_un_admin(client, fake_db, as_user):
    fake_db.on("FROM articles WHERE id", {**ARTICLE, "published": False})
    as_user("5")
    assert client.put("/articles/9", json={"title": "u"}).status_code == 403
    assert client.delete("/articles/9").status_code == 403
    as_user("1", is_admin=True)
    assert client.delete("/articles/9").status_code == 204


def test_brouillon_sans_auteur_cache_au_public(client, fake_db):
    fake_db.on("FROM articles WHERE slug", {**ARTICLE, "published": False})
    assert client.get("/articles/t").status_code == 404


# ── Commentaires : user_id NULL ──────────────────────────────────────────────

COMMENT = {"id": 1, "article_id": 9, "user_id": None, "content": "x", "vote_count": 0, "created_at": NOW,
           "username": None, "discord_avatar": None}


def test_commentaire_anonymisé_affiche_ancien_membre(client, fake_db):
    fake_db.on("SELECT author_id, published FROM articles", {"author_id": 5, "published": True})
    fake_db.on("FROM article_comments c", [COMMENT])
    comment = client.get("/comments/article/9").json()["comments"][0]
    assert comment["username"] == FORMER_MEMBER and comment["user_id"] is None
    assert all("LEFT JOIN" in sql for sql in _joins(fake_db, "article_comments c"))


def test_commentaire_anonymisé_supprimé_par_le_staff(admin_session, fake_db):
    fake_db.on("SELECT * FROM article_comments", COMMENT)
    assert admin_session.delete("/comments/1").status_code == 204
    assert any(c[0] == "execute" and "DELETE FROM article_comments" in c[1] for c in fake_db.calls)
    # Règle des routes de gestion : la ligne d'audit existe, sans cible (auteur anonymisé), texte gardé.
    from tests.test_journal_staff_on_member import audit
    rows = audit(fake_db)
    assert len(rows) == 1
    assert (rows[0]["action"], rows[0]["kind"], rows[0]["actor_id"], rows[0]["target_id"]) ==         ("comment_delete", "content", 1, None)
    assert rows[0]["details"] == {"article": COMMENT["article_id"], "texte": COMMENT["content"]}


def test_commentaire_anonymisé_refusé_à_un_membre(member_session, fake_db):
    fake_db.on("SELECT * FROM article_comments", COMMENT)
    assert member_session.delete("/comments/1").status_code == 403
    assert not any(c[0] == "execute" and "DELETE" in c[1] for c in fake_db.calls)


# ── Événements : organizer_id NULL ───────────────────────────────────────────

EVENT = {"id": 3, "guild_id": 1, "title": "S", "description": "", "game_key": None, "game_name": None,
         "starts_at": NOW, "ends_at": NOW, "capacity": None, "organizer_id": None, "organizer_name": None,
         "status": "done", "voice_channel_id": None, "report": None, "yes_count": 0, "maybe_count": 0,
         "my_answer": None}


def test_evenement_organisateur_anonymisé(member_session, fake_db):
    fake_db.on("FROM community_events e", [EVENT])
    event = member_session.get("/community-events").json()["past"][0]
    assert event["organizer_name"] == FORMER_MEMBER and event["is_mine"] is False


def test_evenement_organisateur_anonymisé_reste_masqué_sans_connexion(client, fake_db):
    fake_db.on("FROM community_events e", [EVENT])
    assert client.get("/community-events").json()["past"][0]["organizer_name"] is None


def test_evenement_sans_organisateur_refusé_à_un_membre(member_session, fake_db):
    fake_db.on("SELECT organizer_id", {"organizer_id": None})
    assert member_session.post("/community-events/3/cancel").status_code == 403
