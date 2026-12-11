"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { Simulation, SimulationKind, UserSearchResult } from "@/lib/api/types"
import { botActionErrorText, FIELD, LABEL } from "./form"
import { FlatSection } from "./setting-row"
import { UserSearchInput } from "./user-search-input"

type Target = { value: string; label: string }

/** Ce qu'on peut simuler, par genre : intitulé, message sans choix, lecture de la liste. */
type Source = {
  label: string
  empty: string
  load: () => Promise<Target[]>
  /** Saisie libre à la place d'une liste (une date) ; `fixed` : rien à choisir. */
  free?: { placeholder: string }
  fixed?: string
}

const SOURCES: Record<SimulationKind, Source> = {
  purchase: {
    label: "Article",
    empty: "Aucun article à simuler.",
    load: async () => (await api.shop.adminItems()).items.map(i => ({ value: String(i.id), label: i.name })),
  },
  quest: {
    label: "Quête en cours",
    empty: "Aucune quête en cours à simuler.",
    load: async () => (await api.admin.activeQuests()).quests.map(q => ({ value: String(q.id), label: q.title })),
  },
  ticket: {
    label: "Type de ticket",
    empty: "Aucun type de ticket à simuler.",
    load: async () => (await api.admin.ticketTypes()).types.map(t => ({ value: String(t.id), label: t.label })),
  },
  event: {
    label: "Date et heure de l’événement (Paris)",
    empty: "",
    load: async () => [],
    free: { placeholder: "JJ/MM/AAAA HH:MM" },
  },
  automod: {
    label: "",
    empty: "",
    load: async () => [],
    fixed: "statut",
  },
  command: {
    label: "Commande",
    empty: "Aucune commande à simuler.",
    load: async () =>
      Object.keys((await api.admin.commands()).commands)
        .sort((a, b) => a.localeCompare(b, "fr"))
        .map(n => ({ value: n, label: `/${n}` })),
  },
}

type State = { kind: "idle" } | { kind: "ok"; result: Simulation } | { kind: "error"; text: string }

const MARKS = { true: ["✓", "text-green"], false: ["✗", "text-orange"], null: ["•", "text-muted"] } as const

/** « Simuler » : la vraie règle, jouée pour un membre puis annulée. Rien n'est écrit ni envoyé. */
export function SimulationPanel({ kind }: { kind: SimulationKind }) {
  const source = SOURCES[kind]
  // `null` : pas encore lue ; `false` : illisible, à ne pas confondre avec une liste vide.
  const [targets, setTargets] = useState<Target[] | null | false>(null)
  const [member, setMember] = useState<UserSearchResult | null>(null)
  const [chosen, setChosen] = useState("")
  const [busy, setBusy] = useState(false)
  const [state, setState] = useState<State>({ kind: "idle" })
  const list = targets || []
  const target = source.fixed ?? (source.free ? chosen.trim() : list.some(t => t.value === chosen) ? chosen : (list[0]?.value ?? ""))
  const id = `simulation-${kind}`
  // Numéro du dernier appel : une réponse arrivée après un autre choix ne s'affiche pas.
  const turn = useRef(0)

  // Relue à l'ouverture de la liste : un article ou une quête a pu changer dans un autre onglet.
  const reload = useCallback(
    () =>
      source.load().then(
        found => setTargets(found),
        () => setTargets(previous => previous || false),
      ),
    [source],
  )
  useEffect(() => {
    void reload()
  }, [reload])

  async function run() {
    if (!member) return
    const call = ++turn.current
    setBusy(true)
    setState({ kind: "idle" })
    let next: State
    try {
      next = { kind: "ok", result: await api.admin.simulate(kind, String(member.user_id), target) }
    } catch (e) {
      next = { kind: "error", text: botActionErrorText(e) }
    }
    if (call !== turn.current) return
    setState(next)
    setBusy(false)
  }

  const reset = () => {
    turn.current++
    setState({ kind: "idle" })
    setBusy(false)
  }

  return (
    <FlatSection aria-labelledby={id}>
      <h2 id={id} className="m-0 mb-1 text-lg font-semibold">
        Simuler
      </h2>
      <p className="m-0 mb-3 text-sm text-muted">Ce qui se passerait pour un membre. Rien n’est modifié ni envoyé.</p>
      {targets === false && (
        <p role="alert" className="m-0 mb-3 text-sm text-orange">
          Liste illisible pour l’instant : recharge la page.
        </p>
      )}
      {Array.isArray(targets) && targets.length === 0 && !source.free && !source.fixed && <p className="m-0 mb-3 text-sm text-muted">{source.empty}</p>}
      <div className="grid max-w-xl gap-3">
        {source.free ? (
          <div className="grid gap-1.5">
          <label className="grid gap-1.5">
            <span className={LABEL}>{source.label}</span>
            <input
              className={FIELD}
              maxLength={100}
              aria-describedby={`${id}-format`}
              value={chosen}
              placeholder={source.free.placeholder}
              onChange={e => {
                setChosen(e.target.value)
                reset()
              }}
            />
          </label>
          <span id={`${id}-format`} className="text-xs text-muted">
            Écris « {source.free.placeholder} », par exemple 24/12/2030 20:00.
          </span>
          </div>
        ) : source.fixed ? null : (
        <label className="grid gap-1.5">
          <span className={LABEL}>{source.label}</span>
          <select
            className={FIELD}
            value={target}
            onFocus={() => void reload()}
            onChange={e => {
              setChosen(e.target.value)
              reset()
            }}
          >
            {list.map(t => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
        )}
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
