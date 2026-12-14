import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AutomodCase, AutomodConfig, AutomodLog, DiscordChannel, DiscordRole } from "@/lib/api/types"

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

const roles: DiscordRole[] = [
  { id: "777129457227923456", name: "mute", color: 0 },
  { id: "50", name: "Modérateur", color: 0 },
]
const channels: DiscordChannel[] = [
  { id: "9", name: "général", type: "text", category: null },
  { id: "8", name: "journal", type: "text", category: null },
  { id: "900", name: "Invisible", type: "category", category: null },
  { id: "5", name: "vocal", type: "voice", category: null },
]

const setup = (props: Partial<Parameters<typeof AutomodPanel>[0]> = {}) =>
  render(<AutomodPanel config={config} cases={[openCase]} logs={[log]} canEdit canAct roles={roles} channels={channels} {...props} />)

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

  it("rôle de mute : toujours un rôle ; journal « Aucun » envoie null", async () => {
    setup()
    expect((screen.getByLabelText("Rôle attribué aux mutés") as HTMLSelectElement).value).toBe("777129457227923456")
    expect(Array.from((screen.getByLabelText("Rôle attribué aux mutés") as HTMLSelectElement).options).map(o => o.textContent)).not.toContain("Aucun")
    await type(screen.getByLabelText("Salon du journal"), "8")
    await click(screen.getByRole("button", { name: "Enregistrer le rôle et le journal" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ mute_role_id: "777129457227923456", log_channel_id: "8" })
  })

  it("le salon du journal ne propose que des salons texte", () => {
    setup()
    const options = Array.from((screen.getByLabelText("Salon du journal") as HTMLSelectElement).options).map(o => o.text)
    expect(options).toEqual(["Aucun", "#général", "#journal"])
  })

  it("exemptions : cocher un rôle et un salon", async () => {
    setup()
    expect((screen.getByRole("checkbox", { name: "Modérateur" }) as HTMLInputElement).checked).toBe(true)
    await click(screen.getByRole("checkbox", { name: "#journal" }))
    await click(screen.getByRole("checkbox", { name: "Modérateur" }))
    await click(screen.getByRole("button", { name: "Enregistrer les exemptions" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ exempt_role_ids: [], exempt_channel_ids: ["8"] })
  })

  it("catégories exclues de l'audit", async () => {
    setup()
    await click(screen.getByRole("checkbox", { name: "Invisible" }))
    await click(screen.getByRole("button", { name: "Enregistrer les catégories exclues" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ audit_excluded_category_ids: ["900"] })
  })

  it("invitations autorisées : un code par ligne", async () => {
    setup()
    await type(screen.getByLabelText("Invitations autorisées (un code par ligne)"), "saucisse\n\nSAUCISSE\nabc")
    await click(screen.getByRole("button", { name: "Enregistrer les invitations" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ invite_whitelist: ["saucisse", "abc"] })
  })

  it("seuils du raid modifiables", async () => {
    setup()
    await type(screen.getByLabelText("Fenêtre du raid (secondes)"), "120")
    await type(screen.getByLabelText("Âge maximal d’un compte neuf (jours)"), "3")
    await click(screen.getByRole("button", { name: "Enregistrer les seuils" }))
    expect(a.putAutomodConfig).toHaveBeenCalledWith({ raid_window_seconds: 120, raid_account_age_days: 3 })
  })

  it("sans droit de réglage : pas de boutons d'enregistrement des nouvelles sections", () => {
    setup({ canEdit: false })
    for (const name of ["Enregistrer le rôle et le journal", "Enregistrer les exemptions", "Enregistrer les catégories exclues", "Enregistrer les invitations"]) {
      expect(screen.queryByRole("button", { name })).toBeNull()
    }
  })
})
