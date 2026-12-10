import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import type { AdminTicketType } from "@/lib/api/types"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  const admin = Object.fromEntries(
    ["createTicketType", "updateTicketType", "deleteTicketType", "refreshTicketPanel", "ticketTypes"].map(n => [n, vi.fn()]),
  )
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { TicketTypesEditor } from "@/components/admin/ticket-types-editor"

const a = client.api.admin
const click = async (el: HTMLElement) => {
  await act(async () => {
    fireEvent.click(el)
  })
}
const confirm = async () => {
  await act(async () => {
    await new Promise(r => setTimeout(r, 450))
  })
  await click(screen.getByRole("button", { name: "Confirmer" }))
}

const support: AdminTicketType = {
  id: 1, slug: "support", label: "Support", emoji: "🛠️", description: "Un souci", prefix: "support",
  position: 1, enabled: true,
  fields: [
    { label: "Sujet", required: true, long: false, placeholder: null },
    { label: "Description", required: true, long: true, placeholder: "Détaille" },
  ],
}
const autre: AdminTicketType = { ...support, id: 2, slug: "autre", label: "Autre", position: 2, enabled: false, fields: [support.fields[0]] }

beforeEach(() => {
  Object.values(a).forEach(f => f.mockReset())
  a.updateTicketType.mockResolvedValue({ id: 1, panel_refreshed: true })
  a.createTicketType.mockResolvedValue({ id: 9, panel_refreshed: true })
  a.deleteTicketType.mockResolvedValue({ id: 1, panel_refreshed: true })
  a.refreshTicketPanel.mockResolvedValue({ panel_refreshed: true })
  a.ticketTypes.mockResolvedValue({ types: [support, autre] })
})
afterEach(cleanup)

const row = (name: string) => screen.getByRole("group", { name })

describe("TicketTypesEditor", () => {
  it("liste les types, les désactivés compris, avec leurs champs", () => {
    render(<TicketTypesEditor types={[support, autre]} />)
    expect(row("Type Support")).toBeTruthy()
    expect(row("Type Autre")).toBeTruthy()
    expect((within(row("Type Autre")).getByLabelText("Actif") as HTMLInputElement).checked).toBe(false)
    expect(within(row("Type Support")).getAllByLabelText("Nom du champ")).toHaveLength(2)
  })

  it("enregistre un type modifié (sans le slug) et confirme la mise à jour du panneau", async () => {
    render(<TicketTypesEditor types={[support, autre]} />)
    const r = row("Type Support")
    fireEvent.change(within(r).getByLabelText("Nom"), { target: { value: "Aide" } })
    await click(within(r).getByRole("button", { name: "Enregistrer" }))
    expect(a.updateTicketType).toHaveBeenCalledTimes(1)
    const [id, body] = a.updateTicketType.mock.calls[0]
    expect(id).toBe(1)
    expect(body.label).toBe("Aide")
    expect(body.fields).toHaveLength(2)
    expect("slug" in body).toBe(false)
    expect(screen.getByRole("status").textContent).toMatch(/panneau Discord est à jour/)
  })

  it("signale quand le panneau n'a pas pu être mis à jour", async () => {
    a.updateTicketType.mockResolvedValue({ id: 1, panel_refreshed: false })
    render(<TicketTypesEditor types={[support]} />)
    await click(within(row("Type Support")).getByRole("button", { name: "Enregistrer" }))
    expect(screen.getByRole("status").textContent).toMatch(/panneau Discord n’a pas pu être mis à jour/)
  })

  it("ajoute et retire un champ, jusqu'à 5", async () => {
    render(<TicketTypesEditor types={[support]} />)
    const r = row("Type Support")
    for (let i = 0; i < 5; i++) {
      const add = within(r).queryByRole("button", { name: "Ajouter un champ" })
      if (add) await click(add)
    }
    expect(within(r).getAllByLabelText("Nom du champ")).toHaveLength(5)
    expect(within(r).queryByRole("button", { name: "Ajouter un champ" })).toBeNull()
    await click(within(r).getAllByRole("button", { name: "Retirer le champ" })[0])
    expect(within(r).getAllByLabelText("Nom du champ")).toHaveLength(4)
  })

  it("empêche d'enregistrer un type sans champ ou sans nom", async () => {
    render(<TicketTypesEditor types={[autre]} />)
    const r = row("Type Autre")
    await click(within(r).getByRole("button", { name: "Retirer le champ" }))
    await click(within(r).getByRole("button", { name: "Enregistrer" }))
    expect(a.updateTicketType).not.toHaveBeenCalled()
    expect(screen.getByRole("alert").textContent).toMatch(/au moins un champ/)
  })

  it("crée un type : slug, nom et un champ au minimum", async () => {
    render(<TicketTypesEditor types={[support]} />)
    await click(screen.getByRole("button", { name: "Nouveau type" }))
    const r = row("Nouveau type")
    fireEvent.change(within(r).getByLabelText("Identifiant"), { target: { value: "bug" } })
    fireEvent.change(within(r).getByLabelText("Nom"), { target: { value: "Bug" } })
    fireEvent.change(within(r).getByLabelText("Nom du champ"), { target: { value: "Quoi ?" } })
    await click(within(r).getByRole("button", { name: "Créer" }))
    expect(a.createTicketType).toHaveBeenCalledTimes(1)
    const body = a.createTicketType.mock.calls[0][0]
    expect(body.slug).toBe("bug")
    expect(body.prefix).toBe("bug")
    expect(body.fields[0].label).toBe("Quoi ?")
    expect(a.ticketTypes).toHaveBeenCalled()
  })

  it("refuse un identifiant invalide sans appeler l'API", async () => {
    render(<TicketTypesEditor types={[]} />)
    await click(screen.getByRole("button", { name: "Nouveau type" }))
    const r = row("Nouveau type")
    fireEvent.change(within(r).getByLabelText("Identifiant"), { target: { value: "Pas Valide" } })
    fireEvent.change(within(r).getByLabelText("Nom"), { target: { value: "X" } })
    fireEvent.change(within(r).getByLabelText("Nom du champ"), { target: { value: "Q" } })
    await click(within(r).getByRole("button", { name: "Créer" }))
    expect(a.createTicketType).not.toHaveBeenCalled()
    expect(screen.getByRole("alert").textContent).toMatch(/identifiant/i)
  })

  it("supprime après confirmation, puis recharge la liste", async () => {
    a.ticketTypes.mockResolvedValue({ types: [autre] })
    render(<TicketTypesEditor types={[support, autre]} />)
    await click(within(row("Type Support")).getByRole("button", { name: "Supprimer" }))
    await confirm()
    expect(a.deleteTicketType).toHaveBeenCalledWith(1)
    expect(screen.queryByRole("group", { name: "Type Support" })).toBeNull()
  })

  it("409 à la suppression : affiche le conseil de désactiver", async () => {
    a.deleteTicketType.mockRejectedValue(new client.ApiError(409, "Des tickets utilisent ce type : désactive-le plutôt."))
    render(<TicketTypesEditor types={[support]} />)
    await click(within(row("Type Support")).getByRole("button", { name: "Supprimer" }))
    await confirm()
    expect(screen.getByRole("alert").textContent).toMatch(/désactive-le plutôt/)
    expect(screen.getByRole("group", { name: "Type Support" })).toBeTruthy()
  })

  it("republie le panneau à la demande", async () => {
    render(<TicketTypesEditor types={[support]} />)
    await click(screen.getByRole("button", { name: "Mettre à jour le panneau Discord" }))
    expect(a.refreshTicketPanel).toHaveBeenCalled()
    expect(screen.getByRole("status").textContent).toMatch(/panneau Discord est à jour/)
  })

  it("liste illisible (null) : message, pas d'éditeur", () => {
    render(<TicketTypesEditor types={null} />)
    expect(screen.getByText(/types de tickets sont injoignables/).textContent).toContain(CRASH_MESSAGE)
    expect(screen.queryByRole("button", { name: "Nouveau type" })).toBeNull()
  })
})
