"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { FIELD, LABEL } from "@/components/admin/form"
import { ApiError, api } from "@/lib/api/client"
import type { TicketConversation as Conversation, TicketMessage } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { formatDate } from "@/lib/format"

const POLL_MS = 5000
const MAX = 1000

/** Fusionne sans doublon, du plus ancien au plus récent (les identifiants Discord croissent avec le temps). */
function merge(current: TicketMessage[], incoming: TicketMessage[]): TicketMessage[] {
  const byId = new Map(current.map(m => [m.id, m]))
  for (const m of incoming) byId.set(m.id, m)
  return [...byId.values()].sort((a, b) => (BigInt(a.id) < BigInt(b.id) ? -1 : BigInt(a.id) > BigInt(b.id) ? 1 : 0))
}

function sendError(e: unknown): string {
  if (!(e instanceof ApiError)) return "Le site ne répond pas : vérifie ta connexion, ton texte est conservé."
  if (e.status === 429) return "Trop de messages d’affilée : attends un instant avant de renvoyer."
  if (e.status === 409) return "Ce ticket vient d’être fermé."
  return e.message
}

/** Discussion d'un ticket : relevé toutes les 5 s tant que l'onglet est visible et le ticket ouvert. */
export function TicketConversation({ ticketId }: { ticketId: number }) {
  const [data, setData] = useState<Conversation["ticket"] | null>(null)
  const [messages, setMessages] = useState<TicketMessage[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [draft, setDraft] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const last = useRef<string | undefined>(undefined)
  const end = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      const res = await api.tickets.messages(ticketId, last.current)
      setData(res.ticket)
      setLoadError(null)
      if (res.messages.length > 0) {
        setMessages(cur => {
          const next = merge(cur, res.messages)
          last.current = next[next.length - 1].id
          return next
        })
      }
    } catch (e) {
      if (e instanceof ApiError && (e.status === 403 || e.status === 404)) {
        setLoadError("Ce ticket est introuvable ou ne t’appartient pas.")
      } else if (last.current === undefined) {
        setLoadError("La discussion est injoignable pour l’instant. Réessaie dans un moment.")
      }
    }
  }, [ticketId])

  useEffect(() => {
    void load()
  }, [load])

  const open = data?.status === "open"
  useEffect(() => {
    if (!open) return
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [open, load])

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" })
  }, [messages.length])

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const content = draft.trim()
    if (!content || busy) return
    setBusy(true)
    setError(null)
    try {
      await api.tickets.send(ticketId, content)
      setDraft("")
      await load()
    } catch (err) {
      setError(sendError(err))
    } finally {
      setBusy(false)
    }
  }

  if (loadError && !data) {
    return (
      <p role="alert" className="m-0 text-sm text-orange">
        {loadError}
      </p>
    )
  }

  return (
    <div className="grid gap-5">
      {data && (
        <h1 className="m-0 text-2xl font-semibold">
          Ticket #{String(data.ticket_number).padStart(4, "0")}
          {data.subject ? <span className="text-muted"> · {data.subject}</span> : null}
        </h1>
      )}
      <ul className="m-0 grid list-none gap-3 p-0" aria-label="Messages du ticket" aria-live="polite">
        {messages.map(m => (
          <li
            key={m.id}
            data-mine={m.mine}
            className={cn(
              "max-w-[85%] rounded-2xl border px-4 py-3",
              m.mine ? "ml-auto border-violet/40 bg-violet/10" : "border-line bg-[rgb(19_22_42/0.92)]",
            )}
          >
            <p className="m-0 mb-1 text-xs text-muted">
              <strong className="text-fg">{m.author_name}</strong> · {formatDate(m.created_at)}
            </p>
            {m.content && <p className="m-0 whitespace-pre-wrap break-words text-sm">{m.content}</p>}
            {m.attachments
              .filter(a => a.url.startsWith("https://"))
              .map(a => (
                <a
                  key={a.url}
                  href={a.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1 block text-sm font-semibold text-cyan hover:underline"
                >
                  {a.image ? "🖼️ " : "📎 "}
                  {a.filename}
                </a>
              ))}
          </li>
        ))}
      </ul>
      <div ref={end} />
      {data && !open && <p className="m-0 text-sm text-muted">Ce ticket est fermé : la discussion est en lecture seule.</p>}
      {open && (
        <form onSubmit={submit} className="grid gap-3">
          <div>
            <label htmlFor="ticket-message" className={LABEL}>
              Ton message
            </label>
            <textarea
              id="ticket-message"
              rows={3}
              maxLength={MAX}
              value={draft}
              onChange={e => setDraft(e.target.value)}
              className={cn(FIELD, "mt-1.5")}
            />
          </div>
          {error && (
            <p role="alert" className="m-0 text-sm text-orange">
              {error}
            </p>
          )}
          <div>
            <Button type="submit" disabled={busy || draft.trim() === ""}>
              Envoyer
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}
