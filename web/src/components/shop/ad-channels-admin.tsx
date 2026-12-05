"use client"

import { useEffect, useState } from "react"
import { FIELD, LABEL } from "@/components/admin/form"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"

const text = (e: unknown) => (e instanceof Error ? e.message : "Action impossible.")

/** Salons des publicités, pris en compte aussitôt par le bot. */
export function AdChannelsAdmin() {
  const [channel, setChannel] = useState("")
  const [review, setReview] = useState("")
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    api.shop.adChannels().then(
      found => {
        if (!alive) return
        setChannel(found.channel_id ?? "")
        setReview(found.review_channel_id ?? "")
        setLoaded(true)
      },
      e => { if (alive) setMessage({ ok: false, text: text(e) }) })
    return () => { alive = false }
  }, [])

  async function save() {
    setBusy(true)
    setMessage(null)
    try {
      await api.shop.setAdChannels({ channel_id: channel.trim() || null, review_channel_id: review.trim() || null })
      setMessage({ ok: true, text: channel.trim() && review.trim() ? "Publicités ouvertes." : "Enregistré : publicités fermées." })
    } catch (e) {
      setMessage({ ok: false, text: text(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <h2 className="m-0 text-lg font-semibold">Publicités</h2>
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); void save() }}>
        <label className={LABEL}>
          Salon de publication (identifiant)
          <input className={FIELD} inputMode="numeric" pattern="[1-9]\d{0,18}" value={channel} onChange={e => setChannel(e.target.value)} />
        </label>
        <label className={LABEL}>
          Salon de validation, réservé au staff (identifiant)
          <input className={FIELD} inputMode="numeric" pattern="[1-9]\d{0,18}" value={review} onChange={e => setReview(e.target.value)} />
        </label>
        <p className="m-0 text-sm text-muted sm:col-span-2">Un champ vide ferme les publicités.</p>
        <div><Button type="submit" disabled={!loaded || busy}>Enregistrer les salons</Button></div>
      </form>
      {message && (
        <p role={message.ok ? "status" : "alert"} className={message.ok ? "m-0 text-green" : "m-0 text-orange"}>{message.text}</p>
      )}
    </Panel>
  )
}
