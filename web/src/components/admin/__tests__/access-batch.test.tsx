import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AccessRole } from "@/lib/api/types"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return { api: { admin: { putAccessBatch: vi.fn(), putAccess: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { AccessManager } from "@/components/admin/access-manager"

const put = client.api.admin.putAccessBatch
const role = (id: string, name: string, position: number, permissions: string[] = []): AccessRole => ({
  id, name, color: 0, position, managed: false, permissions, editable: position < 5,
})
const ROLES = [role("1", "Chef", 9), role("2", "Modo", 3, ["tickets.manage"]), role("3", "Membre", 1)]
const actor = { top_position: 5, is_owner: false, permissions: ["moderation.view", "moderation.act", "moderation.content", "tickets.manage"] }

const click = async (el: HTMLElement) => {
  await act(async () => {
    fireEvent.click(el)
  })
}
const open = async () => {
  render(<AccessManager roles={ROLES} actor={actor} adminRoleId={null} />)
  await click(screen.getByRole("button", { name: "Configurer un groupe de rôles" }))
  return within(document.getElementById(screen.getByRole("button", { name: "Configurer un groupe de rôles" }).getAttribute("aria-controls")!)!)
}

beforeEach(() => put.mockReset())
afterEach(cleanup)

describe("AccessBatch", () => {
  it("le bouton annonce son état et le panneau est masqué au départ", () => {
    render(<AccessManager roles={ROLES} actor={actor} adminRoleId={null} />)
    const b = screen.getByRole("button", { name: "Configurer un groupe de rôles" })
    expect(b.getAttribute("aria-expanded")).toBe("false")
    expect(document.getElementById(b.getAttribute("aria-controls")!)!.hidden).toBe(true)
  })

  it("la recherche filtre les rôles et les rôles verrouillés ne se cochent pas", async () => {
    const panel = await open()
    expect((panel.getByRole("checkbox", { name: /Chef/ }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(panel.getByLabelText("Rechercher un rôle"), { target: { value: "mem" } })
    expect(panel.queryByRole("checkbox", { name: /Modo/ })).toBeNull()
    expect((panel.getByRole("checkbox", { name: /Membre/ }) as HTMLInputElement).disabled).toBe(false)
  })

  it("un préréglage coche ses droits, hors ceux que l'acteur n'a pas", async () => {
    const panel = await open()
    await click(panel.getByRole("button", { name: "Modération" }))
    expect((panel.getByRole("checkbox", { name: "Sanctionner (avertir, exclure, bannir)" }) as HTMLInputElement).checked).toBe(true)
    await click(panel.getByRole("button", { name: "Tout décocher" }))
    expect((panel.getByRole("checkbox", { name: "Sanctionner (avertir, exclure, bannir)" }) as HTMLInputElement).checked).toBe(false)
  })

  it("aperçu par rôle, rien n'est envoyé avant la confirmation, qui nomme le nombre de rôles", async () => {
    put.mockResolvedValue({
      results: [
        { id: "2", name: "Modo", status: "changed", permissions: ["moderation.view", "tickets.manage"], added: ["moderation.view"], removed: [], error: null },
        { id: "3", name: "Membre", status: "changed", permissions: ["moderation.view"], added: ["moderation.view"], removed: [], error: null },
      ],
    })
    const panel = await open()
    await click(panel.getByRole("checkbox", { name: /Modo/ }))
    await click(panel.getByRole("checkbox", { name: /Membre/ }))
    await click(panel.getByRole("checkbox", { name: "Voir la modération et le journal" }))
    expect(panel.getAllByText(/Ajoutés : Voir la modération et le journal/).length).toBe(2)
    expect(put).not.toHaveBeenCalled()
    await click(panel.getByRole("button", { name: "Appliquer…" }))
    expect(put).not.toHaveBeenCalled()
    expect(panel.getByRole("alert").textContent).toContain("2 rôles")
    await click(panel.getByRole("button", { name: "Confirmer pour 2 rôles" }))
    expect(put).toHaveBeenCalledWith(["2", "3"], ["moderation.view"], "add")
    expect(panel.getByText(/2 rôles modifiés sur 2/)).toBeTruthy()
  })

  it("le mode Remplacer est transmis et montre les droits retirés", async () => {
    put.mockResolvedValue({ results: [] })
    const panel = await open()
    await click(panel.getByRole("checkbox", { name: /Modo/ }))
    await click(panel.getByRole("radio", { name: "Remplacer les droits" }))
    expect(panel.getByText(/Retirés : Gérer les tickets/)).toBeTruthy()
    await click(panel.getByRole("button", { name: "Appliquer…" }))
    await click(panel.getByRole("button", { name: /Confirmer pour 1 rôle/ }))
    expect(put).toHaveBeenCalledWith(["2"], [], "replace")
  })

  it("rapporte les refus par rôle sans les masquer", async () => {
    put.mockResolvedValue({
      results: [
        { id: "2", name: "Modo", status: "refused", permissions: [], added: [], removed: [], error: "Non" },
        { id: "3", name: "Membre", status: "changed", permissions: ["moderation.view"], added: [], removed: [], error: null },
      ],
    })
    const panel = await open()
    await click(panel.getByRole("checkbox", { name: /Modo/ }))
    await click(panel.getByRole("checkbox", { name: /Membre/ }))
    await click(panel.getByRole("checkbox", { name: "Voir la modération et le journal" }))
    await click(panel.getByRole("button", { name: "Appliquer…" }))
    await click(panel.getByRole("button", { name: /Confirmer/ }))
    expect(panel.getByText(/Modo : Refusé \(Non\)/)).toBeTruthy()
    expect(panel.getByText(/1 rôle modifié sur 2/)).toBeTruthy()
  })

  it("Appliquer est désactivé quand rien ne changerait", async () => {
    const panel = await open()
    await click(panel.getByRole("checkbox", { name: /Membre/ }))
    expect((panel.getByRole("button", { name: "Appliquer…" }) as HTMLButtonElement).disabled).toBe(true)
  })
})
