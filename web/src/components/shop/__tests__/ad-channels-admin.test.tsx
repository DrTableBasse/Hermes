// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const shop = vi.hoisted(() => ({ adChannels: vi.fn(), setAdChannels: vi.fn() }))
vi.mock("@/lib/api/client", () => ({ api: { shop } }))

import { AdChannelsAdmin } from "@/components/shop/ad-channels-admin"

afterEach(cleanup)

describe("salons des publicités", () => {
  it("affiche les réglages, envoie l’identifiant et montre le refus du bot", async () => {
    shop.adChannels.mockResolvedValue({ channel_id: "1325060615211061279" })
    shop.setAdChannels.mockRejectedValue(new Error("Salon visible par tous."))
    render(<AdChannelsAdmin />)
    await waitFor(() => expect(screen.getByDisplayValue("1325060615211061279")).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer le salon" }))
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Salon visible par tous."))
    expect(shop.setAdChannels).toHaveBeenCalledWith({ channel_id: "1325060615211061279" })
  })
})
