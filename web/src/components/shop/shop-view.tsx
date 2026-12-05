"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { EventsPanel } from "@/components/shop/events-panel"
import { VoiceRoomPanel } from "@/components/shop/voice-room-panel"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { ShopOverview, VoiceRental } from "@/lib/api/types"
import { formatDate, formatNumber } from "@/lib/format"

const STATUS = { active: "Actif", expired: "Terminé", used: "Utilisé", refunded: "Remboursé" } as const

/** Solde, articles en vente et mouvements du membre. L'achat demande une confirmation. */
export function ShopView({ data, rental = null }: { data: ShopOverview; rental?: VoiceRental | null }) {
  const router = useRouter()
  const [balance, setBalance] = useState(data.balance)
  const [asking, setAsking] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const owned = new Set(data.purchases.filter(p => p.status === "active").map(p => p.item_id))

  async function buy(id: number) {
    setBusy(true)
    setMessage(null)
    try {
      setBalance((await api.shop.buy(id)).balance)
      setMessage({ ok: true, text: "Achat effectué." })
      router.refresh()
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : "Achat impossible." })
    } finally {
      setBusy(false)
      setAsking(null)
    }
  }

  return (
    <div className="mt-8 grid grid-cols-[minmax(0,1fr)] gap-8">
      <Panel className="flex flex-wrap items-baseline justify-between gap-3">
        <p className="m-0 font-display text-3xl font-semibold tabular-nums" data-testid="balance">
          🪙 {data.infinite ? "-1 WafiPièces (= ∞)" : `${formatNumber(balance)} WafiPièces`}
        </p>
        <p className="m-0 text-sm text-muted">
          Surtout avec les quêtes et /bump, un peu en vocal et en parlant. Hors quêtes : {data.daily_cap} par jour au plus.
        </p>
      </Panel>

      {message && (
        <p role={message.ok ? "status" : "alert"} className={message.ok ? "m-0 text-green" : "m-0 text-orange"}>
          {message.text}
        </p>
      )}

      <VoiceRoomPanel rental={rental} onBalance={setBalance} />

      <EventsPanel onBalance={setBalance} />

      {data.items.length === 0 ? (
        <Panel className="text-muted">La boutique est vide pour l’instant.</Panel>
      ) : (
        <ul className="m-0 grid list-none gap-4 p-0 sm:grid-cols-2 lg:grid-cols-3">
          {data.items.map(item => {
            const room = item.kind === "voice_room"
            const has = room ? rental !== null : owned.has(item.id)
            const short = data.infinite ? 0 : item.price - balance
            return (
              <li key={item.id}>
                <Panel className="grid h-full content-between gap-3 p-5">
                  <div>
                    <h2 className="m-0 text-lg font-semibold break-words">{item.name}</h2>
                    {item.description && <p className="mt-1 mb-0 text-sm text-muted">{item.description}</p>}
                    <p className="mt-2 mb-0 text-sm font-semibold text-cyan">
                      {formatNumber(item.price)} pièces{item.duration_days ? ` · ${item.duration_days} jour${item.duration_days > 1 ? "s" : ""}` : ""}
                    </p>
                  </div>
                  <div className="grid gap-1.5">
                    {asking === item.id ? (
                      <div className="flex flex-wrap gap-2">
                        <Button disabled={busy} onClick={() => buy(item.id)}
                          aria-label={`Confirmer ${item.name}, ${item.price} pièces`}>
                          Confirmer
                        </Button>
                        <Button variant="ghost" disabled={busy} onClick={() => setAsking(null)}>
                          Annuler
                        </Button>
                      </div>
                    ) : (
                      <Button disabled={has || short > 0} onClick={() => setAsking(item.id)}
                        aria-label={`${room ? "Louer" : "Acheter"} ${item.name}`}>
                        {has ? "Déjà à toi" : room ? "Louer une semaine" : "Acheter"}
                      </Button>
                    )}
                    {!has && short > 0 && <p className="m-0 text-xs text-muted">Il te manque {formatNumber(short)} pièces.</p>}
                  </div>
                </Panel>
              </li>
            )
          })}
        </ul>
      )}

      {data.purchases.length > 0 && (
        <Panel>
          <h2 className="m-0 text-lg font-semibold">Tes achats</h2>
          <ul className="m-0 mt-3 grid list-none gap-2 p-0 text-sm">
            {data.purchases.map(p => (
              <li key={p.id} className="flex flex-wrap justify-between gap-2">
                <span className="break-words">{p.name}</span>
                <span className="text-muted">
                  {STATUS[p.status]}
                  {p.status === "active" && p.expires_at ? ` jusqu’au ${formatDate(p.expires_at)}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {data.history.length > 0 && (
        <Panel>
          <h2 className="m-0 text-lg font-semibold">Derniers mouvements</h2>
          <ul className="m-0 mt-3 grid list-none gap-2 p-0 text-sm">
            {data.history.map(h => (
              <li key={h.id} className="flex justify-between gap-3">
                <span className="min-w-0 break-words text-muted">{h.reason}</span>
                <span className={`shrink-0 font-semibold tabular-nums ${h.delta > 0 ? "text-green" : "text-orange"}`}>
                  {h.delta > 0 ? "+" : ""}
                  {formatNumber(h.delta)}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  )
}
