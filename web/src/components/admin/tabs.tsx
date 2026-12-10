"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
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

export function AdminTabs({ tabs }: { tabs: { id: TabId; label: string }[] }) {
  const current = useTab()
  return (
    <nav aria-label="Onglets de la page" className="flex gap-6 overflow-x-auto border-b border-line">
      {tabs.map(t => (
        <Link
          key={t.id}
          href={`?onglet=${t.id}`}
          prefetch={false}
          scroll={false}
          aria-current={current === t.id ? "page" : undefined}
          className={cn(
            "shrink-0 border-b-2 py-2.5 text-sm font-semibold whitespace-nowrap",
            current === t.id ? "border-violet text-fg" : "border-transparent text-muted hover:text-fg",
          )}
        >
          {t.label}
        </Link>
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
