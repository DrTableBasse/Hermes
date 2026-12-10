"use client"

import { useEffect, useState } from "react"
import { Avatar } from "@/components/ui/avatar"
import { api } from "@/lib/api/client"
import type { ArticleComment, Snowflake } from "@/lib/api/types"
import { FORMER_MEMBER, formatDate } from "@/lib/format"

type Props = {
  articleId: number
  /** Membre connecté (`/auth/me`) ; `null` : lecture seule. */
  viewer: { user_id: Snowflake; is_admin: boolean } | null
}

const message = (e: unknown) => (e instanceof Error ? e.message : "Erreur inattendue")

const FIELD =
  "w-full resize-none rounded-xl border border-line bg-white/5 px-4 py-3 text-sm text-fg placeholder:text-muted focus:border-violet/60 focus:outline-none"
const SEND = "rounded-lg bg-violet-deep px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"

/** Commentaire de premier niveau sous lequel `c` s'affiche. Un seul niveau de réponses à l'écran. */
function rootOf(c: ArticleComment, byId: Map<number, ArticleComment>): ArticleComment {
  const parent = c.parent_id === null ? undefined : byId.get(c.parent_id)
  return parent ? rootOf(parent, byId) : c
}

/** Commentaires d'un article : lecture publique ; écriture, réponse, vote et suppression pour les membres connectés. */
export function ArticleComments({ articleId, viewer }: Props) {
  const [comments, setComments] = useState<ArticleComment[]>([])
  const [loaded, setLoaded] = useState(false)
  const [failed, setFailed] = useState(false)
  const [content, setContent] = useState("")
  const [sending, setSending] = useState(false)
  const [error, setError] = useState("")
  const [replyTo, setReplyTo] = useState<number | null>(null)
  const [reply, setReply] = useState("")
  const [replyError, setReplyError] = useState("")

  useEffect(() => {
    let alive = true
    api.comments
      .list(articleId)
      .then(r => alive && setComments(r.comments))
      .catch(() => alive && setFailed(true))
      .finally(() => alive && setLoaded(true))
    return () => {
      alive = false
    }
  }, [articleId])

  async function publish(text: string, parentId: number | undefined, done: () => void) {
    if (!text.trim() || sending) return
    // L'échec d'une réponse s'affiche sous son formulaire, pas en haut d'un long fil.
    const fail = parentId === undefined ? setError : setReplyError
    setSending(true)
    fail("")
    try {
      const data = { article_id: articleId, content: text.trim() }
      const comment = await api.comments.create(parentId === undefined ? data : { ...data, parent_id: parentId })
      setComments(prev => [...prev, comment])
      done()
    } catch (err) {
      fail(message(err))
    } finally {
      setSending(false)
    }
  }

  function submit(e: React.FormEvent) {
    e.preventDefault()
    void publish(content, undefined, () => setContent(""))
  }

  function toggleReply(id: number) {
    setReplyTo(open => (open === id ? null : id))
    setReply("")
    setReplyError("")
  }

  async function remove(id: number) {
    setError("")
    try {
      await api.comments.delete(id)
      // Comme en base : les réponses restent et remontent au premier niveau.
      setComments(prev => prev.filter(c => c.id !== id).map(c => (c.parent_id === id ? { ...c, parent_id: null } : c)))
    } catch (err) {
      setError(message(err))
    }
  }

  async function vote(id: number) {
    setError("")
    try {
      // web-api bascule le vote : `voted` dit dans quel sens le compteur a bougé.
      const { voted } = await api.comments.vote(id)
      setComments(prev => prev.map(c => (c.id === id ? { ...c, vote_count: c.vote_count + (voted ? 1 : -1) } : c)))
    } catch (err) {
      setError(message(err))
    }
  }

  const byId = new Map(comments.map(c => [c.id, c]))
  const roots = comments.filter(c => rootOf(c, byId) === c)

  function item(c: ArticleComment, replies: ArticleComment[] = []) {
    const name = c.username || FORMER_MEMBER
    const mine = viewer && c.user_id !== null && String(viewer.user_id) === String(c.user_id)
    return (
      <li key={c.id} className="flex gap-3">
        <Avatar name={name} src={c.discord_avatar} size={32} />
        <div className="min-w-0 flex-1">
          <div className="mb-1 flex items-center gap-2">
            <span className="text-sm font-medium">{name}</span>
            <span className="text-xs text-muted">{formatDate(c.created_at)}</span>
          </div>
          <p className="text-sm whitespace-pre-wrap text-msg [overflow-wrap:anywhere]">{c.content}</p>
          <div className="mt-2 flex items-center gap-3">
            {viewer ? (
              <button
                type="button"
                onClick={() => vote(c.id)}
                aria-label={`Voter pour le commentaire de ${name}`}
                className="text-xs text-muted hover:text-cyan"
              >
                👍 {c.vote_count}
              </button>
            ) : (
              <span className="text-xs text-muted">👍 {c.vote_count}</span>
            )}
            {viewer && (
              <button
                type="button"
                onClick={() => toggleReply(c.id)}
                aria-expanded={replyTo === c.id}
                aria-label={`Répondre à ${name}`}
                className="text-xs text-muted hover:text-cyan"
              >
                Répondre
              </button>
            )}
            {(mine || viewer?.is_admin) && (
              <button type="button" onClick={() => remove(c.id)} className="text-xs text-muted hover:text-[#FF8F8F]">
                Supprimer
              </button>
            )}
          </div>
          {replyTo === c.id && (
            <form
              onSubmit={e => {
                e.preventDefault()
                void publish(reply, rootOf(c, byId).id, () => setReplyTo(null))
              }}
              className="mt-3"
            >
              <textarea
                value={reply}
                onChange={e => setReply(e.target.value)}
                aria-label={`Ta réponse à ${name}`}
                placeholder="Écrire une réponse…"
                rows={2}
                maxLength={2000}
                autoFocus
                className={FIELD}
              />
              {replyError && (
                <p role="alert" className="mt-2 text-sm text-[#FF8F8F]">
                  {replyError}
                </p>
              )}
              <div className="mt-2 flex justify-end gap-3">
                <button type="button" onClick={() => setReplyTo(null)} className="text-sm text-muted hover:text-fg">
                  Annuler
                </button>
                <button type="submit" disabled={sending || !reply.trim()} className={SEND}>
                  {sending ? "Envoi…" : "Envoyer la réponse"}
                </button>
              </div>
            </form>
          )}
          {replies.length > 0 && <ul className="mt-4 space-y-4 border-l border-line pl-4">{replies.map(r => item(r))}</ul>}
        </div>
      </li>
    )
  }

  return (
    <section aria-labelledby="comments-title" className="mt-12 border-t border-line pt-8">
      <h2 id="comments-title" className="mb-6 font-display text-xl font-bold">
        {loaded && !failed ? `Commentaires (${comments.length})` : "Commentaires"}
      </h2>

      {viewer && (
        <form onSubmit={submit} className="mb-8">
          <textarea
            value={content}
            onChange={e => setContent(e.target.value)}
            placeholder="Écrire un commentaire…"
            aria-label="Écrire un commentaire"
            rows={3}
            maxLength={2000}
            className={FIELD}
          />
          <div className="mt-2 flex justify-end">
            <button
              type="submit"
              disabled={sending || !content.trim()}
              className={SEND}
            >
              {sending ? "Envoi…" : "Commenter"}
            </button>
          </div>
        </form>
      )}
      {error && (
        <p role="alert" className="mb-4 text-sm text-[#FF8F8F]">
          {error}
        </p>
      )}

      {failed && (
        <p role="status" className="text-sm text-muted">
          Commentaires indisponibles pour l’instant.
        </p>
      )}
      {loaded && !failed && comments.length === 0 && <p className="text-sm text-muted">Aucun commentaire pour l’instant.</p>}
      <ul className="space-y-5">
        {roots.map(root => item(root, comments.filter(c => c !== root && rootOf(c, byId) === root)))}
      </ul>
    </section>
  )
}
