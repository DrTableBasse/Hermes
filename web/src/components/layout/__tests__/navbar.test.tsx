import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

vi.mock("next/navigation", () => ({ usePathname: () => "/" }))
vi.mock("@/lib/auth-client", () => ({
  authClient: {
    useSession: { listen: () => () => {}, get: () => null },
    signIn: { social: vi.fn() },
    signOut: vi.fn(),
  },
}))

import { Navbar } from "@/components/layout/navbar"

afterEach(cleanup)

describe("Navbar, menu mobile", () => {
  it("rend le focus au bouton du menu quand Échap ferme le panneau", () => {
    render(<Navbar inviteUrl={null} />)
    const trigger = screen.getByRole("button", { name: "Ouvrir le menu" })
    fireEvent.click(trigger)

    const link = screen.getAllByRole("link", { name: "Progression" }).at(-1)!
    link.focus()
    expect(document.activeElement).toBe(link)

    fireEvent.keyDown(document, { key: "Escape" })

    expect(trigger.getAttribute("aria-expanded")).toBe("false")
    expect(document.activeElement).toBe(trigger)
  })
})

describe("Navbar, écran très étroit", () => {
  it("le menu mobile reprend le lien d'invitation, masqué dans la barre", () => {
    render(<Navbar inviteUrl="https://discord.gg/x" />)
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir le menu" }))
    const links = screen.getAllByRole("link", { name: "Rejoindre Discord" })
    expect(links).toHaveLength(2)
    expect(links.every(l => l.getAttribute("href") === "https://discord.gg/x")).toBe(true)
  })
})
