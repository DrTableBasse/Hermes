import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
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
  const admin = {
    streamAlerts: vi.fn(),
    addStreamAlert: vi.fn(),
    updateStreamAlert: vi.fn(),
    removeStreamAlert: vi.fn(),
    searchTwitch: vi.fn(),
  }
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { StreamersAdmin } from "@/components/admin/streamers-admin"
import type { StreamAlert, StreamAlerts } from "@/lib/api/types"

const KEYS = {
  twitch: { configured: true, client_id: null, updated_at: null },
  youtube: { configured: false, updated_at: null },
}
const EMPTY: StreamAlerts = { alerts: [], ...KEYS }
const ZERATOR: StreamAlert = {
  id: 3,
  platform: "twitch",
  name: "ZeratoR",
  channel_id: "11",
  role_id: "77",
  message: null,
  enabled: true,
}
const WITH_ONE: StreamAlerts = { alerts: [ZERATOR], ...KEYS }
const CHANNELS = [
  { id: "11", name: "annonces", type: "text", category: null },
  { id: "12", name: "lives", type: "text", category: null },
] as const
const ROLES = [{ id: "77", name: "Notif live", color: 0 }]

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const show = (initial: StreamAlerts = EMPTY) =>
  render(<StreamersAdmin initial={initial} channels={[...CHANNELS]} roles={ROLES} />)
const click = (name: string, scope: HTMLElement = document.body) =>
  act(async () => {
    fireEvent.click(within(scope).getByRole("button", { name }))
  })

describe("StreamersAdmin", () => {
  it("ajoute un streamer avec son message puis relit la liste", async () => {
    client.api.admin.addStreamAlert.mockResolvedValue({ id: 3, name: "ZeratoR" })
    client.api.admin.streamAlerts.mockResolvedValue(WITH_ONE)
    show()
    const form = screen.getByRole("heading", { name: "Ajouter un streamer" }).parentElement as HTMLElement
    fireEvent.change(within(form).getByLabelText("Chaîne"), { target: { value: " zerator " } })
    fireEvent.change(within(form).getByLabelText("Salon de l’annonce"), { target: { value: "11" } })
    fireEvent.change(within(form).getByLabelText("Rôle à mentionner"), { target: { value: "77" } })
    fireEvent.change(within(form).getByLabelText("Message de l’annonce"), {
      target: { value: "{streamer} lance {titre} !" },
    })
    await click("Ajouter le streamer", form)
    expect(client.api.admin.addStreamAlert).toHaveBeenCalledWith({
      platform: "twitch",
      channel: "zerator",
      discord_channel_id: "11",
      role_id: "77",
      message: "{streamer} lance {titre} !",
    })
    expect(screen.getByRole("listitem").textContent).toContain("ZeratoR → #annonces · @Notif live")
  })

  it("montre l’aperçu avec le rôle et les variables remplacées", () => {
    show()
    const form = screen.getByRole("heading", { name: "Ajouter un streamer" }).parentElement as HTMLElement
    fireEvent.change(within(form).getByLabelText("Chaîne"), { target: { value: "zerator" } })
    fireEvent.change(within(form).getByLabelText("Rôle à mentionner"), { target: { value: "77" } })
    fireEvent.change(within(form).getByLabelText("Message de l’annonce"), { target: { value: "{streamer} joue à {jeu}" } })
    const preview = within(form).getByRole("figure", { name: "Aperçu de l’annonce" })
    expect(preview.textContent).toContain("@Notif live zerator joue à Dead by Daylight")
  })

  it("un message vide montre le message par défaut", () => {
    show()
    const preview = screen.getByRole("figure", { name: "Aperçu de l’annonce" })
    expect(preview.textContent).toContain("est en live sur Twitch !")
  })

  it("modifie une fiche en envoyant le corps complet", async () => {
    client.api.admin.updateStreamAlert.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockResolvedValue(WITH_ONE)
    show(WITH_ONE)
    await click("Modifier")
    const form = screen.getByRole("form", { name: "Modifier ZeratoR" })
    fireEvent.change(within(form).getByLabelText("Salon de l’annonce"), { target: { value: "12" } })
    fireEvent.change(within(form).getByLabelText("Rôle à mentionner"), { target: { value: "" } })
    fireEvent.change(within(form).getByLabelText("Message de l’annonce"), { target: { value: "  Live !  " } })
    await click("Enregistrer", form)
    expect(client.api.admin.updateStreamAlert).toHaveBeenCalledWith(3, {
      discord_channel_id: "12",
      role_id: null,
      message: "Live !",
      enabled: true,
    })
    expect(screen.queryByRole("form", { name: "Modifier ZeratoR" })).toBeNull()
    expect(screen.getByRole("status").textContent).toContain("fiche enregistrée")
  })

  it("met une fiche en pause sans rien changer d’autre", async () => {
    client.api.admin.updateStreamAlert.mockResolvedValue({ ok: true })
    client.api.admin.streamAlerts.mockResolvedValue({ ...WITH_ONE, alerts: [{ ...ZERATOR, enabled: false }] })
    show({ ...WITH_ONE, alerts: [{ ...ZERATOR, message: "Coucou" }] })
    await click("Mettre en pause")
    expect(client.api.admin.updateStreamAlert).toHaveBeenCalledWith(3, {
      discord_channel_id: "11",
      role_id: "77",
      message: "Coucou",
      enabled: false,
    })
    expect(screen.getByRole("listitem").textContent).toContain("En pause")
    expect(screen.getByRole("button", { name: "Reprendre" })).toBeTruthy()
  })

  it("affiche le refus de l’API", async () => {
    client.api.admin.updateStreamAlert.mockRejectedValue(new client.ApiError(409, "Cette chaîne est déjà suivie dans ce salon"))
    show(WITH_ONE)
    await click("Mettre en pause")
    expect(screen.getByRole("status").textContent).toContain("déjà suivie")
  })

  it("prévient quand les clés Twitch manquent", () => {
    render(
      <StreamersAdmin
        initial={{ ...EMPTY, twitch: { configured: false, client_id: null, updated_at: null } }}
        channels={null}
        roles={null}
      />,
    )
    expect(screen.getByText(/aucun live Twitch n’est annoncé/)).toBeTruthy()
  })
})

describe("StreamersAdmin : recherche d'une chaîne Twitch", () => {
  const LOGO = "https://static-cdn.jtvnw.net/a.png"
  const FOUND = { results: [{ login: "zerator", name: "ZeratoR", avatar: LOGO, live: true }] }
  const type = async (value: string) => {
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Chaîne"), { target: { value } })
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500)
    })
  }

  beforeEach(() => {
    vi.useFakeTimers()
    client.api.admin.searchTwitch.mockResolvedValue(FOUND)
  })
  afterEach(() => vi.useRealTimers())

  it("cherche après la frappe, montre logo et direct, et choisit au clic", async () => {
    show()
    await type("zera")
    expect(client.api.admin.searchTwitch).toHaveBeenCalledWith("zera")
    const list = screen.getByRole("list", { name: "Chaînes trouvées" })
    expect(list.querySelector("img")!.getAttribute("src")).toBe(LOGO)
    expect(list.closest("[aria-live]")!.textContent).toMatch(/1 chaîne trouvée/)
    expect(list.textContent).toMatch(/ZeratoR.*@zerator.*En direct/)
    await act(async () => {
      fireEvent.click(within(list).getByRole("button"))
    })
    expect((screen.getByLabelText("Chaîne") as HTMLInputElement).value).toBe("zerator")
    expect(screen.queryByRole("list", { name: "Chaînes trouvées" })).toBeNull()
    expect(screen.getByTestId("twitch-selected").textContent).toMatch(/ZeratoR/)
    expect(document.activeElement).toBe(screen.getByLabelText("Chaîne"))
    await type("zerator")
    expect(client.api.admin.searchTwitch).toHaveBeenCalledTimes(1)
  })

  it("ne cherche pas sous deux caractères ni pour YouTube", async () => {
    show()
    await type("z")
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Plateforme"), { target: { value: "youtube" } })
    })
    await type("zerator")
    expect(client.api.admin.searchTwitch).not.toHaveBeenCalled()
  })

  it("signale une recherche indisponible sans bloquer la saisie", async () => {
    client.api.admin.searchTwitch.mockRejectedValue(new client.ApiError(502, "x"))
    show()
    await type("zerator")
    expect(screen.getByText(/Recherche indisponible/)).toBeTruthy()
  })

  it("affiche le logo d'une fiche existante", () => {
    show({ alerts: [{ ...ZERATOR, avatar: LOGO }], ...KEYS })
    expect(document.querySelector("img")!.getAttribute("src")).toBe(LOGO)
  })
})
