import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { AdminNav } from "@/components/admin/admin-nav"
import { ADMIN_FAMILIES, ADMIN_SECTIONS } from "@/lib/admin-sections"

const path = vi.hoisted(() => ({ value: "/admin" }))
vi.mock("next/navigation", () => ({ usePathname: () => path.value }))

const ALL = [...new Set(ADMIN_SECTIONS.map(s => s.permission))]
const nav = () => screen.getByRole("navigation", { name: "Administration" })

beforeEach(() => {
  path.value = "/admin"
})
afterEach(cleanup)

describe("barre latérale de l’administration", () => {
  it("chaque section appartient à exactement une famille", () => {
    const hrefs = ADMIN_FAMILIES.flatMap(f => f.hrefs)
    expect([...hrefs].sort()).toEqual(ADMIN_SECTIONS.map(s => s.href).sort())
  })

  it("familles dans l’ordre, avec leurs pages", () => {
    render(<AdminNav permissions={ALL} />)
    expect(within(nav()).getAllByRole("list").map(l => l.getAttribute("aria-label"))).toEqual(
      ["Accueil", "Modération", "Communauté", "Site", "Serveur Discord", "Système"],
    )
    const moderation = within(nav()).getByRole("list", { name: "Modération" })
    expect(within(moderation).getAllByRole("link").map(a => a.textContent)).toEqual(["Modération", "Automod", "Tickets", "Galerie"])
  })

  it("famille sans aucune page autorisée : absente", () => {
    render(<AdminNav permissions={["tickets.manage"]} />)
    expect(within(nav()).getAllByRole("list").map(l => l.getAttribute("aria-label"))).toEqual(["Modération"])
  })

  it("petit écran : « Menu » ouvre la liste, qui se referme au changement de page", () => {
    const view = render(<AdminNav permissions={ALL} />)
    const menu = screen.getByRole("button", { name: "Menu" })
    expect(menu.getAttribute("aria-expanded")).toBe("false")
    fireEvent.click(menu)
    expect(menu.getAttribute("aria-expanded")).toBe("true")
    path.value = "/admin/tickets"
    view.rerender(<AdminNav permissions={ALL} />)
    expect(menu.getAttribute("aria-expanded")).toBe("false")
    // Revenir sur la page où il avait été ouvert (lien hors du menu) ne le rouvre pas.
    path.value = "/admin"
    view.rerender(<AdminNav permissions={ALL} />)
    expect(menu.getAttribute("aria-expanded")).toBe("false")
  })
})
