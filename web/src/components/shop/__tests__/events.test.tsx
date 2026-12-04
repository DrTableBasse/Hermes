import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ShopEvent } from "@/lib/api/types"

const client = vi.hoisted(() => ({ api: { shop: { events: vi.fn(), stake: vi.fn() } } }))
vi.mock("@/lib/api/client", () => client)

import { EventsPanel } from "@/components/shop/events-panel"

const shop = client.api.shop
const base = { prize: null, pot: 8, ticket_price: 2, max_per_user: 5, closes_at: "2027-01-01T10:00:00Z", mine: null, creator: false }
const raffle: ShopEvent = { ...base, id: 1, kind: "raffle", title: "Grande tombola", options: [], totals: [4] }
const bet: ShopEvent = { ...base, id: 2, kind: "bet", title: "Qui gagne ?", options: ["Rouge", "Bleu"], totals: [3, 5] }

async function mount(events: ShopEvent[], onBalance = vi.fn()) {
  shop.events.mockResolvedValue({ events })
  await act(async () => void render(<EventsPanel onBalance={onBalance} />))
  return onBalance
}

beforeEach(() => {
  shop.stake.mockResolvedValue({ balance: 11 })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("tombolas et paris", () => {
  it("n’affiche rien sans événement", async () => {
    await mount([])
    expect(screen.queryByRole("heading")).toBeNull()
  })

  it("demande confirmation avec le coût avant de prendre des billets", async () => {
    const onBalance = await mount([raffle])
    fireEvent.change(screen.getByLabelText("Billets pour Grande tombola"), { target: { value: "3" } })
    fireEvent.click(screen.getByRole("button", { name: "Participer à Grande tombola" }))
    expect(shop.stake).not.toHaveBeenCalled()
    expect(screen.getByRole("button", { name: /Confirmer/ }).textContent).toContain("6 pièces")
    await act(async () => void fireEvent.click(screen.getByRole("button", { name: /Confirmer/ })))
    expect(shop.stake).toHaveBeenCalledWith(1, 0, 3)
    expect(onBalance).toHaveBeenCalledWith(11)
  })

  it("mise sur le choix retenu et montre le refus", async () => {
    shop.stake.mockImplementation(async () => { throw new Error("Tu dépasses le maximum par membre.") })
    await mount([bet])
    fireEvent.click(screen.getByLabelText(/Bleu/))
    fireEvent.click(screen.getByRole("button", { name: "Participer à Qui gagne ?" }))
    await act(async () => void fireEvent.click(screen.getByRole("button", { name: /Confirmer/ })))
    expect(shop.stake).toHaveBeenCalledWith(2, 1, 1)
    expect(screen.getByRole("alert").textContent).toContain("maximum")
  })

  it("verrouille le choix déjà misé et refuse le créateur du pari", async () => {
    await mount([{ ...bet, mine: { choice: 0, qty: 2 } }, { ...bet, id: 3, title: "Le mien", creator: true }])
    expect((screen.getAllByLabelText(/Bleu/)[0] as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByRole("button", { name: "Participer à Le mien" })).toBeNull()
  })

  it("bloque une quantité au-delà de ce qui reste", async () => {
    await mount([{ ...raffle, mine: { choice: 0, qty: 4 } }])
    fireEvent.change(screen.getByLabelText("Billets pour Grande tombola"), { target: { value: "2" } })
    expect((screen.getByRole("button", { name: "Participer à Grande tombola" }) as HTMLButtonElement).disabled).toBe(true)
  })
})
