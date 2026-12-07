"""Cas du journal pour le lot 4c (articles, tags, médias, pages, grades, staff, galerie) : une fonction par route."""
import json
import tempfile
from pathlib import Path

from routes import media
from tests.journal_cases_moderation import ACTOR, audit_rows, login as _login, one_row

PERMS = ("articles.write", "articles.publish", "content.edit", "gallery.manage")


def login(client, monkeypatch):
    _login(client, monkeypatch, perms=PERMS)


def article_row(**over):
    return {"id": 5, "author_id": ACTOR, "title": "Bienvenue", "slug": "bienvenue", "content": "texte",
            "cover_image_url": None, "published": False, **over}


# ── Articles ─────────────────────────────────────────────────────────────────

def case_article_create(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("insert into articles", 5)
    fake_db.on("select * from articles where id", article_row())
    assert client.post("/articles", json={"title": "Bienvenue", "content": "texte secret"}).status_code == 201
    row = one_row(fake_db, "article_create", kind="content")
    assert row["details"] == {"titre": "Bienvenue", "statut": "brouillon", "slug": "bienvenue"}
    assert "texte secret" not in json.dumps(audit_rows(fake_db))


def case_article_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    rows = [article_row(), article_row(title="Salut", published=True, content="autre")]
    fake_db.on("select * from articles where id", lambda *a: rows.pop(0))
    body = {"title": "Salut", "published": True, "content": "autre"}
    assert client.put("/articles/5", json=body).status_code == 200
    row = one_row(fake_db, "article_update", kind="content")
    assert row["details"] == {"avant": {"titre": "Bienvenue", "statut": "brouillon"},
                              "après": {"titre": "Salut", "statut": "publié"}, "contenu modifié": True}
    assert "autre" not in json.dumps(row["details"])


def case_article_update_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select * from articles where id", article_row())
    assert client.put("/articles/5", json={"title": "Bienvenue", "content": "texte"}).status_code == 200
    assert audit_rows(fake_db) == []


def case_article_delete(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select * from articles where id", article_row())
    assert client.delete("/articles/5").status_code == 204
    row = one_row(fake_db, "article_delete", kind="content")
    assert row["details"] == {"titre": "Bienvenue", "statut": "brouillon", "slug": "bienvenue"}


# ── Tags ─────────────────────────────────────────────────────────────────────

def case_tag_create(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("insert into tags", 3)
    fake_db.on("select * from tags where id", {"id": 3, "name": "Actu", "slug": "actu", "color": "#3b82f6"})
    assert client.post("/tags", json={"name": "Actu"}).status_code == 201
    row = one_row(fake_db, "tag_create", kind="content")
    assert row["details"] == {"nom": "Actu", "couleur": "#3b82f6"}


def case_tag_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    rows = [{"id": 3, "name": "Actu", "slug": "actu", "color": "#3b82f6"},
            {"id": 3, "name": "News", "slug": "news", "color": "#3b82f6"}]
    fake_db.on("select * from tags where id", lambda *a: rows.pop(0))
    assert client.put("/tags/3", json={"name": "News", "color": "#3b82f6"}).status_code == 200
    row = one_row(fake_db, "tag_update", kind="content")
    assert row["details"] == {"avant": {"nom": "Actu", "slug": "actu"}, "après": {"nom": "News", "slug": "news"}}


def case_tag_update_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select * from tags where id", {"id": 3, "name": "Actu", "slug": "actu", "color": "#3b82f6"})
    assert client.put("/tags/3", json={"name": "Actu"}).status_code == 200
    assert audit_rows(fake_db) == []


def case_tag_delete(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select * from tags where id", {"id": 3, "name": "Actu", "slug": "actu", "color": "#3b82f6"})
    assert client.delete("/tags/3").status_code == 204
    row = one_row(fake_db, "tag_delete", kind="content")
    assert row["details"] == {"nom": "Actu"}


# ── Médias ───────────────────────────────────────────────────────────────────

def case_media_upload(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    monkeypatch.setattr(media, "MEDIA_DIR", Path(tempfile.mkdtemp()))
    data = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    response = client.post("/media/upload", files={"file": ("photo.png", data, "image/png")})
    assert response.status_code == 200, response.text
    row = one_row(fake_db, "media_upload", kind="content")
    assert row["details"] == {"nom": "photo.png", "type": "image/png", "taille": len(data)}


# ── Pages, grades, staff ─────────────────────────────────────────────────────

def case_page_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select title, body_md from site_pages", {"title": "Règlement", "body_md": "ancien"})
    fake_db.on("update site_pages", 1)
    assert client.put("/admin/pages/reglement", json={"title": "Règles", "body_md": "nouveau"}).status_code == 200
    row = one_row(fake_db, "page_update", kind="content")
    assert row["details"] == {"avant": {"titre": "Règlement"}, "après": {"titre": "Règles"}, "contenu modifié": True}
    assert "nouveau" not in json.dumps(row["details"])


def case_page_update_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select title, body_md from site_pages", {"title": "Règlement", "body_md": "texte"})
    fake_db.on("update site_pages", 1)
    assert client.put("/admin/pages/reglement", json={"title": "Règlement", "body_md": "texte"}).status_code == 200
    assert audit_rows(fake_db) == []


def case_grade_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select name, color, level_min from grades", {"name": "Recrue", "color": "#AAAAAA", "level_min": 1})
    fake_db.on("update grades", 1)
    body = {"name": "Novice", "color": "#aaaaaa", "level_min": 1}
    assert client.put("/admin/grades/recrue", json=body).status_code == 200
    row = one_row(fake_db, "grade_update", kind="content")
    assert row["details"] == {"avant": {"nom": "Recrue"}, "après": {"nom": "Novice"}}


def case_grade_update_unchanged(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select name, color, level_min from grades", {"name": "Recrue", "color": "#AAAAAA", "level_min": 1})
    fake_db.on("update grades", 1)
    assert client.put("/admin/grades/recrue", json={"name": "Recrue", "color": "#AAAAAA", "level_min": 1}).status_code == 200
    assert audit_rows(fake_db) == []


def case_staff_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)

    async def fake_staff():
        return [{"id": "31"}], False

    from routes import staff
    monkeypatch.setattr(staff, "_bot_staff", fake_staff)
    fake_db.on("select motto, games from staff_profiles", {"motto": "Ancien", "games": []})
    assert client.put("/admin/staff/31", json={"motto": "Nouveau", "games": []}).status_code == 200
    row = one_row(fake_db, "staff_update", 31, "content")
    assert row["details"] == {"avant": {"phrase": "Ancien"}, "après": {"phrase": "Nouveau"}}


# ── Galerie ──────────────────────────────────────────────────────────────────

def case_gallery_update(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("select caption, hidden from gallery_items", {"caption": "Soirée", "hidden": False})
    fake_db.on("update gallery_items", {"id": 4})
    assert client.patch("/admin/gallery/4", json={"hidden": True}).status_code == 200
    row = one_row(fake_db, "gallery_update", kind="content")
    assert row["details"] == {"avant": {"masqué": False}, "après": {"masqué": True}}


def case_gallery_delete(client, fake_db, monkeypatch):
    login(client, monkeypatch)
    fake_db.on("delete from gallery_items", {"file_name": None, "caption": "Soirée"})
    assert client.delete("/admin/gallery/4").status_code == 204
    row = one_row(fake_db, "gallery_delete", kind="content")
    assert row["details"] == {"titre": "Soirée"}


def both(first, second):
    def run(client, fake_db, monkeypatch):
        first(client, fake_db, monkeypatch)
        fake_db.calls.clear()
        fake_db.rules.clear()
        second(client, fake_db, monkeypatch)
    return run


CASES = {
    ("POST", "/articles"): case_article_create,
    ("PUT", "/articles/{article_id}"): both(case_article_update, case_article_update_unchanged),
    ("DELETE", "/articles/{article_id}"): case_article_delete,
    ("POST", "/media/upload"): case_media_upload,
    ("POST", "/tags"): case_tag_create,
    ("PUT", "/tags/{tag_id}"): both(case_tag_update, case_tag_update_unchanged),
    ("DELETE", "/tags/{tag_id}"): case_tag_delete,
    ("PUT", "/admin/pages/{slug}"): both(case_page_update, case_page_update_unchanged),
    ("PUT", "/admin/grades/{slug}"): both(case_grade_update, case_grade_update_unchanged),
    ("PUT", "/admin/staff/{user_id}"): case_staff_update,
    ("PATCH", "/admin/gallery/{item_id}"): case_gallery_update,
    ("DELETE", "/admin/gallery/{item_id}"): case_gallery_delete,
}
