"use client"

import { useId, useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { api, ApiError } from "@/lib/api/client"
import type { AccessBatchItem, AccessOverview, AccessRole } from "@/lib/api/types"
import { PRESETS, previewBatch, type BatchMode } from "@/lib/access-batch"
import { PERMISSIONS, PERMISSION_GROUPS } from "@/lib/permissions"
import { adminErrorText, FIELD } from "./form"
import { lockReason } from "./access-grid"

type Props = {
  roles: AccessRole[]
  actor: AccessOverview["actor"]
  adminRoleId: string | null
  /** Rapport du lot, pour mettre la grille à jour. */
  onApplied: (results: AccessBatchItem[]) => void
}

const plural = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`
const labels = (keys: string[]) => keys.map(k => PERMISSIONS[k as keyof typeof PERMISSIONS] ?? k).join(", ")
const STATUS: Record<AccessBatchItem["status"], string> = {
  changed: "Modifié",
  unchanged: "Inchangé",
  refused: "Refusé",
  not_found: "Introuvable",
  failed: "Échec",
}

/** « Configurer un groupe de rôles » : mêmes droits pour plusieurs rôles, aperçu puis confirmation. */
export function AccessBatch({ roles, actor, adminRoleId, onApplied }: Props) {
  const id = useId()
  const panelId = `${id}-panel`
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState("")
  const [roleIds, setRoleIds] = useState<string[]>([])
  const [rights, setRights] = useState<string[]>([])
  const [mode, setMode] = useState<BatchMode>("add")
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [report, setReport] = useState<AccessBatchItem[] | null>(null)
  const owns = (key: string) => actor.is_owner || actor.permissions.includes(key)

  const locks = useMemo(() => new Map(roles.map(r => [r.id, lockReason(r, actor, adminRoleId)])), [roles, actor, adminRoleId])
  const shown = roles.filter(r => r.name.toLowerCase().includes(search.trim().toLowerCase()))
  const preview = useMemo(
    () =>
      previewBatch(
        roles.filter(r => roleIds.includes(r.id)).map(r => ({ id: r.id, name: r.name, permissions: r.permissions, locked: locks.get(r.id) ?? null })),
        rights,
        mode,
        actor,
      ),
    [roles, roleIds, rights, mode, actor, locks],
  )
  const applicable = preview.filter(p => p.status === "changed")

  function edit<T>(set: (fn: (v: T) => T) => void, fn: (v: T) => T) {
    set(fn)
    setConfirming(false)
    setReport(null)
    setError(null)
  }
  const toggleIn = (key: string) => (list: string[]) => (list.includes(key) ? list.filter(k => k !== key) : [...list, key])

  async function apply() {
    setBusy(true)
    setError(null)
    try {
      const res = await api.admin.putAccessBatch(applicable.map(p => p.id), [...rights].sort(), mode)
      setReport(res.results)
      setConfirming(false)
      onApplied(res.results)
    } catch (err) {
      setError(err instanceof ApiError && err.status === 403 ? err.message : adminErrorText(err))
    } finally {
      setBusy(false)
    }
  }

  const count = applicable.length
  return (
    <section aria-labelledby={`${id}-title`} className="grid gap-4 rounded-[20px] border border-line bg-[rgb(19_22_42/0.92)] px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={`${id}-title`} className="m-0 font-display text-lg font-bold">
          Groupe de rôles
        </h2>
        <Button type="button" variant="ghost" size="sm" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(o => !o)}>
          Configurer un groupe de rôles
        </Button>
      </div>

      <div id={panelId} hidden={!open} className="grid gap-5">
        <fieldset className="m-0 grid gap-2 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold text-fg">1. Rôles</legend>
          <label htmlFor={`${id}-search`} className="text-sm text-muted">
            Rechercher un rôle
          </label>
          <input id={`${id}-search`} type="search" value={search} onChange={e => setSearch(e.target.value)} className={FIELD} />
          <ul className="m-0 grid max-h-60 list-none gap-0 overflow-y-auto p-0">
            {shown.map(r => {
              const lock = locks.get(r.id) ?? null
              return (
                <li key={r.id}>
                  <label className={`flex items-start gap-2 py-1.5 text-sm ${lock ? "text-muted" : "text-msg"}`}>
                    <input
                      type="checkbox"
                      checked={roleIds.includes(r.id)}
                      disabled={!!lock}
                      onChange={() => edit(setRoleIds, toggleIn(r.id))}
                      className="mt-0.5 size-4 flex-none accent-violet"
                    />
                    <span className="min-w-0 break-words">
                      {r.name}
                      {lock && <span className="block text-xs">{lock}</span>}
                    </span>
                  </label>
                </li>
              )
            })}
          </ul>
          {shown.length === 0 && <p className="m-0 text-sm text-muted">Aucun rôle ne correspond.</p>}
          <p role="status" className="m-0 text-sm text-muted">
            {plural(roleIds.length, "rôle choisi", "rôles choisis")}
          </p>
        </fieldset>

        <fieldset className="m-0 grid gap-3 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold text-fg">2. Droits</legend>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Préréglages">
            {PRESETS.map(p => (
              <Button key={p.label} type="button" variant="ghost" size="sm" onClick={() => edit(setRights, () => p.permissions.filter(owns))}>
                {p.label}
              </Button>
            ))}
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {PERMISSION_GROUPS.map(g => (
              <fieldset key={g.label} className="m-0 grid content-start gap-0 border-0 p-0">
                <legend className="mb-1 p-0 text-sm font-semibold text-fg">{g.label}</legend>
                {g.permissions.map(key => (
                  <label key={key} className={`flex items-start gap-2 py-1.5 text-sm ${owns(key) ? "text-msg" : "text-muted"}`}>
                    <input
                      type="checkbox"
                      checked={rights.includes(key)}
                      disabled={!owns(key)}
                      onChange={() => edit(setRights, toggleIn(key))}
                      className="mt-0.5 size-4 flex-none accent-violet"
                    />
                    <span>{PERMISSIONS[key]}</span>
                  </label>
                ))}
              </fieldset>
            ))}
          </div>
          <p className="m-0 text-xs text-muted">Cases grisées : droits que vous n’avez pas vous-même, donc ni accordables ni retirables.</p>
        </fieldset>

        <fieldset className="m-0 grid gap-1 border-0 p-0">
          <legend className="mb-1 p-0 text-sm font-semibold text-fg">3. Mode</legend>
          {([["add", "Ajouter ces droits"], ["replace", "Remplacer les droits"]] as const).map(([value, label]) => (
            <label key={value} className="flex items-center gap-2 py-1 text-sm text-msg">
              <input
                type="radio"
                name={`${id}-mode`}
                checked={mode === value}
                onChange={() => edit(setMode, () => value)}
                className="size-4 accent-violet"
              />
              {label}
            </label>
          ))}
        </fieldset>

        <section aria-label="Aperçu" className="grid gap-2">
          <h3 className="m-0 text-sm font-semibold text-fg">Aperçu (rien n’est enregistré avant la confirmation)</h3>
          {preview.length === 0 ? (
            <p className="m-0 text-sm text-muted">Choisis au moins un rôle.</p>
          ) : (
            <ul className="m-0 grid list-none gap-2 p-0">
              {preview.map(p => (
                <li key={p.id} className="rounded-xl border border-line px-3 py-2 text-sm">
                  <strong className="break-words text-fg">{p.name}</strong>
                  {p.status === "refused" ? (
                    <p className="m-0 text-orange">Refusé : {p.reason}</p>
                  ) : p.status === "unchanged" ? (
                    <p className="m-0 text-muted">Aucun changement.</p>
                  ) : (
                    <>
                      <p className="m-0 text-green">Ajoutés : {p.added.length ? labels(p.added) : "aucun"}</p>
                      <p className="m-0 text-msg">Retirés : {p.removed.length ? labels(p.removed) : "aucun"}</p>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="flex flex-wrap items-center gap-3">
          {!confirming ? (
            <Button type="button" size="sm" disabled={count === 0 || busy} onClick={() => setConfirming(true)}>
              Appliquer…
            </Button>
          ) : (
            <>
              <p role="alert" className="m-0 text-sm text-fg">
                {mode === "replace" ? "Remplacer" : "Ajouter"} les droits de {plural(count, "rôle", "rôles")} ?
              </p>
              <Button type="button" size="sm" disabled={busy} onClick={() => void apply()}>
                {busy ? "Enregistrement…" : `Confirmer pour ${plural(count, "rôle", "rôles")}`}
              </Button>
              <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => setConfirming(false)}>
                Annuler
              </Button>
            </>
          )}
          {error && (
            <p role="alert" className="m-0 text-sm text-orange">
              {error}
            </p>
          )}
        </div>

        <div role="status" className="grid gap-1">
          {report && (
            <>
              <p className="m-0 text-sm font-semibold text-fg">
                {plural(report.filter(r => r.status === "changed").length, "rôle modifié", "rôles modifiés")} sur {report.length}. Effet sous 10 minutes pour leurs membres.
              </p>
              <ul className="m-0 list-none p-0 text-sm text-msg">
                {report.map(r => (
                  <li key={r.id} className="break-words">
                    {r.name ?? r.id} : {STATUS[r.status]}
                    {r.error ? ` (${r.error})` : ""}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
