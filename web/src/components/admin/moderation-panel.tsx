"use client"

import { useSearchParams } from "next/navigation"
import { Suspense, useEffect, useRef, useState } from "react"
import type { UserSearchResult } from "@/lib/api/types"
import { filtersFromParams, filtersToParams } from "@/lib/audit"
import { AuditJournal } from "./audit-journal"
import { MemberInspector } from "./member-inspector"
import { ModerationActions } from "./moderation-actions"
import { AdminTabs, showTab, TabPane, useCurrentTab } from "./tabs"
import { WarnsList } from "./warns-list"

/** Modération : sanction, fiche d'un membre, sanctions du serveur, journal. */
/** Ancre de la fiche membre (une seule par page) : cible des liens du journal. */
const INSPECTOR_ID = "fiche-membre"

/**
 * `canAct` faux (droit `moderation.act` absent) : consultation seule, aucune action de sanction.
 * `canManageRoles` (droit `members.roles`) : la fiche d'un membre permet de lui donner ou retirer un rôle.
 */
export function ModerationPanel({ canAct, canManageRoles = false }: { canAct: boolean; canManageRoles?: boolean }) {
  const [target, setTarget] = useState<UserSearchResult | null>(null)
  // Membre ouvert dans la fiche : choisi dans la fiche ou depuis un lien du journal.
  const [inspected, setInspected] = useState<UserSearchResult | null>(null)
  // Incrémenté après chaque sanction : la fiche, la liste et le journal se relisent.
  const [revision, setRevision] = useState(0)
  // Un clic dans le journal (et lui seul) amène la fiche à l'écran.
  const [jump, setJump] = useState(0)
  // Un lien vers le journal filtré (sans `onglet`) ouvre le journal ; figé à l'arrivée, vider un filtre n'en sort pas.
  const params = useSearchParams()
  const [fallback] = useState(() => {
    const { filters, page } = filtersFromParams(new URLSearchParams(params?.toString()))
    return filtersToParams(filters, page).toString() ? "journal" : "sanctions"
  })

  function inspect(member: UserSearchResult) {
    setInspected(member)
    setJump(n => n + 1)
    if (params) showTab("sanctions")
  }

  return (
    <AdminTabs
      fallback={fallback}
      tabs={[
        { id: "sanctions", label: "Sanctions" },
        { id: "journal", label: "Journal" },
      ]}
    >
      <TabPane id="sanctions">
      <ShowInspector jump={jump} />
      {canAct ? (
        <ModerationActions target={target} onTarget={setTarget} onDone={() => setRevision(r => r + 1)} />
      ) : (
        <p className="text-sm text-muted">Vous pouvez consulter la modération, pas sanctionner.</p>
      )}
      <div className="grid gap-6 lg:grid-cols-2">
        <MemberInspector
          id={INSPECTOR_ID}
          member={inspected}
          onMember={setInspected}
          refreshKey={revision}
          onSanction={canAct ? setTarget : undefined}
          canManageRoles={canManageRoles}
        />
        <WarnsList refreshKey={revision} canAct={canAct} />
      </div>
      </TabPane>
      <TabPane id="journal">
      <Suspense>
        <AuditJournal key={revision} onInspect={inspect} inspectorId={INSPECTOR_ID} />
      </Suspense>
      </TabPane>
    </AdminTabs>
  )
}

/** Membre choisi dans le journal : la fiche, masquée au moment du clic, est amenée à l'écran une fois visible. */
function ShowInspector({ jump }: { jump: number }) {
  const tab = useCurrentTab()
  const done = useRef(0)
  useEffect(() => {
    if (tab !== "sanctions" || done.current === jump) return
    done.current = jump
    const card = document.getElementById(INSPECTOR_ID)
    card?.scrollIntoView?.({ block: "start" })
    card?.focus({ preventScroll: true })
  }, [tab, jump])
  return null
}
