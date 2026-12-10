"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { useState } from "react"
import { cn } from "@/lib/cn"
import { allowedFamilies } from "@/lib/admin-sections"

/**
 * Barre latérale de l'administration : les sections que `permissions` (droits effectifs de la session)
 * ouvrent, rangées par familles ; la page courante est marquée `aria-current`. Sous 900 px, la liste
 * se range derrière un bouton « Menu ».
 */
export function AdminNav({ permissions }: { permissions: readonly string[] }) {
  const pathname = (usePathname() ?? "").replace(/^\/fr(?=\/|$)/, "") || "/"
  // Page sur laquelle le menu a été ouvert : changer de page le referme.
  const [openedOn, setOpenedOn] = useState<string | null>(null)
  if (openedOn !== null && openedOn !== pathname) setOpenedOn(null)
  const open = openedOn === pathname
  return (
    <nav aria-label="Administration" className="grid gap-3 min-[900px]:rounded-2xl min-[900px]:bg-panel min-[900px]:p-3">
      <button
        type="button"
        aria-expanded={open}
        aria-controls="admin-menu"
        onClick={() => setOpenedOn(open ? null : pathname)}
        className="justify-self-start rounded-xl border border-line px-4 py-2 text-sm font-semibold min-[900px]:hidden"
      >
        Menu
      </button>
      <div id="admin-menu" className={cn("gap-4 min-[900px]:grid", open ? "grid" : "hidden")}>
        {allowedFamilies(permissions).map(family => (
          <div key={family.label} className="grid gap-0.5">
            <p aria-hidden="true" className="m-0 px-3 pb-1 text-xs font-semibold text-fg">
              {family.label}
            </p>
            <ul aria-label={family.label} className="m-0 grid list-none gap-0.5 p-0">
              {family.sections.map(s => {
                const current = s.href === "/admin" ? pathname === "/admin" : pathname.startsWith(s.href)
                return (
                  <li key={s.href}>
                    <Link
                      href={s.href}
                      prefetch={false}
                      onClick={() => setOpenedOn(null)}
                      aria-current={current ? "page" : undefined}
                      className={cn(
                        "block rounded-lg px-3 py-1.5 text-sm",
                        current ? "bg-violet/15 font-semibold text-violet" : "text-muted hover:text-fg",
                      )}
                    >
                      {s.label}
                    </Link>
                  </li>
                )
              })}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  )
}
