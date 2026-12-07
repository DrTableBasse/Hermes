import { PERMISSION_GROUPS, type SitePermission } from "./permissions"

/** Rôle tel que l'aperçu le voit : `locked` = motif de verrou de la grille (`null` : modifiable). */
export interface BatchRole {
  id: string
  name: string
  permissions: readonly string[]
  locked: string | null
}

export interface BatchActor {
  is_owner: boolean
  permissions: readonly string[]
}

export type BatchMode = "add" | "replace"

export interface BatchPreview {
  id: string
  name: string
  status: "changed" | "unchanged" | "refused"
  added: string[]
  removed: string[]
  reason: string | null
}

const group = (label: string) => PERMISSION_GROUPS.find(g => g.label === label)?.permissions ?? []

/** Préréglages composés à partir du catalogue (groupes d'affichage) ; l'utilisateur ajuste ensuite. */
export const PRESETS: ReadonlyArray<{ label: string; permissions: readonly SitePermission[] }> = [
  { label: "Modération", permissions: group("Modération") },
  { label: "Animation", permissions: ["events.manage", "quests.manage", "games.manage", "streamers.manage"] },
  { label: "Contenu", permissions: ["articles.write", "articles.publish", "gallery.manage", "content.edit"] },
  { label: "Tout décocher", permissions: [] },
]

/**
 * Ce que l'application ferait, rôle par rôle. Même règle que `check_escalation` de web-api
 * (qui reste l'autorité) : seuls les droits qui changent doivent être détenus par l'acteur.
 */
export function previewBatch(
  roles: readonly BatchRole[],
  wanted: readonly string[],
  mode: BatchMode,
  actor: BatchActor,
): BatchPreview[] {
  return roles.map(role => {
    const before = new Set(role.permissions)
    const after = mode === "add" ? new Set([...before, ...wanted]) : new Set(wanted)
    const added = [...after].filter(k => !before.has(k)).sort()
    const removed = [...before].filter(k => !after.has(k)).sort()
    const base = { id: role.id, name: role.name, added, removed }
    if (role.locked) return { ...base, status: "refused", reason: role.locked }
    const lacking = [...added, ...removed].filter(k => !actor.is_owner && !actor.permissions.includes(k)).sort()
    if (lacking.length) {
      return { ...base, status: "refused", reason: `Droits que vous n’avez pas : ${lacking.join(", ")}` }
    }
    return { ...base, status: added.length || removed.length ? "changed" : "unchanged", reason: null }
  })
}
