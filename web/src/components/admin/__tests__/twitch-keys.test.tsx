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
  return { api: { admin: { putTwitchKeys: vi.fn(), clearTwitchKeys: vi.fn(), twitchStatus: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { CONFIRM_GUARD_MS } from "@/components/admin/confirm-button"
import { TwitchKeys } from "@/components/admin/twitch-keys"

const NONE = { source: null, client_id: null, updated_at: null }

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

async function fill() {
  fireEvent.change(screen.getByLabelText("ID client"), { target: { value: " monid " } })
  fireEvent.change(screen.getByLabelText("Secret"), { target: { value: "monsecret" } })
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }))
  })
}

describe("TwitchKeys", () => {
  it("envoie les clés puis vide le secret", async () => {
    client.api.admin.putTwitchKeys.mockResolvedValue({ ok: true })
    render(<TwitchKeys initial={NONE} />)
    await fill()
    expect(client.api.admin.putTwitchKeys).toHaveBeenCalledWith("monid", "monsecret")
    expect((screen.getByLabelText("Secret") as HTMLInputElement).value).toBe("")
    expect(screen.getByRole("status").textContent).toContain("acceptées")
  })

  it("affiche le refus de l’API et garde la saisie", async () => {
    client.api.admin.putTwitchKeys.mockRejectedValue(new client.ApiError(422, "Twitch refuse ces clés"))
    render(<TwitchKeys initial={NONE} />)
    await fill()
    expect(screen.getByRole("status").textContent).toContain("Twitch refuse ces clés")
    expect((screen.getByLabelText("Secret") as HTMLInputElement).value).toBe("monsecret")
  })

  async function erase() {
    fireEvent.click(screen.getByRole("button", { name: "Effacer" }))
    await act(async () => {
      vi.advanceTimersByTime(CONFIRM_GUARD_MS)
    })
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Effacer" }))
    })
  }

  const SITE = { source: "site" as const, client_id: "siteid", updated_at: null }

  it("après effacement, montre les clés du .env si le bot y retombe", async () => {
    vi.useFakeTimers()
    client.api.admin.clearTwitchKeys.mockResolvedValue({ ok: true })
    client.api.admin.twitchStatus.mockResolvedValue({ source: "env", client_id: "envid", updated_at: null })
    render(<TwitchKeys initial={SITE} />)
    await erase()
    expect(screen.getByText(/fichier du serveur/)).toBeTruthy()
    expect((screen.getByLabelText("ID client") as HTMLInputElement).value).toBe("envid")
    vi.useRealTimers()
  })

  it("un effacement raté garde l’ID client", async () => {
    vi.useFakeTimers()
    client.api.admin.clearTwitchKeys.mockRejectedValue(new client.ApiError(502, "Bot injoignable"))
    render(<TwitchKeys initial={SITE} />)
    await erase()
    expect((screen.getByLabelText("ID client") as HTMLInputElement).value).toBe("siteid")
    vi.useRealTimers()
  })
})
