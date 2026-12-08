"use client"

import { useEffect, useId, useState, type FormEvent } from "react"
import { FIELD } from "@/components/admin/form"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { ApiError, api } from "@/lib/api/client"
import type { Birthday } from "@/lib/api/types"
import { formatDate } from "@/lib/format"

const MONTHS = [
  "janvier", "février", "mars", "avril", "mai", "juin",
  "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]

/** 29 pour février : l’année n’est jamais demandée. */
const daysIn = (month: number) => (month === 2 ? 29 : [4, 6, 9, 11].includes(month) ? 30 : 31)

const failure = (e: unknown) => {
  if (e instanceof ApiError && e.status === 429) return "Trop d’essais, réessaie dans une minute."
  if (e instanceof ApiError && (e.status === 409 || e.status === 422)) return e.message
  if (e instanceof ApiError && e.status >= 500) return e.message
  return "Enregistrement impossible, réessaie."
}

type Loaded = { birthday: Birthday | null; changeLater: boolean }

const loaded = (birthday: Birthday | null): Loaded => ({
  birthday,
  changeLater: birthday !== null && Date.parse(birthday.next_change) > Date.now(),
})

/** Section « Anniversaire » du profil : jour et mois, saisis ou retirés par le membre. */
export function BirthdaySettings() {
  const id = useId()
  const [state, setState] = useState<Loaded | "loading" | "error">("loading")
  const [day, setDay] = useState(1)
  const [month, setMonth] = useState(1)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const { birthday } = await api.birthday.me()
        if (cancelled) return
        if (birthday) {
          setDay(birthday.day)
          setMonth(birthday.month)
        }
        setState(loaded(birthday))
      } catch {
        if (!cancelled) setState("error")
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  async function run(action: () => Promise<string>) {
    setBusy(true)
    setDone(null)
    setError(null)
    try {
      setDone(await action())
    } catch (e) {
      setError(failure(e))
    } finally {
      setBusy(false)
    }
  }

  function save(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      const { status } = await api.birthday.put(day, month)
      // La relecture ne sert qu’à la date du prochain changement : son échec n’annule rien.
      const fresh = await api.birthday.me().catch(() => null)
      setState(loaded(fresh?.birthday ?? { day, month, next_change: "" }))
      return status === "unchanged" ? "C’est déjà la date enregistrée." : "Anniversaire enregistré."
    })
  }

  function remove() {
    void run(async () => {
      await api.birthday.remove()
      setState(loaded(null))
      return "Anniversaire retiré."
    })
  }

  return (
    <Panel as="section" aria-labelledby={`${id}-title`} className="grid max-w-[760px] gap-4">
      <h2 id={`${id}-title`} className="m-0 font-display text-2xl font-bold">
        Anniversaire
      </h2>
      <p className="m-0 text-muted">
        Jour et mois seulement, jamais l’année. En l’enregistrant, tu acceptes qu’il soit annoncé sur Discord.
      </p>
      {state === "loading" ? (
        <p className="m-0 text-muted">Chargement…</p>
      ) : state === "error" ? (
        <p className="m-0 text-muted">Ton anniversaire est indisponible pour l’instant.</p>
      ) : (
        <form onSubmit={save} className="grid gap-3">
          <div className="flex flex-wrap gap-3">
            <div className="grid min-w-24 gap-1">
              <label htmlFor={`${id}-day`} className="text-sm font-semibold">
                Jour
              </label>
              <select id={`${id}-day`} className={FIELD} value={day} onChange={e => setDay(Number(e.target.value))}>
                {Array.from({ length: daysIn(month) }, (_, i) => (
                  <option key={i + 1} value={i + 1}>
                    {i + 1}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid min-w-40 gap-1">
              <label htmlFor={`${id}-month`} className="text-sm font-semibold">
                Mois
              </label>
              <select
                id={`${id}-month`}
                className={FIELD}
                value={month}
                onChange={e => {
                  const next = Number(e.target.value)
                  setMonth(next)
                  setDay(d => Math.min(d, daysIn(next)))
                }}
              >
                {MONTHS.map((name, i) => (
                  <option key={name} value={i + 1}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {state.changeLater && state.birthday && (
            <p className="m-0 text-sm text-muted">
              Prochain changement possible le {formatDate(state.birthday.next_change)}.
            </p>
          )}
          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={busy}>
              Enregistrer
            </Button>
            {state.birthday && (
              <Button variant="ghost" disabled={busy} onClick={remove}>
                Retirer
              </Button>
            )}
          </div>
        </form>
      )}
      {/* Toujours monté : un lecteur d’écran n’annonce que le changement de texte. */}
      <p role="status" className="m-0 text-sm text-cyan empty:sr-only">
        {done}
      </p>
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
    </Panel>
  )
}
