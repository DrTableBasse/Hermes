"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { FIELD, LABEL } from "@/components/admin/form"
import { ApiError, api } from "@/lib/api/client"
import type { PublicTicketType } from "@/lib/api/types"
import { cn } from "@/lib/cn"

const SHORT_MAX = 100
const LONG_MAX = 1000

function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return "Le site ne répond pas : vérifie ta connexion et réessaie."
  if (e.status === 401) return "Ta session a expiré : reconnecte-toi avec Discord, puis réessaie."
  if (e.status === 429) return "Trop de tentatives d’affilée : attends une minute avant de réessayer."
  return e.message
}

/** Formulaire d'ouverture d'un ticket : mêmes types et mêmes champs que le panneau Discord. */
export function NewTicketForm({ types }: { types: PublicTicketType[] }) {
  const [typeId, setTypeId] = useState(types[0]?.id ?? 0)
  const [answers, setAnswers] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [opened, setOpened] = useState<{ channel_id: string; guild_id: string } | null>(null)

  if (types.length === 0) {
    return <p className="m-0 text-sm text-muted">Aucun type de ticket n’est disponible pour l’instant.</p>
  }
  const current = types.find(t => t.id === typeId) ?? types[0]

  function changeType(id: number) {
    setTypeId(id)
    setAnswers([])
    setError(null)
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const values = current.fields.map((_, i) => (answers[i] ?? "").trim())
    const missing = current.fields.find((f, i) => f.required && !values[i])
    if (missing) {
      setError(`« ${missing.label} » est obligatoire.`)
      return
    }
    setBusy(true)
    setError(null)
    try {
      setOpened(await api.tickets.open(current.id, values))
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  if (opened) {
    return (
      <p className="m-0 text-sm" role="status">
        ✅ Ton ticket est ouvert.{" "}
        <a
          href={`https://discord.com/channels/${opened.guild_id}/${opened.channel_id}`}
          target="_blank"
          rel="noopener noreferrer"
          className="font-semibold text-cyan hover:underline"
        >
          Ouvrir le salon sur Discord
        </a>
      </p>
    )
  }

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <div>
        <label htmlFor="ticket-type" className={LABEL}>
          Type de ticket
        </label>
        <select
          id="ticket-type"
          value={current.id}
          onChange={e => changeType(Number(e.target.value))}
          className={cn(FIELD, "mt-1.5")}
        >
          {types.map(t => (
            <option key={t.id} value={t.id}>
              {t.emoji} {t.label}
            </option>
          ))}
        </select>
        {current.description && <p className="m-0 mt-1.5 text-sm text-muted">{current.description}</p>}
      </div>
      {current.fields.map((f, i) => {
        const id = `ticket-${current.id}-${i}`
        const set = (v: string) => setAnswers(a => Object.assign([...a], { [i]: v }))
        return (
          <div key={id}>
            <label htmlFor={id} className={LABEL}>
              {f.label}
              {f.required ? "" : " (facultatif)"}
            </label>
            {f.long ? (
              <textarea
                id={id}
                rows={5}
                maxLength={LONG_MAX}
                placeholder={f.placeholder ?? undefined}
                value={answers[i] ?? ""}
                onChange={e => set(e.target.value)}
                className={cn(FIELD, "mt-1.5")}
              />
            ) : (
              <input
                id={id}
                maxLength={SHORT_MAX}
                placeholder={f.placeholder ?? undefined}
                value={answers[i] ?? ""}
                onChange={e => set(e.target.value)}
                className={cn(FIELD, "mt-1.5")}
              />
            )}
          </div>
        )
      })}
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
      <div>
        <Button type="submit" disabled={busy}>
          Ouvrir le ticket
        </Button>
      </div>
    </form>
  )
}
