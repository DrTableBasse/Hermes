"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { Simulation, SimulationKind, UserSearchResult } from "@/lib/api/types"
import { botActionErrorText, FIELD, LABEL } from "./form"
import { FlatSection } from "./setting-row"
import { UserSearchInput } from "./user-search-input"

type Props = {
  kind: SimulationKind
  /** Ce qu'on simule : « Article », « Quête », « Commande ». */
  label: string
  targets: { value: string; label: string }[]
}

type State = { kind: "idle" } | { kind: "ok"; result: Simulation } | { kind: "error"; text: string }

const MARKS = { true: ["✓", "text-green"], false: ["✗", "text-orange"], null: ["•", "text-muted"] } as const

/** « Simuler » : la vraie règle, jouée pour un membre puis annulée. Rien n'est écrit ni envoyé. */
export function SimulationPanel({ kind, label, targets }: Props) {
  const [member, setMember] = useState<UserSearchResult | null>(null)
  const [chosen, setChosen] = useState("")
  const [busy, setBusy] = useState(false)
  const [state, setState] = useState<State>({ kind: "idle" })
  const target = targets.some(t => t.value === chosen) ? chosen : (targets[0]?.value ?? "")
  const id = `simulation-${kind}`

  async function run() {
    if (!member) return
    setBusy(true)
    setState({ kind: "idle" })
    try {
      setState({ kind: "ok", result: await api.admin.simulate(kind, String(member.user_id), target) })
    } catch (e) {
      setState({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  const reset = () => setState({ kind: "idle" })

  return (
    <FlatSection aria-labelledby={id}>
      <h2 id={id} className="m-0 mb-1 text-lg font-semibold">
        Simuler
      </h2>
      <p className="m-0 mb-3 text-sm text-muted">Ce qui se passerait pour un membre. Rien n’est modifié ni envoyé.</p>
      <div className="grid max-w-xl gap-3">
        <label className="grid gap-1.5">
          <span className={LABEL}>{label}</span>
          <select
            className={FIELD}
            value={target}
            onChange={e => {
              setChosen(e.target.value)
              reset()
            }}
          >
            {targets.map(t => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
        <UserSearchInput
          label="Pour le membre"
          selected={member}
          onSelect={m => {
            setMember(m)
            reset()
          }}
          onClear={() => {
            setMember(null)
            reset()
          }}
        />
        <Button type="button" size="sm" variant="ghost" disabled={busy || !member || !target} onClick={() => void run()}>
          {busy ? "Simulation…" : "Simuler"}
        </Button>
      </div>
      {state.kind === "error" && (
        <p role="alert" className="mb-0 mt-3 text-sm text-orange">
          {state.text}
        </p>
      )}
      {state.kind === "ok" && (
        <ul role="status" aria-label="Résultat de la simulation" className="m-0 mt-3 grid list-none gap-1 p-0 text-sm">
          {state.result.lines.map((line, i) => {
            const [mark, color] = MARKS[`${line.ok}`]
            return (
              <li key={i} className={color}>
                <span aria-hidden="true">{mark} </span>
                {line.text}
              </li>
            )
          })}
        </ul>
      )}
    </FlatSection>
  )
}
