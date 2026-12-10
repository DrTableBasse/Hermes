import type { SitePermission } from "@/lib/permissions"

/**
 * Sections de l'administration et droit exigé par chacune (celui des routes web-api qu'elle lit).
 * `alsoBy` : autres droits qui ouvrent aussi la section (n'importe lequel suffit).
 * Module neutre (ni client ni serveur) : importable par les pages serveur comme par la navigation client.
 */
export const ADMIN_SECTIONS = [
  { href: "/admin", label: "Vue d’ensemble", permission: "admin.view" },
  { href: "/admin/reglages", label: "Réglages", permission: "settings.manage" },
  { href: "/admin/moderation", label: "Modération", permission: "moderation.view" },
  { href: "/admin/automod", label: "Automod", permission: "moderation.view" },
  { href: "/admin/commandes", label: "Commandes", permission: "settings.manage" },
  { href: "/admin/quetes", label: "Quêtes", permission: "quests.manage" },
  { href: "/admin/tickets", label: "Tickets", permission: "tickets.manage" },
  { href: "/admin/boutique", label: "Boutique", permission: "settings.manage", alsoBy: ["moderation.view"] },
  { href: "/admin/galerie", label: "Galerie", permission: "gallery.manage" },
  { href: "/admin/etat-major", label: "État-major", permission: "content.edit" },
  { href: "/admin/jeux", label: "Jeux", permission: "games.manage" },
  { href: "/admin/evenements", label: "Événements", permission: "events.manage", alsoBy: ["settings.manage"] },
  { href: "/admin/streamers", label: "Streamers", permission: "streamers.manage" },
  { href: "/admin/contenus", label: "Contenus", permission: "content.edit" },
  { href: "/admin/analytique", label: "Analytique", permission: "analytics.view" },
  // `members.roles` seul : attribution en lot (R14) ; création, modification et suppression masquées.
  { href: "/admin/roles", label: "Rôles", permission: "roles.manage", alsoBy: ["members.roles"] },
  { href: "/admin/regles", label: "Règles", permission: "roles.manage" },
  { href: "/admin/salons", label: "Salons", permission: "channels.manage" },
  { href: "/admin/acces", label: "Accès", permission: "permissions.manage" },
  { href: "/admin/permissions", label: "Permissions", permission: "permissions.manage" },
  { href: "/admin/journal", label: "Journal du site", permission: "journal.view" },
] as const satisfies ReadonlyArray<{
  href: string
  label: string
  permission: SitePermission
  alsoBy?: readonly SitePermission[]
}>

export type AdminSection = (typeof ADMIN_SECTIONS)[number]

/** Familles de la barre latérale, dans l'ordre d'affichage ; chaque section appartient à une seule. */
export const ADMIN_FAMILIES: ReadonlyArray<{ label: string; hrefs: readonly AdminSection["href"][] }> = [
  { label: "Accueil", hrefs: ["/admin", "/admin/analytique"] },
  { label: "Modération", hrefs: ["/admin/moderation", "/admin/automod", "/admin/tickets", "/admin/galerie"] },
  { label: "Communauté", hrefs: ["/admin/quetes", "/admin/evenements", "/admin/boutique", "/admin/jeux", "/admin/streamers"] },
  { label: "Site", hrefs: ["/admin/contenus", "/admin/etat-major"] },
  { label: "Serveur Discord", hrefs: ["/admin/salons", "/admin/roles", "/admin/regles", "/admin/commandes", "/admin/permissions"] },
  { label: "Système", hrefs: ["/admin/reglages", "/admin/acces", "/admin/journal"] },
]

/** Familles avec les seules sections que ces droits ouvrent ; une famille vide disparaît. */
export function allowedFamilies(permissions: readonly string[]): { label: string; sections: AdminSection[] }[] {
  const allowed = new Map(allowedSections(permissions).map(s => [s.href as string, s]))
  return ADMIN_FAMILIES.map(f => ({ label: f.label, sections: f.hrefs.flatMap(href => allowed.get(href) ?? []) }))
    .filter(f => f.sections.length > 0)
}

/** Droits dont l'un suffit à ouvrir la section. */
export function sectionPermissions(section: AdminSection): readonly SitePermission[] {
  return "alsoBy" in section ? [section.permission, ...section.alsoBy] : [section.permission]
}

/** Sections que ces droits ouvrent, dans l'ordre de la navigation. */
export function allowedSections(permissions: readonly string[]): AdminSection[] {
  const has = new Set(permissions)
  return ADMIN_SECTIONS.filter(s => sectionPermissions(s).some(p => has.has(p)))
}

/** Au moins une section de l'administration est ouverte (entrée « Admin » du menu, cadre /admin). */
export function hasAdminAccess(permissions: readonly string[]): boolean {
  return allowedSections(permissions).length > 0
}

/** Première section ouverte : cible du lien « Admin » (la vue d'ensemble exige `admin.view`). */
export function adminEntryHref(permissions: readonly string[]): string | null {
  return allowedSections(permissions)[0]?.href ?? null
}
