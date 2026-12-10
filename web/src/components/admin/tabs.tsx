"use client"

import { useSearchParams } from "next/navigation"
import { useEffect, useState } from "react"
import { cn } from "@/lib/cn"

/** Onglets connus, le premier étant celui par défaut. */
const IDS = ["reglages", "cas", "journal", "rapport"] as const
export type TabId = (typeof IDS)[number]

/** Onglet demandé par `?onglet=` ; `null` hors du routeur (rien à masquer). */
function useTab(): TabId | null {
  const params = useSearchParams()
  if (!params) return null
  return IDS.find(id => id === params.get("onglet")) ?? IDS[0]
}

const DECIDED = "admin:tranche"

/** Un cas vient d'être tranché : le compteur de l'onglet diminue sans recharger la page. */
export const decided = () => window.dispatchEvent(new Event(DECIDED))

export function AdminTabs({ tabs }: { tabs: { id: TabId; label: string; count?: number }[] }) {
  const current = useTab()
  const [done, setDone] = useState(0)
  useEffect(() => {
    const add = () => setDone(n => n + 1)
    window.addEventListener(DECIDED, add)
    return () => window.removeEventListener(DECIDED, add)
  }, [])
  return (
    <nav aria-label="Onglets de la page" className="flex gap-6 overflow-x-auto border-b border-line">
      {tabs.map(t => (
        // Pas de `Link` : tout le contenu est déjà là, recharger la page serveur serait lent et risqué.
        <a
          key={t.id}
          href={`?onglet=${t.id}`}
          onClick={e => {
            if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return
            e.preventDefault()
            window.history.pushState(null, "", `?onglet=${t.id}`)
          }}
          aria-current={current === t.id ? "page" : undefined}
          className={cn(
            "shrink-0 border-b-2 py-2.5 text-sm font-semibold whitespace-nowrap",
            current === t.id ? "border-violet text-fg" : "border-transparent text-muted hover:text-fg",
          )}
        >
          {t.count !== undefined && t.count > done ? `${t.label} (${t.count - done})` : t.label}
        </a>
      ))}
    </nav>
  )
}

/** Contenu d'un onglet : reste monté quand il est masqué, les saisies en cours sont gardées. */
export function TabPane({ id, children }: { id: TabId; children: React.ReactNode }) {
  const current = useTab()
  return (
    <div hidden={current !== null && current !== id} className="[&:not([hidden])]:grid [&:not([hidden])]:gap-6">
      {children}
    </div>
  )
}
