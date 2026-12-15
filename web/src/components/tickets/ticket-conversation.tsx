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
const IMAGE_MAX = 5 * 1024 * 1024
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"]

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

/** « Fermer le ticket » avec confirmation dans la page (jamais de boîte du navigateur). */
function CloseTicket({ ticketId, onClosed }: { ticketId: number; onClosed: () => void }) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function close() {
    setBusy(true)
    setError(null)
    try {
      await api.tickets.close(ticketId)
      onClosed()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Le site ne répond pas : vérifie ta connexion.")
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-3">
      {confirming ? (
        <>
          <p className="m-0 text-sm">Fermer ce ticket ? La discussion passera en lecture seule, sans retour possible.</p>
          <div className="flex flex-wrap gap-3">
            <Button type="button" size="sm" disabled={busy} onClick={close}>
              Confirmer la fermeture
            </Button>
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>
              Annuler
            </Button>
          </div>
        </>
      ) : (
        <div>
          <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(true)}>
            Fermer le ticket
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
    </div>
  )
}

/** Discussion d'un ticket : relevé toutes les 5 s tant que l'onglet est visible et le ticket ouvert. */
export function TicketConversation({ ticketId }: { ticketId: number }) {
  const [data, setData] = useState<Conversation["ticket"] | null>(null)
  const [messages, setMessages] = useState<TicketMessage[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [draft, setDraft] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [pickerKey, setPickerKey] = useState(0)
  const [closed, setClosed] = useState(false)
  const [denied, setDenied] = useState(false)
  const last = useRef<string | undefined>(undefined)
  const end = useRef<HTMLDivElement>(null)
  // Fermé ici : une lecture partie avant que le bot ait noté la fermeture ne doit pas le rouvrir à l'écran.
  const closedHere = useRef(false)

  const load = useCallback(async () => {
    try {
      const res = await api.tickets.messages(ticketId, last.current)
      setData(closedHere.current ? { ...res.ticket, status: "closed", awaiting: null } : res.ticket)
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
        setDenied(true)
        setLoadError("Ce ticket est introuvable ou ne t’appartient pas.")
      } else if (last.current === undefined) {
        setLoadError(
          e instanceof ApiError && e.status >= 500 ? e.message : "La discussion est injoignable pour l’instant. Réessaie dans un moment.",
        )
      }
    }
  }, [ticketId])

  useEffect(() => {
    closedHere.current = false // autre ticket : rien n'a été fermé ici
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

  function pick(chosen: File | undefined) {
    setError(null)
    if (!chosen) return setFile(null)
    if (!IMAGE_TYPES.includes(chosen.type)) {
      setError("Seules les images PNG, JPEG, GIF ou WebP sont acceptées.")
      setPickerKey(k => k + 1)
      return setFile(null)
    }
    if (chosen.size > IMAGE_MAX) {
      setError("Image trop lourde : 5 Mo au plus.")
      setPickerKey(k => k + 1)
      return setFile(null)
    }
    setFile(chosen)
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const content = draft.trim()
    if ((!content && !file) || busy) return
    setBusy(true)
    setError(null)
    try {
      if (file) await api.tickets.sendImage(ticketId, file, content)
      else await api.tickets.send(ticketId, content)
      setDraft("")
      setFile(null)
      setPickerKey(k => k + 1)
      await load()
    } catch (err) {
      setError(sendError(err))
    } finally {
      setBusy(false)
    }
  }

  function onClosed() {
    closedHere.current = true
    setClosed(true)
    setData(d => d && { ...d, status: "closed", awaiting: null })
    void load()
  }

  if (loadError && !data) {
    if (closed) {
      return (
        <p role="status" className="m-0 text-sm text-muted">
          Ticket fermé.
        </p>
      )
    }
    // Salon supprimé à la main : la discussion ne charge plus, mais le ticket doit pouvoir se fermer.
    return (
      <div className="grid gap-5">
        <p role="alert" className="m-0 text-sm text-orange">
          {loadError}
        </p>
        {!denied && <CloseTicket ticketId={ticketId} onClosed={onClosed} />}
      </div>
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
                  {a.image ? (
                    // eslint-disable-next-line @next/next/no-img-element -- image du CDN Discord, aperçu de discussion
                    <img src={a.url} alt={a.filename} loading="lazy" referrerPolicy="no-referrer" className="max-h-64 max-w-full rounded-lg" />
                  ) : (
                    <>📎 {a.filename}</>
                  )}
                </a>
              ))}
          </li>
        ))}
      </ul>
      <div ref={end} />
      {open && data?.awaiting && (
        <p role="status" className="m-0 text-sm text-muted">
          {data.awaiting === "staff"
            ? "⏳ En attente d’une réponse du staff."
            : "💬 Le staff a répondu : à toi de jouer."}
        </p>
      )}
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
          <div className="flex flex-wrap items-center gap-3">
            <label htmlFor="ticket-image" className="text-sm font-semibold text-cyan">
              Joindre une image
            </label>
            <input
              key={pickerKey}
              id="ticket-image"
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp"
              onChange={e => pick(e.target.files?.[0])}
              className="max-w-full min-w-0 text-sm"
            />
            {file && <span className="text-sm break-all text-muted">{file.name}</span>}
          </div>
          {error && (
            <p role="alert" className="m-0 text-sm text-orange">
              {error}
            </p>
          )}
          <div>
            <Button type="submit" disabled={busy || (draft.trim() === "" && !file)}>
              Envoyer
            </Button>
          </div>
        </form>
      )}
      {open && <CloseTicket ticketId={ticketId} onClosed={onClosed} />}
    </div>
  )
}
