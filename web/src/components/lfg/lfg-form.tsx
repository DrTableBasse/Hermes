"use client"

import { useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import type { Game, LfgInput } from "@/lib/api/types"
import { cn } from "@/lib/cn"

const NOTE_MAX = 140
const FIELD =
  "w-full rounded-[10px] border border-white/14 bg-white/6 px-3 py-2 text-sm text-fg outline-none focus-visible:border-violet"

type Props = {
  /** Jeux dont le membre détient le rôle (déjà croisés avec la liste du site). */
  games: Game[]
  busy: boolean
  onSubmit: (input: LfgInput) => Promise<boolean>
}

/** Formulaire « Lancer une partie » : jeu, heure de départ, places, note de 140 caractères au plus. */
export function LfgForm({ games, busy, onSubmit }: Props) {
  const [gameKey, setGameKey] = useState(games[0]?.key ?? "")
  const [start, setStart] = useState("")
  const [slots, setSlots] = useState(2)
  const [note, setNote] = useState("")

  const tooLong = note.length > NOTE_MAX
  const canSend = !busy && start !== "" && !tooLong && gameKey !== ""

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!canSend) return
    const clean = note.trim()
    const ok = await onSubmit({
      game_key: gameKey,
      starts_at: new Date(start).toISOString(),
      slots,
      ...(clean ? { note: clean } : {}),
    })
    if (ok) {
      setNote("")
      setStart("")
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2" noValidate>
      <label className="grid gap-1.5 text-sm font-semibold">
        Jeu
        <select value={gameKey} onChange={e => setGameKey(e.target.value)} className={FIELD}>
          {games.map(g => (
            <option key={g.key} value={g.key}>
              {g.name}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1.5 text-sm font-semibold">
        Départ
        <input type="datetime-local" value={start} onChange={e => setStart(e.target.value)} className={FIELD} />
      </label>
      <label className="grid gap-1.5 text-sm font-semibold">
        Places
        <input
          type="number"
          min={1}
          max={9}
          value={slots}
          onChange={e => setSlots(Math.min(9, Math.max(1, Number(e.target.value) || 1)))}
          className={FIELD}
        />
      </label>
      <div className="grid gap-1.5">
        <label htmlFor="lfg-note" className="text-sm font-semibold">
          Note
        </label>
        <input
          id="lfg-note"
          type="text"
          value={note}
          onChange={e => setNote(e.target.value)}
          aria-describedby="lfg-note-help"
          className={FIELD}
        />
        <span id="lfg-note-help" className={cn("text-xs", tooLong ? "text-orange" : "text-muted")}>
          {NOTE_MAX} caractères au plus ({note.length}/{NOTE_MAX})
        </span>
      </div>
      <div className="sm:col-span-2">
        <Button type="submit" disabled={!canSend}>
          Lancer la partie
        </Button>
      </div>
    </form>
  )
}
