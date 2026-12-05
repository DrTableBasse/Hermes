"use client"

import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { ShopEvent } from "@/lib/api/types"
import { formatNumber } from "@/lib/format"

const closing = (iso: string) =>
  new Date(iso).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short", timeZone: "Europe/Paris" })

const coins = (n: number) => `${formatNumber(n)} pièce${n > 1 ? "s" : ""}`

function EventCard({ event, onDone, onBalance, onStaked }: {
  event: ShopEvent; onDone: () => Promise<void>; onBalance: (balance: number) => void; onStaked: (event: ShopEvent | null) => void
}) {
  const router = useRouter()
  const raffle = event.kind === "raffle"
  const left = event.max_per_user - (event.mine?.qty ?? 0)
  const [picked, setChoice] = useState(0)
  // Un choix déjà misé (ici ou sur Discord) l’emporte sur la sélection locale.
  const choice = event.mine?.choice ?? picked
  const [qty, setQty] = useState("1")
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const count = Number(qty)
  const valid = Number.isInteger(count) && count >= 1 && count <= left
  const cost = raffle ? count * event.ticket_price : count

  async function stake() {
    setBusy(true)
    setMessage(null)
    onStaked(null)
    try {
      onBalance((await api.shop.stake(event.id, raffle ? 0 : choice, count)).balance)
      setMessage({ ok: true, text: "C’est noté." })
      onStaked(event)
      router.refresh()
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : "Participation impossible." })
    } finally {
      // Aussi après un refus : l'événement a pu fermer, ou la mise passer malgré l'erreur.
      await onDone()
      setBusy(false)
      setAsking(false)
    }
  }

  return (
    <li className="grid gap-2 border-t border-white/10 pt-4 first:border-0 first:pt-0">
      <h3 className="m-0 text-base font-semibold break-words">{raffle ? "🎟️" : "🎲"} {event.title}</h3>
      <p className="m-0 text-sm text-muted">
        {raffle
          ? `Lot : ${event.prize ?? `le pot (${coins(event.pot)})`} · billet ${coins(event.ticket_price)} · ${formatNumber(event.totals[0] ?? 0)} vendus`
          : `Pot : ${coins(event.pot)}`}
        {` · clôture le ${closing(event.closes_at)}`}
        {raffle && event.prize ? " · les pièces des billets sont retirées du jeu" : ""}
      </p>
      {event.mine && (
        <p className="m-0 text-sm text-cyan">
          {raffle ? `Tes billets : ${event.mine.qty}` : `Ta mise : ${coins(event.mine.qty)} sur ${event.options[event.mine.choice]}`}
        </p>
      )}
      {!raffle && (
        <fieldset className="m-0 flex flex-wrap gap-x-4 gap-y-1 border-0 p-0 text-sm">
          <legend className="sr-only">Choix pour {event.title}</legend>
          {event.options.map((option, i) => (
            <label key={i} className="flex items-center gap-1.5">
              <input type="radio" name={`choice-${event.id}`} checked={choice === i}
                disabled={busy || event.creator || (event.mine !== null && event.mine.choice !== i)}
                onChange={() => { setChoice(i); setAsking(false) }} />
              <span className="break-words">{option} ({formatNumber(event.totals[i] ?? 0)})</span>
            </label>
          ))}
        </fieldset>
      )}
      {event.creator ? (
        <p className="m-0 text-sm text-muted">Tu as créé ce pari : tu ne peux pas y miser.</p>
      ) : left <= 0 ? (
        <p className="m-0 text-sm text-muted">Tu as atteint le maximum.</p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <input type="number" min={1} max={left} value={qty} disabled={busy}
            aria-label={`${raffle ? "Billets" : "Mise"} pour ${event.title}`}
            onChange={e => { setQty(e.target.value); setAsking(false) }}
            className="w-20 rounded-md border border-white/15 bg-transparent px-2 py-1.5" />
          {asking && valid ? (
            <>
              <Button variant="ghost" disabled={busy} onClick={() => setAsking(false)}>Annuler</Button>
              <Button disabled={busy} onClick={stake}>
                Confirmer ({coins(cost)}{raffle ? "" : ` sur ${event.options[choice]}`})
              </Button>
            </>
          ) : (
            <Button disabled={!valid} onClick={() => setAsking(true)} aria-label={`Participer à ${event.title}`}>
              Participer
            </Button>
          )}
          <span className="text-xs text-muted">{left} au plus</span>
        </div>
      )}
      {message && (
        <p role={message.ok ? "status" : "alert"} className={message.ok ? "m-0 text-sm text-green" : "m-0 text-sm text-orange"}>
          {message.text}
        </p>
      )}
    </li>
  )
}

/** Tombolas et paris ouverts. Rien s'il n'y en a pas, ou si le bot ne répond pas. */
export function EventsPanel({ onBalance }: { onBalance: (balance: number) => void }) {
  const [events, setEvents] = useState<ShopEvent[]>([])
  const [staked, setStaked] = useState<ShopEvent | null>(null)
  const load = useCallback(async () => {
    try {
      setEvents((await api.shop.events()).events)
    } catch {
      // La boutique reste utilisable sans cette section.
    }
  }, [])

  useEffect(() => {
    let alive = true
    api.shop.events().then(r => { if (alive) setEvents(r.events) }, () => {})
    return () => { alive = false }
  }, [])

  // La carte disparaît (fermeture juste après la mise) : la confirmation reste, avec le nom.
  const gone = staked !== null && !events.some(e => e.id === staked.id)
  const notice = gone && <p role="status" className="m-0 text-sm text-green">C’est noté pour « {staked.title} », qui n’est plus affiché ici.</p>
  if (events.length === 0) return notice || null
  return (
    <Panel>
      <h2 className="m-0 mb-4 text-lg font-semibold">Tombolas et paris</h2>
      {notice}
      <ul className="m-0 grid list-none gap-4 p-0">
        {events.map(event => <EventCard key={event.id} event={event} onDone={load} onBalance={onBalance} onStaked={setStaked} />)}
      </ul>
    </Panel>
  )
}
