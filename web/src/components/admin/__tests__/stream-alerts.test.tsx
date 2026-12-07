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
    addStreamAlert: vi.fn(),
    removeStreamAlert: vi.fn(),
    putTwitchKeys: vi.fn(),
    clearTwitchKeys: vi.fn(),
    putYoutubeKey: vi.fn(),
    clearYoutubeKey: vi.fn(),
  }
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { StreamAlerts } from "@/components/admin/stream-alerts"

const EMPTY = {
  alerts: [],
  twitch: { configured: false, client_id: null, updated_at: null },
  youtube: { configured: false, updated_at: null },
}
const CHANNELS = [{ id: "11", name: "annonces", type: "text", category: null }] as const

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const click = (name: string) =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name }))
  })
const show = () => render(<StreamAlerts initial={EMPTY} channels={[...CHANNELS]} roles={[]} />)

describe("StreamAlerts", () => {
  it("ajoute une alerte puis relit la liste", async () => {
    client.api.admin.addStreamAlert.mockResolvedValue({ id: 3, name: "ZeratoR" })
    client.api.admin.streamAlerts.mockResolvedValue({
      ...EMPTY,
      alerts: [{ id: 3, platform: "twitch", name: "ZeratoR", channel_id: "11", role_id: null }],
    })
    show()
    type("Chaîne", " zerator ")
    type("Salon de l’annonce", "11")
    await click("Ajouter l’alerte")
    expect(client.api.admin.addStreamAlert).toHaveBeenCalledWith({
      platform: "twitch",
      channel: "zerator",
      discord_channel_id: "11",
      role_id: null,
    })
    expect(screen.getByRole("listitem").textContent).toContain("ZeratoR → #annonces")
  })

  it("envoie les clés Twitch puis vide le secret", async () => {
    client.api.admin.putTwitchKeys.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockResolvedValue(EMPTY)
    show()
    type("ID client", " monid ")
    type("Secret", "monsecret")
    await click("Enregistrer les clés Twitch")
    expect(client.api.admin.putTwitchKeys).toHaveBeenCalledWith("monid", "monsecret")
    expect((screen.getByLabelText("Secret") as HTMLInputElement).value).toBe("")
  })

  it("une relecture ratée ne fait pas passer l’action pour un échec", async () => {
    client.api.admin.putYoutubeKey.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockRejectedValue(new client.ApiError(502, "Bot injoignable"))
    show()
    type("Clé d’API", "macle")
    await click("Enregistrer la clé YouTube")
    expect(screen.getByRole("status").textContent).toContain("enregistrée. Recharge la page")
  })

  it("affiche le refus de l’API et garde la saisie", async () => {
    client.api.admin.putYoutubeKey.mockRejectedValue(new client.ApiError(422, "La plateforme refuse cette clé"))
    show()
    type("Clé d’API", "macle")
    await click("Enregistrer la clé YouTube")
    expect(screen.getByRole("status").textContent).toContain("refuse cette clé")
    expect((screen.getByLabelText("Clé d’API") as HTMLInputElement).value).toBe("macle")
  })
})
