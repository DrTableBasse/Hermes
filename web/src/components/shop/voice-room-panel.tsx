"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { ConfirmButton } from "@/components/admin/confirm-button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { VoiceRental } from "@/lib/api/types"
import { formatDate } from "@/lib/format"

/** Salon vocal loué : échéance, renouvellement et abandon. Rien sans location. */
export function VoiceRoomPanel({ rental, onBalance }: { rental: VoiceRental | null; onBalance: (balance: number) => void }) {
  const router = useRouter()
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  if (!rental) return null

  async function act(action: () => Promise<string>) {
    setMessage(null)
    try {
      setMessage({ ok: true, text: await action() })
      router.refresh()
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : "Action impossible." })
    }
  }

  return (
    <Panel className="grid gap-3">
      <h2 className="m-0 text-lg font-semibold">Ton salon vocal</h2>
      <p className="m-0 text-sm text-muted">
        {rental.status === "pending" ? "Création en cours…" : `Jusqu’au ${formatDate(rental.expires_at)}.`}
        {rental.abandoned ? " Abandonné : il sera supprimé à cette date." : ""}
      </p>
      {rental.status === "active" && (
        <div className="flex flex-wrap gap-2">
          <ConfirmButton danger={false} question="Payer une semaine de plus ?"
            onConfirm={() => act(async () => {
              onBalance((await api.voiceRooms.renew()).balance)
              return "Salon renouvelé."
            })}>
            Renouveler une semaine
          </ConfirmButton>
          {!rental.abandoned && (
            <ConfirmButton question="Ne plus renouveler ce salon ?"
              onConfirm={() => act(async () => {
                await api.voiceRooms.abandon()
                return "C’est noté : plus de rappel."
              })}>
              Abandonner le salon
            </ConfirmButton>
          )}
        </div>
      )}
      {message && (
        <p role={message.ok ? "status" : "alert"} className={message.ok ? "m-0 text-sm text-green" : "m-0 text-sm text-orange"}>
          {message.text}
        </p>
      )}
    </Panel>
  )
}
