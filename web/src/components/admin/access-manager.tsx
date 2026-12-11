"use client"

import { useState } from "react"
import type { AccessBatchItem, AccessOverview, AccessRole } from "@/lib/api/types"
import { AccessBatch } from "./access-batch"
import { AccessGrid } from "./access-grid"
import { AdminTabs, TabPane } from "./tabs"

type Props = {
  roles: AccessRole[]
  actor: AccessOverview["actor"]
  adminRoleId: string | null
}

/** Grille des accès et configuration par groupe : un lot appliqué remet la grille à jour. */
export function AccessManager({ roles: initial, actor, adminRoleId }: Props) {
  const [roles, setRoles] = useState(initial)
  const [version, setVersion] = useState(0)

  function applied(results: AccessBatchItem[]) {
    const changed = new Map(results.filter(r => r.status === "changed").map(r => [r.id, r.permissions]))
    if (!changed.size) return
    setRoles(rs => rs.map(r => (changed.has(r.id) ? { ...r, permissions: changed.get(r.id) ?? r.permissions } : r)))
    setVersion(v => v + 1) // remonte la grille : ses cartes lisent leurs droits à l'initialisation
  }

  return (
    <AdminTabs
      tabs={[
        { id: "roles", label: "Rôle par rôle" },
        { id: "groupe", label: "Par groupe" },
      ]}
    >
      <TabPane id="roles">
        <AccessGrid key={version} roles={roles} actor={actor} adminRoleId={adminRoleId} />
      </TabPane>
      <TabPane id="groupe">
        <AccessBatch roles={roles} actor={actor} adminRoleId={adminRoleId} onApplied={applied} />
      </TabPane>
    </AdminTabs>
  )
}
