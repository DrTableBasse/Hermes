"use client"

import { useSearchParams } from "next/navigation"
import { createContext, useContext, useEffect, useState } from "react"
import { cn } from "@/lib/cn"

/** Adresse de l'onglet : les autres paramètres (filtres, page) sont gardés. */
const withTab = (search: string, id: string) => {
  const params = new URLSearchParams(search)
  params.set("onglet", id)
  return `?${params}`
}

/**
 * Change d'onglet sans recharger la page serveur : une entrée d'historique (`replace` : aucune, pour le parcours
 * au clavier). Rien si l'onglet est déjà dans l'adresse.
 */
export function showTab(id: string, replace = false) {
  if (new URLSearchParams(window.location.search).get("onglet") === id) return
  window.history[replace ? "replaceState" : "pushState"](null, "", withTab(window.location.search, id))
}

/** Apparence commune des onglets (liens des pages, onglets ARIA). */
export const tabClass = (active: boolean) =>
  cn(
    "shrink-0 border-b-2 px-0.5 py-2.5 text-sm font-semibold whitespace-nowrap",
    active ? "border-violet text-fg" : "border-transparent text-muted hover:text-fg",
  )

/** Onglet demandé par `?onglet=`, à défaut `fallback` ; l'état local sert hors du routeur. */
export function useUrlTab<T extends string>(ids: readonly T[], fallback: T = ids[0]): [T, (id: T, replace?: boolean) => void] {
  const params = useSearchParams()
  const [local, setLocal] = useState(fallback)
  const current = params ? (ids.find(id => id === params.get("onglet")) ?? fallback) : local
  const select = (id: T, replace?: boolean) => {
    setLocal(id)
    if (params && id !== current) showTab(id, replace)
  }
  return [current, select]
}

/** `null` : hors d'`AdminTabs` ou du routeur, rien n'est masqué. */
const Current = createContext<string | null>(null)
export const useCurrentTab = () => useContext(Current)

const DECIDED = "admin:tranche"

/** Un cas vient d'être tranché : le compteur de l'onglet diminue sans recharger la page. */
export const decided = () => window.dispatchEvent(new Event(DECIDED))

type Tab = { id: string; label: string; count?: number }

/** Barre d'onglets d'une page et leur contenu (`TabPane`). Un seul onglet : pas de barre. */
export function AdminTabs({ tabs, fallback, children }: { tabs: Tab[]; fallback?: string; children?: React.ReactNode }) {
  const params = useSearchParams()
  const current = params ? (tabs.find(t => t.id === params.get("onglet"))?.id ?? fallback ?? tabs[0]?.id ?? null) : null
  const [done, setDone] = useState(0)
  useEffect(() => {
    const add = () => setDone(n => n + 1)
    window.addEventListener(DECIDED, add)
    return () => window.removeEventListener(DECIDED, add)
  }, [])
  return (
    <Current value={current}>
      {tabs.length > 1 && (
        <nav aria-label="Onglets de la page" className="flex gap-6 overflow-x-auto border-b border-line">
          {tabs.map(t => {
            const href = withTab(params?.toString() ?? "", t.id)
            return (
              // Pas de `Link` : tout le contenu est déjà là, recharger la page serveur serait lent et risqué.
              <a
                key={t.id}
                href={href}
                onClick={e => {
                  if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return
                  e.preventDefault()
                  if (current !== t.id) showTab(t.id)
                }}
                aria-current={current === t.id ? "page" : undefined}
                className={tabClass(current === t.id)}
              >
                {t.count !== undefined && t.count > done ? `${t.label} (${t.count - done})` : t.label}
              </a>
            )
          })}
        </nav>
      )}
      {children}
    </Current>
  )
}

/** Contenu d'un onglet : reste monté quand il est masqué, les saisies en cours sont gardées. */
export function TabPane({ id, children }: { id: string; children: React.ReactNode }) {
  const current = useCurrentTab()
  return (
    <div hidden={current !== null && current !== id} className="[&:not([hidden])]:grid [&:not([hidden])]:grid-cols-[minmax(0,1fr)] [&:not([hidden])]:gap-6">
      {children}
    </div>
  )
}
