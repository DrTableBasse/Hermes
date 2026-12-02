import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AutomodCase, AutomodConfig, AutomodLog } from "@/lib/api/types"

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
    ["putAutomodConfig", "liftAutomodCase", "kickAutomodCase", "automodAudit", "fixAutomodAudit"].map(n => [n, vi.fn()]),
  )
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { AutomodPanel } from "@/components/admin/automod-panel"

const a = client.api.admin
const click = async (el: HTMLElement) => {
  await act(async () => {
    fireEvent.click(el)
  })
}
const type = async (el: HTMLElement, value: string) => {
  await act(async () => {
    fireEvent.change(el, { target: { value } })
  })
}

const config: AutomodConfig = {
  enabled: true, words_enabled: true, spam_enabled: true, mentions_enabled: true, invites_enabled: true,
  raid_enabled: true, blocked_words: ["merde"], max_mentions: 10, spam_threshold: 6, spam_window_seconds: 2,
  strike_threshold: 5, strike_window_days: 7, mute_role_id: "777129457227923456", invite_whitelist: [],
  exempt_channel_ids: [], exempt_role_ids: ["50"], log_channel_id: null, raid_threshold: 8,
  raid_window_seconds: 60, raid_account_age_days: 7, reminder_hours: 24, audit_excluded_category_ids: [],
}
const openCase: AutomodCase = {
  id: 4, user_id: "7", username: "Jean", ticket_channel_id: "555", status: "open",
  opened_at: "2026-12-02T10:00:00Z", decided_at: null, decided_by: null, decision: null,
}
const log: AutomodLog = {
  id: 1, user_id: "7", username: "Jean", action: "delete", reason: "mot: mot bloqué : merde",
  channel_id: "9", created_at: "2026-12-02T09:00:00Z",
}

const casesRegion = () => screen.getByRole("region", { name: "Cas ouverts" })

const setup = (props: Partial<Parameters<typeof AutomodPanel>[0]> = {}) =>
  render(<AutomodPanel config={config} cases={[openCase]} logs={[log]} canEdit canAct {...props} />)

beforeEach(() => {
  a.putAutomodConfig.mockResolvedValue({ ok: true, reloaded: true })
  a.liftAutomodCase.mockResolvedValue({ ok: true })
  a.kickAutomodCase.mockResolvedValue({ ok: true })
  a.automodAudit.mockResolvedValue({ gaps: [{ channel_id: "12", name: "annonces", missing: ["speak"], overridden_by: ["20"] }] })
  a.fixAutomodAudit.mockResolvedValue({ fixed: ["12"] })
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("AutomodPanel", () => {
  it("affiche les seuils reçus", () => {
    setup()
    expect((screen.getByLabelText("Infractions avant mute") as HTMLInputElement).value).toBe("5")
    expect((screen.getByLabelText("Fenêtre (jours)") as HTMLInputElement).value).toBe("7")
    expect((screen.getByLabelText("Messages en rafale") as HTMLInputElement).value).toBe("6")
  })

  it("n'envoie que les seuils modifiés", async () => {
    setup()
    await type(screen.getByLabelText("Infractions avant mute"), "3")
    await click(screen.getByRole("button", { name: "Enregistrer les seuils" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ strike_threshold: 3 })
  })

  it("un interrupteur de détection s'écrit tout de suite", async () => {
    setup()
    await click(screen.getByRole("switch", { name: "Spam" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ spam_enabled: false })
    expect(screen.getByRole("switch", { name: "Spam" }).getAttribute("aria-checked")).toBe("false")
  })

  it("mots bloqués : un par ligne, doublons ignorés", async () => {
    setup()
    await type(screen.getByLabelText("Mots bloqués (un par ligne)"), "merde\nzut\n\nZUT")
    await click(screen.getByRole("button", { name: "Enregistrer les mots" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ blocked_words: ["merde", "zut"] })
  })

  it("une erreur 422 s'affiche et l'interrupteur ne bouge pas", async () => {
    a.putAutomodConfig.mockRejectedValueOnce(new client.ApiError(422, "valeur hors limites"))
    setup()
    await click(screen.getByRole("switch", { name: "Raid" }))
    expect(screen.getByRole("alert").textContent).toContain("valeur hors limites")
    expect(screen.getByRole("switch", { name: "Raid" }).getAttribute("aria-checked")).toBe("true")
  })

  it("sans droit de réglage : rien n'est modifiable", () => {
    setup({ canEdit: false })
    expect((screen.getByLabelText("Infractions avant mute") as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByRole("button", { name: "Enregistrer les seuils" })).toBeNull()
    expect((screen.getByRole("switch", { name: "Spam" }) as HTMLButtonElement).disabled).toBe(true)
  })

  it("cas ouvert : lever le mute demande confirmation puis appelle l'API", async () => {
    setup()
    await click(screen.getByRole("button", { name: "Lever le mute" }))
    expect(a.liftAutomodCase).not.toHaveBeenCalled()
    await act(async () => {
      await new Promise(r => setTimeout(r, 450))
    })
    await click(screen.getByRole("button", { name: "Confirmer" }))
    expect(a.liftAutomodCase).toHaveBeenCalledWith(4)
    expect(within(casesRegion()).queryByText("Jean")).toBeNull()
    expect(within(casesRegion()).getByText("Aucun cas ouvert.")).toBeTruthy()
  })

  it("sans droit d'action : pas de boutons sur les cas", () => {
    setup({ canAct: false })
    expect(within(casesRegion()).getByText("Jean")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Lever le mute" })).toBeNull()
    expect(screen.queryByRole("button", { name: "Exclure" })).toBeNull()
  })

  it("audit : liste les salons à signaler", async () => {
    setup()
    await click(screen.getByRole("button", { name: "Auditer le rôle de mute" }))
    expect(screen.getByText(/annonces/)).toBeTruthy()
    expect(screen.getByText(/speak/)).toBeTruthy()
  })

  it("journal : affiche les infractions récentes", () => {
    setup({ cases: [] })
    expect(screen.getByText("mot: mot bloqué : merde")).toBeTruthy()
    expect(screen.getByText("Aucun cas ouvert.")).toBeTruthy()
  })
})
