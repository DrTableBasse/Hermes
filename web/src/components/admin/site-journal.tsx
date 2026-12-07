"use client"

import { useEffect, useId, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react"
import { Button, buttonVariants } from "@/components/ui/button"
import { Chip } from "@/components/ui/chip"
import { Panel } from "@/components/ui/panel"
import { api, journalActionsCsvUrl, journalRequestsCsvUrl } from "@/lib/api/client"
import type {
  SiteAction,
  SiteActionFacets,
  SiteActionFilters,
  SiteActionsPage,
  SiteRequest,
  SiteRequestFilters,
  SiteRequestsPage,
} from "@/lib/api/types"
import { SECTIONS, actionLabel, beforeAfterLines, eventActionLabel, formatAuditDate, otherDetailEntries, sectionOf } from "@/lib/audit"
import { cn } from "@/lib/cn"
import { FIELD, adminErrorText } from "./form"

type Tab = "actions" | "discord" | "requests"

const SMALL_LABEL = "text-xs font-semibold text-muted"
const SMALL_FIELD = cn(FIELD, "px-3 py-2 text-sm")
const CELL = "border-b border-line/60 px-3 py-2 align-top"
const orUndefined = (v: string) => v.trim() || undefined

/**
 * Journal : actions faites depuis le site et sur Discord avec le bot (droit `journal.view`),
 * requêtes HTTP (administrateurs).
 */
export function SiteJournal({ isAdmin }: { isAdmin: boolean }) {
  const ids = useId()
  const [tab, setTab] = useState<Tab>("actions")
  const [requestId, setRequestId] = useState<string | undefined>(undefined)

  const tabs: { id: Tab; label: string }[] = [
    { id: "actions", label: "Actions du site" },
    { id: "discord", label: "Discord" },
  ]
  if (isAdmin) tabs.push({ id: "requests", label: "Requêtes" })

  function openRequest(id: string) {
    setRequestId(id)
    setTab("requests")
  }

  function selectTab(id: Tab) {
    if (id === "requests") setRequestId(undefined)
    setTab(id)
  }

  function onTabKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const current = tabs.findIndex(t => t.id === tab)
    let next = -1
    if (e.key === "ArrowRight") next = (current + 1) % tabs.length
    else if (e.key === "ArrowLeft") next = (current - 1 + tabs.length) % tabs.length
    else if (e.key === "Home") next = 0
    else if (e.key === "End") next = tabs.length - 1
    if (next < 0) return
    e.preventDefault()
    selectTab(tabs[next].id)
    document.getElementById(`${ids}-tab-${tabs[next].id}`)?.focus()
  }

  return (
    <div className="grid gap-4">
      <div role="tablist" aria-label="Journal du site" className="flex gap-2" onKeyDown={onTabKeyDown}>
        {tabs.map(t => (
          <button
            key={t.id}
            id={`${ids}-tab-${t.id}`}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            aria-controls={tab === t.id ? `${ids}-panel-${t.id}` : undefined}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => selectTab(t.id)}
            className={cn(
              "rounded-full border px-4 py-1.5 text-sm font-semibold",
              tab === t.id ? "border-violet bg-violet/10 text-violet" : "border-line text-muted hover:text-fg",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${ids}-panel-${tab}`} aria-labelledby={`${ids}-tab-${tab}`}>
        {tab === "discord" ? (
          <ActionsTab key="discord" origin="discord" isAdmin={isAdmin} onOpenRequest={openRequest} />
        ) : tab === "actions" || !isAdmin ? (
          <ActionsTab key="site" isAdmin={isAdmin} onOpenRequest={openRequest} />
        ) : (
          <RequestsTab key={requestId ?? "all"} initialRequestId={requestId} />
        )}
      </div>
    </div>
  )
}

function Field({ id, label, className, children }: { id: string; label: string; className?: string; children: ReactNode }) {
  return (
    <div className={cn("grid gap-1", className)}>
      <label htmlFor={id} className={SMALL_LABEL}>
        {label}
      </label>
      {children}
    </div>
  )
}

function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (p: number) => void }) {
  if (pages <= 1) return null
  return (
    <div className="flex items-center justify-center gap-3">
      <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Précédent
      </Button>
      <span className="text-sm text-muted">
        Page {page} / {pages}
      </span>
      <Button size="sm" variant="ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Suivant
      </Button>
    </div>
  )
}

function Header({ id, title, csv }: { id: string; title: string; csv?: string }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id={id} className="m-0 font-display text-xl font-semibold">
        {title}
      </h2>
      {csv && (
        <a href={csv} download className={buttonVariants({ variant: "ghost", size: "sm" })}>
          Exporter CSV
        </a>
      )}
    </div>
  )
}

/* ───────────────────────────── Actions ───────────────────────────── */

type ActionDrafts = { q: string; actor: string }

function ActionsTab({
  origin,
  isAdmin,
  onOpenRequest,
}: {
  origin?: "discord"
  isAdmin: boolean
  onOpenRequest: (id: string) => void
}) {
  const ids = useId()
  const discord = origin === "discord"
  const [filters, setFilters] = useState<SiteActionFilters>(discord ? { origin } : {})
  const [section, setSection] = useState("")
  const [page, setPage] = useState(1)
  const [drafts, setDrafts] = useState<ActionDrafts>({ q: "", actor: "" })
  const [loaded, setLoaded] = useState<{ status: "ok"; page: SiteActionsPage } | { status: "error"; text: string } | null>(null)
  const [facets, setFacets] = useState<SiteActionFacets | null>(null)
  const [facetsFailed, setFacetsFailed] = useState(false)

  useEffect(() => {
    let alive = true
    api.admin
      .journalFacets(origin)
      .then(f => alive && setFacets(f))
      .catch(() => alive && setFacetsFailed(true)) // Le journal reste utilisable sans menus.
    return () => {
      alive = false
    }
  }, [origin])

  const knownActions = facets?.actions ?? []
  /** Section choisie sans aucune action connue : rien à interroger. */
  const emptySection = section !== "" && !knownActions.some(a => sectionOf(a) === section)

  useEffect(() => {
    if (emptySection) return
    let alive = true
    api.admin
      .journalActions(filters, page)
      .then(p => {
        if (!alive) return
        if (page > p.pages) setPage(Math.max(1, p.pages)) // page au-delà de la dernière : on revient à la dernière
        else setLoaded({ status: "ok", page: p })
      })
      .catch(e => alive && setLoaded({ status: "error", text: adminErrorText(e) }))
    return () => {
      alive = false
    }
  }, [filters, page, emptySection])

  const set = (patch: Partial<SiteActionFilters>) => {
    setFilters(f => ({ ...f, ...patch }))
    setPage(1)
  }

  const actionValue = filters.action?.length === 1 ? filters.action[0] : ""
  const title = discord ? "Actions sur Discord" : "Actions du site"
  const actionOptions = section ? knownActions.filter(a => sectionOf(a) === section) : [...knownActions]
  if (actionValue && !actionOptions.includes(actionValue)) actionOptions.push(actionValue)

  function sectionActions(value: string): string[] | undefined {
    if (!value) return undefined
    const inSection = knownActions.filter(a => sectionOf(a) === value)
    return inSection.length ? inSection : undefined
  }

  function pickSection(value: string) {
    setSection(value)
    set({ action: sectionActions(value) })
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    set({ q: orUndefined(drafts.q), actor: orUndefined(drafts.actor) })
  }

  const data = loaded?.status === "ok" ? loaded.page : null
  const titleId = `${ids}-title`

  return (
    <Panel as="section" aria-labelledby={titleId} className="grid gap-4">
      <Header id={titleId} title={`${title}${data ? ` (${data.total})` : ""}`} csv={emptySection ? undefined : journalActionsCsvUrl(filters)} />

      <form onSubmit={submit} aria-label="Filtres des actions" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {!discord && (
          <Field id={`${ids}-section`} label="Section">
            <select
              id={`${ids}-section`}
              className={SMALL_FIELD}
              value={section}
              disabled={!facets}
              onChange={e => pickSection(e.target.value)}
            >
              <option value="">Toutes</option>
              {SECTIONS.map(s => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field id={`${ids}-action`} label={discord ? "Commande ou composant" : "Action"}>
          <select
            id={`${ids}-action`}
            className={SMALL_FIELD}
            value={actionValue}
            onChange={e => set({ action: e.target.value ? [e.target.value] : sectionActions(section) })}
          >
            <option value="">Toutes</option>
            {actionOptions.map(a => (
              <option key={a} value={a}>
                {actionLabel(a)}
              </option>
            ))}
          </select>
        </Field>
        <Field id={`${ids}-actor`} label="Auteur">
          <input
            id={`${ids}-actor`}
            className={SMALL_FIELD}
            list={`${ids}-actors`}
            value={drafts.actor}
            placeholder="Nom ou ID"
            onChange={e => setDrafts(d => ({ ...d, actor: e.target.value }))}
          />
          <datalist id={`${ids}-actors`}>
            {(facets?.actors ?? []).map(a => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </datalist>
        </Field>
        <Field id={`${ids}-from`} label="Du">
          <input id={`${ids}-from`} type="date" className={SMALL_FIELD} value={filters.from ?? ""} max={filters.to} onChange={e => set({ from: e.target.value || undefined })} />
        </Field>
        <Field id={`${ids}-to`} label="Au">
          <input id={`${ids}-to`} type="date" className={SMALL_FIELD} value={filters.to ?? ""} min={filters.from} onChange={e => set({ to: e.target.value || undefined })} />
        </Field>
        <Field id={`${ids}-q`} label="Rechercher">
          <input id={`${ids}-q`} type="search" className={SMALL_FIELD} value={drafts.q} placeholder="Rechercher…" onChange={e => setDrafts(d => ({ ...d, q: e.target.value }))} />
        </Field>
        <label className="flex items-center gap-2 self-end py-2 text-sm">
          <input type="checkbox" className="size-4 accent-violet" checked={filters.failedOnly ?? false} onChange={e => set({ failedOnly: e.target.checked || undefined })} />
          Échecs seulement
        </label>
        <Button type="submit" size="sm" variant="ghost" className="self-end">
          Appliquer
        </Button>
      </form>

      {facetsFailed && <p className="m-0 text-sm text-muted">Filtres indisponibles</p>}
      {emptySection && <p className="m-0 text-sm text-muted">Aucune action de cette section dans le journal.</p>}
      {!emptySection && !loaded && <p className="m-0 text-sm text-muted">Chargement…</p>}
      {!emptySection && loaded?.status === "error" && (
        <p role="alert" className="m-0 text-sm text-orange">
          {loaded.text}
        </p>
      )}
      {!emptySection && data && data.events.length === 0 && <p className="m-0 text-sm text-muted">Aucune action pour ces filtres.</p>}
      {!emptySection && data && data.events.length > 0 && (
        <div role="region" aria-labelledby={titleId} tabIndex={0} className="overflow-x-auto rounded-xl border border-line">
          <table className="w-full border-collapse text-left text-sm">
            <caption className="sr-only">
              {discord ? "Actions sur Discord" : "Actions du site"}, page {data.page} sur {data.pages}
            </caption>
            <thead className="text-xs text-muted">
              <tr>
                {["Date (Europe/Paris)", discord ? "Salon" : "Section", "Action", "Auteur", "Cible", "Détail"].map(h => (
                  <th key={h} scope="col" className="border-b border-line px-3 py-2 font-semibold whitespace-nowrap">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.events.map(ev => (
                <ActionRow key={ev.id} event={ev} discord={discord} showRequest={isAdmin} onOpenRequest={onOpenRequest} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!emptySection && data && <Pager page={page} pages={data.pages} onPage={setPage} />}
    </Panel>
  )
}

function ActionRow({
  event,
  discord,
  showRequest,
  onOpenRequest,
}: {
  event: SiteAction
  discord: boolean
  showRequest: boolean
  onOpenRequest: (id: string) => void
}) {
  const lines = beforeAfterLines(event.details)
  const entries = otherDetailEntries(event)
  const count = lines.length + entries.length
  return (
    <tr>
      <td className={cn(CELL, "whitespace-nowrap tabular-nums")}>
        <time dateTime={event.occurred_at}>{formatAuditDate(event.occurred_at)}</time>
      </td>
      <td className={CELL}>{discord ? (event.channel_name ? `#${event.channel_name}` : "—") : sectionOf(event.action)}</td>
      <td className={CELL}>
        <span className="flex flex-wrap items-center gap-1.5">
          <span>{eventActionLabel(event)}</span>
          {!event.success && <Chip color="#FF5A5A">{event.details.refus ? "refusée" : "échec"}</Chip>}
        </span>
      </td>
      <td className={CELL}>{event.actor_name ?? event.actor_id ?? "—"}</td>
      <td className={CELL}>{event.target_name ?? event.target_id ?? "—"}</td>
      <td className={cn(CELL, "min-w-56")}>
        {count === 0 ? (
          "—"
        ) : (
          <details>
            <summary className="cursor-pointer text-muted hover:text-fg">Détail ({count})</summary>
            <div className="mt-2 grid gap-1.5">
              {lines.map(l => (
                <p key={l} className="m-0 break-words whitespace-pre-wrap">
                  {l}
                </p>
              ))}
              <dl className="m-0 grid gap-1.5">
                {entries.map((d, i) => (
                  <div key={i}>
                    <dt className="text-xs text-muted">{d.label}</dt>
                    <dd className="m-0 break-words whitespace-pre-wrap">{d.value}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </details>
        )}
        {showRequest && event.request_id && (
          <button
            type="button"
            onClick={() => onOpenRequest(event.request_id as string)}
            className="mt-1 block text-xs font-semibold text-violet underline underline-offset-2"
          >
            requête
          </button>
        )}
      </td>
    </tr>
  )
}

/* ───────────────────────────── Requêtes ───────────────────────────── */

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
const STATUSES = ["2xx", "3xx", "4xx", "5xx"]

type RequestDrafts = { q: string; user: string; route: string }

function statusClass(status: number): string {
  if (status >= 500) return "text-orange font-semibold"
  if (status >= 400) return "text-gold font-semibold"
  return "text-muted"
}

function RequestsTab({ initialRequestId }: { initialRequestId?: string }) {
  const ids = useId()
  const [filters, setFilters] = useState<SiteRequestFilters>({ requestId: initialRequestId })
  const [page, setPage] = useState(1)
  const [drafts, setDrafts] = useState<RequestDrafts>({ q: "", user: "", route: "" })
  const [loaded, setLoaded] = useState<{ status: "ok"; page: SiteRequestsPage } | { status: "error"; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    api.admin
      .journalRequests(filters, page)
      .then(p => {
        if (!alive) return
        if (page > p.pages) setPage(Math.max(1, p.pages))
        else setLoaded({ status: "ok", page: p })
      })
      .catch(e => alive && setLoaded({ status: "error", text: adminErrorText(e) }))
    return () => {
      alive = false
    }
  }, [filters, page])

  const set = (patch: Partial<SiteRequestFilters>) => {
    setFilters(f => ({ ...f, ...patch }))
    setPage(1)
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    set({ q: orUndefined(drafts.q), user: orUndefined(drafts.user), route: orUndefined(drafts.route) })
  }

  const data = loaded?.status === "ok" ? loaded.page : null
  const titleId = `${ids}-title`

  return (
    <Panel as="section" aria-labelledby={titleId} className="grid gap-4">
      <Header id={titleId} title={`Requêtes${data ? ` (${data.total})` : ""}`} csv={journalRequestsCsvUrl(filters)} />

      {filters.requestId && (
        <p className="m-0 flex flex-wrap items-center gap-2 text-sm text-muted">
          Filtré sur la requête <code className="text-fg">{filters.requestId}</code>
          <Button size="sm" variant="ghost" onClick={() => set({ requestId: undefined })}>
            Voir toutes les requêtes
          </Button>
        </p>
      )}

      <form onSubmit={submit} aria-label="Filtres des requêtes" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Field id={`${ids}-method`} label="Méthode">
          <select id={`${ids}-method`} className={SMALL_FIELD} value={filters.method ?? ""} onChange={e => set({ method: e.target.value || undefined })}>
            <option value="">Toutes</option>
            {METHODS.map(m => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </Field>
        <Field id={`${ids}-status`} label="Statut">
          <select id={`${ids}-status`} className={SMALL_FIELD} value={filters.status ?? ""} onChange={e => set({ status: e.target.value || undefined })}>
            <option value="">Tous</option>
            {STATUSES.map(s => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </Field>
        <Field id={`${ids}-route`} label="Route">
          <input id={`${ids}-route`} className={SMALL_FIELD} value={drafts.route} placeholder="/admin/…" onChange={e => setDrafts(d => ({ ...d, route: e.target.value }))} />
        </Field>
        <Field id={`${ids}-user`} label="Auteur">
          <input id={`${ids}-user`} className={SMALL_FIELD} value={drafts.user} placeholder="Nom ou ID" onChange={e => setDrafts(d => ({ ...d, user: e.target.value }))} />
        </Field>
        <Field id={`${ids}-from`} label="Du">
          <input id={`${ids}-from`} type="date" className={SMALL_FIELD} value={filters.from ?? ""} max={filters.to} onChange={e => set({ from: e.target.value || undefined })} />
        </Field>
        <Field id={`${ids}-to`} label="Au">
          <input id={`${ids}-to`} type="date" className={SMALL_FIELD} value={filters.to ?? ""} min={filters.from} onChange={e => set({ to: e.target.value || undefined })} />
        </Field>
        <Field id={`${ids}-q`} label="Rechercher" className="col-span-2">
          <input id={`${ids}-q`} type="search" className={SMALL_FIELD} value={drafts.q} placeholder="Chemin ou route…" onChange={e => setDrafts(d => ({ ...d, q: e.target.value }))} />
        </Field>
        <label className="flex items-center gap-2 self-end py-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-violet"
            checked={filters.failed ?? false}
            onChange={e => set({ failed: e.target.checked || undefined })}
          />
          Échecs seulement
        </label>
        <Button type="submit" size="sm" variant="ghost" className="self-end">
          Appliquer
        </Button>
      </form>

      {!loaded && <p className="m-0 text-sm text-muted">Chargement…</p>}
      {loaded?.status === "error" && (
        <p role="alert" className="m-0 text-sm text-orange">
          {loaded.text}
        </p>
      )}
      {data && data.requests.length === 0 && <p className="m-0 text-sm text-muted">Aucune requête pour ces filtres.</p>}
      {data && data.requests.length > 0 && (
        <div role="region" aria-labelledby={titleId} tabIndex={0} className="overflow-x-auto rounded-xl border border-line">
          <table className="w-full border-collapse text-left text-sm">
            <caption className="sr-only">
              Requêtes du site, page {data.page} sur {data.pages}
            </caption>
            <thead className="text-xs text-muted">
              <tr>
                {["Date (Europe/Paris)", "Méthode", "Chemin", "Statut", "Durée", "Auteur", "Détail"].map(h => (
                  <th key={h} scope="col" className="border-b border-line px-3 py-2 font-semibold whitespace-nowrap">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.requests.map(r => (
                <RequestRow key={r.id} request={r} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pager page={page} pages={data.pages} onPage={setPage} />}
    </Panel>
  )
}

function RequestRow({ request: r }: { request: SiteRequest }) {
  return (
    <tr>
      <td className={cn(CELL, "whitespace-nowrap tabular-nums")}>
        <time dateTime={r.occurred_at}>{formatAuditDate(r.occurred_at)}</time>
      </td>
      <td className={CELL}>{r.method}</td>
      <td className={cn(CELL, "break-all")}>
        {r.path}
        {r.query ? `?${r.query}` : ""}
      </td>
      <td className={cn(CELL, "tabular-nums", statusClass(r.status))}>{r.status}</td>
      <td className={cn(CELL, "whitespace-nowrap tabular-nums")}>{r.duration_ms} ms</td>
      <td className={CELL}>{r.user_name ?? r.user_id ?? "—"}</td>
      <td className={cn(CELL, "min-w-56")}>
        <details>
          <summary className="cursor-pointer text-muted hover:text-fg">Détail</summary>
          <dl className="m-0 mt-2 grid gap-1.5">
            <div>
              <dt className="text-xs text-muted">IP</dt>
              <dd className="m-0 break-words">{r.ip ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">User-agent</dt>
              <dd className="m-0 break-words">{r.user_agent ?? "—"}</dd>
            </div>
            {r.route && (
              <div>
                <dt className="text-xs text-muted">Route</dt>
                <dd className="m-0 break-words">{r.route}</dd>
              </div>
            )}
            <div>
              <dt className="text-xs text-muted">Corps (masqué)</dt>
              <dd className="m-0">{r.body ? <pre className="m-0 overflow-x-auto text-xs whitespace-pre-wrap">{JSON.stringify(r.body, null, 2)}</pre> : "—"}</dd>
            </div>
          </dl>
        </details>
      </td>
    </tr>
  )
}
