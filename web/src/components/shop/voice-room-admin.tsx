"use client"

import { useCallback, useEffect, useState } from "react"
import { CheckButton } from "@/components/admin/check-button"
import { ConfirmButton } from "@/components/admin/confirm-button"
import { FIELD } from "@/components/admin/form"
import { FlatSection, SettingRow } from "@/components/admin/setting-row"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { VoiceRoomAdminData, VoiceRoomMessage } from "@/lib/api/types"
import { formatDate } from "@/lib/format"

const text = (e: unknown) => (e instanceof Error ? e.message : "Action impossible.")

/** Réglages, locations, interdictions et journaux des salons loués. */
export function VoiceRoomAdmin({ canManage = true, canRead = true }: { canManage?: boolean; canRead?: boolean }) {
  const [data, setData] = useState<VoiceRoomAdminData | null>(null)
  const [category, setCategory] = useState("")
  const [max, setMax] = useState(10)
  const [log, setLog] = useState<{ id: number; messages: VoiceRoomMessage[]; more: boolean } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const found = await api.voiceRooms.admin()
      setData(found)
      setCategory(found.category_id ?? "")
      setMax(found.max_active)
    } catch (e) {
      setError(text(e))
    }
  }, [])
  useEffect(() => {
    void (async () => load())()
  }, [load])

  async function act(action: () => Promise<unknown>) {
    setError(null)
    try {
      await action()
      await load()
    } catch (e) {
      setError(text(e))
    }
  }

  async function openLog(id: number, older: VoiceRoomMessage[] = []) {
    setError(null)
    try {
      const page = await api.voiceRooms.messages(id, older[0]?.message_id)
      setLog({ id, messages: [...page.messages, ...older], more: page.more })
    } catch (e) {
      setError(text(e))
    }
  }

  const banned = new Set(data?.bans.map(b => b.user_id))

  return (
    <FlatSection className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <h2 className="m-0 text-lg font-semibold">Salons vocaux loués</h2>
      {error && <p role="alert" className="m-0 text-orange">{error}</p>}

      {data && canManage && <form className="grid gap-2" onSubmit={e => {
        e.preventDefault()
        void act(() => api.voiceRooms.setConfig(category.trim() || null, max))
      }}>
        <SettingRow
          label="Identifiant de la catégorie Discord (vide : location fermée)"
          htmlFor="voice-category"
          below={<CheckButton key={data.category_id} target="voice:category" name="Catégorie des salons loués" disabled={category.trim() !== (data.category_id ?? "")} />}
        >
          <input id="voice-category" className={`${FIELD} w-full sm:w-72`} inputMode="numeric" pattern="\d{1,19}" value={category} onChange={e => setCategory(e.target.value)} />
        </SettingRow>
        <SettingRow label="Salons simultanés au maximum" htmlFor="voice-max">
          <input id="voice-max" className={`${FIELD} w-full sm:w-28`} type="number" min={0} max={50} required value={max} onChange={e => setMax(Number(e.target.value))} />
        </SettingRow>
        <div><Button type="submit">Enregistrer</Button></div>
      </form>}

      {data && data.rentals.length === 0 && <p className="m-0 text-sm text-muted">Aucune location.</p>}
      <ul className="m-0 grid list-none gap-3 p-0">
        {data?.rentals.map(r => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-3">
            <span className="min-w-0 break-words">
              <b>{r.name ?? r.user_id}</b>{" "}
              <span className="text-sm text-muted">
                {r.status === "ended" ? "Terminé" : `jusqu’au ${formatDate(r.expires_at)}`}
              </span>
            </span>
            <span className="flex flex-wrap gap-2">
              {canRead && <Button variant="ghost" size="sm" onClick={() => openLog(r.id)}>Journal</Button>}
              {canManage && r.status !== "ended" && (
                <ConfirmButton question="Supprimer ce salon, sans remboursement ?" onConfirm={() => act(() => api.voiceRooms.end(r.id))}>
                  Terminer
                </ConfirmButton>
              )}
              {canManage && !banned.has(r.user_id) && (
                <ConfirmButton question="Interdire la location à ce membre ?" onConfirm={() => act(() => api.voiceRooms.ban(r.user_id))}>
                  Interdire
                </ConfirmButton>
              )}
            </span>
          </li>
        ))}
      </ul>

      {data && data.bans.length > 0 && (
        <div>
          <h3 className="m-0 text-base font-semibold">Interdits de location</h3>
          <ul className="m-0 mt-2 grid list-none gap-2 p-0">
            {data.bans.map(b => (
              <li key={b.user_id} className="flex flex-wrap items-center justify-between gap-3">
                <span className="break-words">{b.name ?? b.user_id}</span>
                {canManage && <Button variant="ghost" size="sm" onClick={() => act(() => api.voiceRooms.unban(b.user_id))}>Lever</Button>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {log && (
        <div>
          <h3 className="m-0 text-base font-semibold">Journal de la location n° {log.id}</h3>
          <p className="mt-1 mb-0 text-xs text-muted">Les liens de pièces jointes Discord peuvent avoir expiré.</p>
          {log.messages.length === 0 && <p className="mb-0 text-sm text-muted">Aucun message.</p>}
          {log.more && (
            <Button variant="ghost" size="sm" onClick={() => openLog(log.id, log.messages)}>Messages plus anciens</Button>
          )}
          <ul className="m-0 mt-2 grid max-h-[28rem] list-none gap-3 overflow-y-auto p-0 text-sm">
            {log.messages.map(m => (
              <li key={m.message_id} className="min-w-0 break-words">
                <b>{m.author_name}</b>{" "}
                <span className="text-muted">
                  {formatDate(m.created_at)}
                  {m.deleted_at ? " · supprimé" : ""}
                </span>
                {m.edited_at && <p className="m-0 text-muted line-through">{m.original_content}</p>}
                <p className="m-0 whitespace-pre-wrap">{m.content}</p>
                {m.attachments.map((a, i) =>
                  a.url.startsWith("https://") ? (
                    <a key={i} className="mr-3 text-cyan underline" href={a.url} target="_blank" rel="noopener noreferrer">{a.name}</a>
                  ) : (
                    <span key={i} className="mr-3 text-muted">{a.name}</span>
                  ))}
              </li>
            ))}
          </ul>
        </div>
      )}
    </FlatSection>
  )
}
