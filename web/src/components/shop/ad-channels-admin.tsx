"use client"

import { useEffect, useState } from "react"
import { CheckButton } from "@/components/admin/check-button"
import { TestButton } from "@/components/admin/test-button"
import { FIELD } from "@/components/admin/form"
import { FlatSection, SettingRow } from "@/components/admin/setting-row"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"

const text = (e: unknown) => (e instanceof Error ? e.message : "Action impossible.")

/** Salon de publication, pris en compte aussitôt par le bot. Les demandes se valident en ticket. */
export function AdChannelsAdmin() {
  const [channel, setChannel] = useState("")
  const [loaded, setLoaded] = useState(false)
  const [saved, setSaved] = useState("")
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    api.shop.adChannels().then(
      found => {
        if (!alive) return
        setChannel(found.channel_id ?? "")
        setSaved(found.channel_id ?? "")
        setLoaded(true)
      },
      e => { if (alive) setMessage({ ok: false, text: text(e) }) })
    return () => { alive = false }
  }, [])

  async function save() {
    setBusy(true)
    setMessage(null)
    try {
      await api.shop.setAdChannels({ channel_id: channel.trim() || null })
      setSaved(channel.trim())
      setMessage({ ok: true, text: channel.trim() ? "Publicités ouvertes." : "Enregistré : publicités fermées." })
    } catch (e) {
      setMessage({ ok: false, text: text(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <FlatSection className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <h2 className="m-0 text-lg font-semibold">Publicités</h2>
      <form className="grid gap-4" onSubmit={e => { e.preventDefault(); void save() }}>
        <SettingRow
          label="Salon de publication (identifiant)"
          htmlFor="ads-channel"
          below={
            loaded && (
              <div className="grid gap-1">
                <CheckButton key={saved} target="ads:channel" name="Salon de publication" disabled={channel.trim() !== saved} />
                <TestButton target="ad" name="Publicité" />
              </div>
            )
          }
        >
          <input id="ads-channel" className={`${FIELD} w-full sm:w-72`} inputMode="numeric" pattern="[1-9]\d{0,18}" value={channel} onChange={e => setChannel(e.target.value)} />
        </SettingRow>
        <p className="m-0 text-sm text-muted">Chaque demande ouvre un ticket où le staff tranche. Un champ vide ferme les publicités.</p>
        <div><Button type="submit" disabled={!loaded || busy}>Enregistrer le salon</Button></div>
      </form>
      {message && (
        <p role={message.ok ? "status" : "alert"} className={message.ok ? "m-0 text-green" : "m-0 text-orange"}>{message.text}</p>
      )}
    </FlatSection>
  )
}
