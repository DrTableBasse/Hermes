import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ShopOverview } from "@/lib/api/types"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(readonly status: number, message: string) {
      super(message)
    }
  }
  return {
    ApiError,
    api: {
      shop: { events: vi.fn(async () => ({ events: [] })), stake: vi.fn(), buy: vi.fn(), adminItems: vi.fn(), createItem: vi.fn(), updateItem: vi.fn(), deleteItem: vi.fn(), pieces: vi.fn() },
    },
  }
})
vi.mock("@/lib/api/client", () => client)
const refresh = vi.fn()
vi.mock("next/navigation", () => ({ useSearchParams: () => null, useRouter: () => ({ refresh }) }))

import { ShopAdmin } from "@/components/shop/shop-admin"
import { ShopView } from "@/components/shop/shop-view"

const shop = client.api.shop
const data: ShopOverview = {
  balance: 50,
  daily_cap: 100,
  items: [
    { id: 1, kind: "title", name: "Roi", description: "Un titre", price: 30, duration_days: 7 },
    { id: 2, kind: "streak_shield", name: "Bouclier", description: "", price: 80, duration_days: null },
  ],
  purchases: [],
  history: [{ id: 1, delta: 5, reason: "Activité : message", created_at: "2026-12-03T10:00:00Z" }],
}

beforeEach(() => {
  shop.buy.mockResolvedValue({ balance: 20 })
  shop.adminItems.mockResolvedValue({ items: [] })
  shop.createItem.mockResolvedValue({ id: 1 })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("ShopView", () => {
  it("affiche le solde, désactive ce qui est trop cher et le dit", () => {
    render(<ShopView data={data} />)
    expect(screen.getByTestId("balance").textContent).toContain("50")
    expect((screen.getByRole("button", { name: "Acheter Bouclier" }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText("Il te manque 30 pièces.")).toBeTruthy()
  })

  it("achète après confirmation, une seule fois, et met le solde à jour", async () => {
    render(<ShopView data={data} />)
    fireEvent.click(screen.getByRole("button", { name: "Acheter Roi" }))
    expect(shop.buy).not.toHaveBeenCalled()
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Confirmer Roi, 30 pièces" })))
    expect(shop.buy).toHaveBeenCalledTimes(1)
    expect(shop.buy).toHaveBeenCalledWith(1)
    expect(screen.getByTestId("balance").textContent).toContain("20")
    expect(refresh).toHaveBeenCalled()
  })

  it("montre le refus", async () => {
    shop.buy.mockRejectedValue(new client.ApiError(409, "Tu as déjà cet article."))
    render(<ShopView data={data} />)
    fireEvent.click(screen.getByRole("button", { name: "Acheter Roi" }))
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Confirmer Roi, 30 pièces" })))
    expect(screen.getByRole("alert").textContent).toContain("déjà")
  })
})

describe("ShopAdmin", () => {
  it("crée un titre", async () => {
    await act(async () => void render(<ShopAdmin roles={[]} />))
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "Roi" } })
    fireEvent.change(screen.getByLabelText("Prix"), { target: { value: "30" } })
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Ajouter l’article" })))
    expect(shop.createItem).toHaveBeenCalledWith({
      kind: "title", name: "Roi", description: "", price: 30, role_id: null, duration_days: null, enabled: true,
    })
  })

  it("propose les rôles pour un article de type rôle", async () => {
    await act(async () => void render(<ShopAdmin roles={[{ id: "77", name: "VIP" }]} />))
    fireEvent.change(screen.getByLabelText("Sorte"), { target: { value: "role" } })
    expect(screen.getByRole("option", { name: "VIP" })).toBeTruthy()
  })
})

describe("portefeuille infini", () => {
  it("affiche -1 et laisse tout acheter", () => {
    render(<ShopView data={{ ...data, balance: 0, infinite: true }} />)
    expect(screen.getByTestId("balance").textContent).toContain("-1")
    expect((screen.getByRole("button", { name: "Acheter Bouclier" }) as HTMLButtonElement).disabled).toBe(false)
  })
})

describe("accord de la durée", () => {
  it("écrit « 1 jour »", () => {
    render(<ShopView data={{ ...data, items: [{ ...data.items[0], duration_days: 1 }] }} />)
    expect(document.body.textContent).toContain("1 jour")
    expect(document.body.textContent).not.toContain("1 jours")
  })
})

describe("refus côté admin", () => {
  it("amène le message à l’écran", async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    shop.createItem.mockRejectedValue(new Error("Refusé"))
    await act(async () => void render(<ShopAdmin roles={[]} />))
    fireEvent.change(screen.getByLabelText("Nom"), { target: { value: "Roi" } })
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Ajouter l’article" })))
    expect(screen.getByRole("alert").textContent).toBe("Refusé")
    expect(scroll).toHaveBeenCalled()
  })
})
