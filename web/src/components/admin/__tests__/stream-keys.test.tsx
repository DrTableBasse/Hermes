import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  const admin = {
    streamAlerts: vi.fn(),
    putTwitchKeys: vi.fn(),
    clearTwitchKeys: vi.fn(),
    putYoutubeKey: vi.fn(),
    clearYoutubeKey: vi.fn(),
  }
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { StreamKeys } from "@/components/admin/stream-keys"

const EMPTY = {
  alerts: [],
  twitch: { configured: false, client_id: null, updated_at: null },
  youtube: { configured: false, updated_at: null },
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const click = (name: string) =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name }))
  })

describe("StreamKeys", () => {
  it("renvoie vers la page Streamers", () => {
    render(<StreamKeys initial={EMPTY} />)
    expect(screen.getByRole("link", { name: "page Streamers" }).getAttribute("href")).toBe("/admin/streamers")
  })

  it("envoie les clés Twitch puis vide le secret", async () => {
    client.api.admin.putTwitchKeys.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockResolvedValue(EMPTY)
    render(<StreamKeys initial={EMPTY} />)
    type("ID client", " monid ")
    type("Secret", "monsecret")
    await click("Enregistrer les clés Twitch")
    expect(client.api.admin.putTwitchKeys).toHaveBeenCalledWith("monid", "monsecret")
    expect((screen.getByLabelText("Secret") as HTMLInputElement).value).toBe("")
  })

  it("une relecture ratée ne fait pas passer l’action pour un échec", async () => {
    client.api.admin.putYoutubeKey.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockRejectedValue(new client.ApiError(502, "Bot injoignable"))
    render(<StreamKeys initial={EMPTY} />)
    type("Clé d’API", "macle")
    await click("Enregistrer la clé YouTube")
    expect(screen.getByRole("status").textContent).toContain("enregistrée. Recharge la page")
  })

  it("affiche le refus de l’API et garde la saisie", async () => {
    client.api.admin.putYoutubeKey.mockRejectedValue(new client.ApiError(422, "La plateforme refuse cette clé"))
    render(<StreamKeys initial={EMPTY} />)
    type("Clé d’API", "macle")
    await click("Enregistrer la clé YouTube")
    expect(screen.getByRole("status").textContent).toContain("refuse cette clé")
    expect((screen.getByLabelText("Clé d’API") as HTMLInputElement).value).toBe("macle")
  })
})
