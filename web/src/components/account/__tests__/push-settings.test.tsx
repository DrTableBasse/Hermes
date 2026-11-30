import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { Game, PushConfig, PushPreferences } from "@/lib/api/types"

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return {
    api: { push: { config: vi.fn(), preferences: vi.fn(), putPreferences: vi.fn(), subscribe: vi.fn(), unsubscribe: vi.fn() } },
    ApiError,
    push: {
      checkAvailability: vi.fn(),
      hasLocalSubscription: vi.fn(),
      subscribeThisDevice: vi.fn(),
      unsubscribeThisDevice: vi.fn(),
    },
  }
})
vi.mock("@/lib/api/client", () => ({ api: mocks.api, ApiError: mocks.ApiError }))
vi.mock("@/lib/push", () => mocks.push)

import { PushSettings } from "@/components/account/push-settings"

const GAMES: Game[] = [
  { key: "dbd", name: "Dead by Daylight", color: "#ED4245", image: null, tagline: null, players: null, forum_url: null },
  { key: "lol", name: "League of Legends", color: "#F5A623", image: null, tagline: null, players: null, forum_url: null },
]

const CONFIG: PushConfig = { enabled: true, public_key: "BPUB" }
const PREFS: PushPreferences = { lfg: true, lfg_games: ["dbd", "lol"], bell: false, alerts: false, subscribed: false, can_alerts: false }

async function renderSettings({
  availability = "ok",
  config = CONFIG,
  prefs = PREFS,
  local = false,
}: { availability?: string; config?: PushConfig; prefs?: PushPreferences | Error; local?: boolean } = {}) {
  mocks.push.checkAvailability.mockReturnValue(availability)
  mocks.push.hasLocalSubscription.mockResolvedValue(local)
  mocks.api.push.config.mockResolvedValue(config)
  if (prefs instanceof Error) mocks.api.push.preferences.mockRejectedValue(prefs)
  else mocks.api.push.preferences.mockResolvedValue(prefs)
  mocks.api.push.putPreferences.mockResolvedValue({ ok: true })
  render(<PushSettings games={GAMES} />)
  await act(async () => {})
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe("PushSettings", () => {
  it("origine non sécurisée : explique le HTTPS et ne propose aucune activation", async () => {
    await renderSettings({ availability: "insecure" })
    expect(screen.getByText(/Disponible quand le site sera en HTTPS/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Activer/ })).toBeNull()
  })

  it("navigateur sans prise en charge : message dédié", async () => {
    await renderSettings({ availability: "unsupported" })
    expect(screen.getByText(/ne prend pas en charge les notifications/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Activer/ })).toBeNull()
  })

  it("serveur sans clés : rien n'est proposé", async () => {
    await renderSettings({ config: { enabled: false, public_key: null } })
    expect(screen.getByText(/pas encore activées/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Activer/ })).toBeNull()
  })

  it("visiteur non connecté (401) : invitation à se connecter", async () => {
    await renderSettings({ prefs: new mocks.ApiError(401, "Non authentifié") })
    expect(screen.getByText(/Connecte-toi/)).toBeTruthy()
  })

  it("par défaut : annonces cochées, cloche décochée, pas d'alertes admin", async () => {
    await renderSettings()
    expect((screen.getByLabelText("Nouvelles annonces") as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText("Notifications de la cloche") as HTMLInputElement).checked).toBe(false)
    expect(screen.queryByLabelText("Alertes d’administration")).toBeNull()
  })

  it("alertes d'administration : seulement pour un administrateur, décochées", async () => {
    await renderSettings({ prefs: { ...PREFS, can_alerts: true } })
    expect((screen.getByLabelText("Alertes d’administration") as HTMLInputElement).checked).toBe(false)
  })

  it("décocher un jeu envoie la liste mise à jour", async () => {
    await renderSettings()
    await act(async () => {
      fireEvent.click(screen.getByLabelText("League of Legends"))
    })
    expect(mocks.api.push.putPreferences).toHaveBeenCalledWith({ lfg: true, lfg_games: ["dbd"], bell: false, alerts: false })
  })

  it("cocher la cloche l'enregistre", async () => {
    await renderSettings()
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Notifications de la cloche"))
    })
    expect(mocks.api.push.putPreferences).toHaveBeenCalledWith({ lfg: true, lfg_games: ["dbd", "lol"], bell: true, alerts: false })
  })

  it("activer sur cet appareil demande l'autorisation puis propose de désactiver", async () => {
    mocks.push.subscribeThisDevice.mockResolvedValue(undefined)
    await renderSettings()
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Activer sur cet appareil" }))
    })
    expect(mocks.push.subscribeThisDevice).toHaveBeenCalledWith("BPUB")
    expect(screen.getByRole("button", { name: "Désactiver sur cet appareil" })).toBeTruthy()
  })

  it("autorisation refusée par le navigateur : message explicite", async () => {
    mocks.push.subscribeThisDevice.mockRejectedValue(new Error("denied"))
    await renderSettings()
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Activer sur cet appareil" }))
    })
    expect(screen.getByRole("alert").textContent).toMatch(/Impossible d’activer/)
  })

  it("désactiver sur cet appareil retire l'abonnement", async () => {
    mocks.push.unsubscribeThisDevice.mockResolvedValue(undefined)
    await renderSettings({ local: true })
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Désactiver sur cet appareil" }))
    })
    expect(mocks.push.unsubscribeThisDevice).toHaveBeenCalled()
    expect(screen.getByRole("button", { name: "Activer sur cet appareil" })).toBeTruthy()
  })
})
