from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from middleware.auth_middleware import get_current_user, get_optional_user
import database as db
from routes.admin import _log
from labels import FORMER_MEMBER

router = APIRouter(prefix="/comments", tags=["comments"])


class CommentCreate(BaseModel):
    article_id: int
    content: str
    parent_id: Optional[int] = None


# La colonne s'appelle parent_comment_id ; le site lit parent_id et vote_count.
_SELECT = """
    SELECT c.*, c.parent_comment_id AS parent_id, v.username, v.discord_avatar,
           (SELECT COUNT(*) FROM comment_votes cv WHERE cv.comment_id = c.id)::int AS vote_count
    FROM article_comments c
    LEFT JOIN user_voice_data v ON c.user_id = v.user_id
"""


def _comment(row) -> dict:
    """Auteur anonymisé par la purge RGPD (user_id NULL) : « Ancien membre », sans avatar."""
    comment = dict(row)
    if comment["user_id"] is None:
        comment["username"], comment["discord_avatar"] = FORMER_MEMBER, None
    return comment


async def _visible_article(article_id: int, user: Optional[dict]) -> None:
    """Brouillon : commentaires réservés à l'auteur, aux rédacteurs et aux admins (constat M8) ;
    sinon 404, comme l'article lui-même. Vaut pour lire, écrire et voter."""
    article = await db.fetchrow(
        "SELECT author_id, published FROM articles WHERE id = $1", article_id)
    if not article:
        raise HTTPException(404, "Article introuvable")
    if not article['published']:
        allowed = user and (
            str(article['author_id']) == str(user['sub'])
            or user.get('is_redacteur') or user.get('is_admin')
        )
        if not allowed:
            raise HTTPException(404, "Article introuvable")


@router.get("/article/{article_id}")
async def get_comments(article_id: int, user: Optional[dict] = Depends(get_optional_user)):
    await _visible_article(article_id, user)
    rows = await db.fetch(_SELECT + "WHERE c.article_id = $1 ORDER BY c.created_at ASC", article_id)
    return {"comments": [_comment(r) for r in rows]}


@router.post("")
async def create_comment(body: CommentCreate, user: dict = Depends(get_current_user)):
    if not body.content.strip():
        raise HTTPException(400, "Commentaire vide")
    content = body.content.strip()[:2000]
    await _visible_article(body.article_id, user)
    if body.parent_id is not None and not await db.fetchval(
            "SELECT 1 FROM article_comments WHERE id = $1 AND article_id = $2", body.parent_id, body.article_id):
        raise HTTPException(404, "Commentaire introuvable")
    comment_id = await db.fetchval("""
        INSERT INTO article_comments (article_id, user_id, content, parent_comment_id)
        VALUES ($1, $2, $3, $4) RETURNING id
    """, body.article_id, int(user['sub']), content, body.parent_id)
    row = await db.fetchrow(_SELECT + "WHERE c.id = $1", comment_id)
    return _comment(row)


@router.delete("/{comment_id}", status_code=204)
async def delete_comment(comment_id: int, user: dict = Depends(get_current_user)):
    comment = await db.fetchrow("SELECT * FROM article_comments WHERE id=$1", comment_id)
    if not comment:
        raise HTTPException(404, "Commentaire introuvable")
    if str(comment['user_id']) != user['sub'] and not user.get('is_admin'):
        raise HTTPException(403, "Accès interdit")
    await db.execute("DELETE FROM article_comments WHERE id=$1", comment_id)
    if str(comment['user_id']) != user['sub']:
        # Le texte est gardé (choix du propriétaire) : on doit voir ce que le staff a supprimé.
        author = comment['user_id']  # NULL : auteur anonymisé par la purge, aucune cible à nommer
        await _log("comment_delete", int(user['sub']), int(author) if author is not None else None,
                   {"article": comment['article_id'], "texte": comment['content'] or ""})


@router.post("/{comment_id}/vote")
async def vote_comment(comment_id: int, user: dict = Depends(get_current_user)):
    user_id = int(user['sub'])
    article_id = await db.fetchval("SELECT article_id FROM article_comments WHERE id=$1", comment_id)
    if article_id is None:
        raise HTTPException(404, "Commentaire introuvable")
    await _visible_article(article_id, user)
    if await db.fetchval(
            "DELETE FROM comment_votes WHERE comment_id=$1 AND user_id=$2 RETURNING 1", comment_id, user_id):
        return {"voted": False}
    await db.execute(
        "INSERT INTO comment_votes (comment_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        comment_id, user_id)
    return {"voted": True}
