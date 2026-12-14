import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  const admin = Object.fromEntries(["simulate", "searchUsers", "activeQuests", "ticketTypes"].map(n => [n, vi.fn()]))
  return { api: { admin, shop: { adminItems: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { SimulationPanel } from "@/components/admin/simulation"

const a = client.api.admin
const MEMBER = { user_id: "123456789012345678", username: "Zoé", discord_avatar: null }
const run = () => screen.getByRole("button", { name: "Simuler" }) as HTMLButtonElement

async function chooseMember() {
  fireEvent.change(screen.getByRole("combobox", { name: "Pour le membre" }), { target: { value: "Zo" } })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(300)
  })
  await act(async () => {
    fireEvent.mouseDown(screen.getAllByRole("option")[0])
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  a.searchUsers.mockResolvedValue({ users: [MEMBER] })
  a.simulate.mockResolvedValue({ allowed: true, lines: [{ ok: true, text: "Dans les limites." }] })
  a.ticketTypes.mockResolvedValue({ types: [{ id: 3, label: "Support" }] })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe("simulation", () => {
  it("automod : aucune cible à choisir, la cible fixe « statut » part", async () => {
    render(<SimulationPanel kind="automod" />)
    expect(screen.queryByRole("combobox", { name: /ticket|date/i })).toBeNull()
    expect(run().disabled).toBe(true)
    await chooseMember()
    await act(async () => fireEvent.click(run()))
    expect(a.simulate).toHaveBeenCalledWith("automod", MEMBER.user_id, "statut")
    expect(screen.getByRole("status", { name: "Résultat de la simulation" }).textContent).toContain("Dans les limites.")
  })

  it("événement : bouton inactif sans date, date nettoyée, champ borné", async () => {
    render(<SimulationPanel kind="event" />)
    await chooseMember()
    const date = screen.getByLabelText("Date et heure de l’événement (Paris)") as HTMLInputElement
    expect(date.maxLength).toBe(100)
    expect(run().disabled).toBe(true)
    fireEvent.change(date, { target: { value: "   " } })
    expect(run().disabled).toBe(true)
    fireEvent.change(date, { target: { value: " 24/12/2030 20:00 " } })
    await act(async () => fireEvent.click(run()))
    expect(a.simulate).toHaveBeenCalledWith("event", MEMBER.user_id, "24/12/2030 20:00")
  })

  it("changer la date efface le résultat précédent", async () => {
    render(<SimulationPanel kind="event" />)
    await chooseMember()
    const date = screen.getByLabelText("Date et heure de l’événement (Paris)")
    fireEvent.change(date, { target: { value: "24/12/2030 20:00" } })
    await act(async () => fireEvent.click(run()))
    expect(screen.queryByRole("status", { name: "Résultat de la simulation" })).not.toBeNull()
    fireEvent.change(date, { target: { value: "25/12/2030 20:00" } })
    expect(screen.queryByRole("status", { name: "Résultat de la simulation" })).toBeNull()
  })

  it("liste illisible : le dit, au lieu d'annoncer une liste vide", async () => {
    a.ticketTypes.mockRejectedValue(new client.ApiError(502, "Bot injoignable"))
    await act(async () => {
      render(<SimulationPanel kind="ticket" />)
    })
    expect(screen.getByText(/Liste illisible/)).not.toBeNull()
    expect(screen.queryByText(/Aucun type de ticket/)).toBeNull()
  })

  it("publicité et suggestion : saisie longue, bornée comme le bot", async () => {
    render(<SimulationPanel kind="suggestion" title="Simuler une suggestion" />)
    expect(screen.getByRole("region", { name: "Simuler une suggestion" })).not.toBeNull()
    const text = screen.getByLabelText("Texte de la suggestion") as HTMLTextAreaElement
    expect(text.tagName).toBe("TEXTAREA")
    expect(text.maxLength).toBe(1000)
    await chooseMember()
    fireEvent.change(text, { target: { value: "Un salon pour les jeux de société" } })
    await act(async () => fireEvent.click(run()))
    expect(a.simulate).toHaveBeenCalledWith("suggestion", MEMBER.user_id, "Un salon pour les jeux de société")
  })
})
