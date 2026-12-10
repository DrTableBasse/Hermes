import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import type { MemberCheck, ModerationAppeal, ModerationReport } from "@/lib/api/types"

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
    ["decideAppeal", "decideMemberCheck", "moderationReport"].map(n => [n, vi.fn()]),
  )
  return { api: { admin }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { ModerationSuitePanel } from "@/components/admin/moderation-suite-panel"

const a = client.api.admin
const click = async (el: HTMLElement) => {
  await act(async () => {
    fireEvent.click(el)
  })
}
const confirm = async () => {
  await act(async () => {
    await new Promise(r => setTimeout(r, 450))
  })
  await click(screen.getByRole("button", { name: "Confirmer" }))
}

const report: ModerationReport = {
  week_start: "2026-11-25",
  week_end: "2026-12-02",
  infractions: { spam: 4, mot: 2 },
  top_members: [{ user_id: "7", name: "Madame", count: 5 }],
  cases: { open: 1 },
  sanctions: { warn: 3 },
  appeals: { accepted: 1 },
  checks: { pending: 2 },
}
const appeal: ModerationAppeal = {
  id: 3, user_id: "2", username: "Jean", ticket_channel_id: "77", status: "open",
  reason: "Je n'ai pas spammé", opened_at: "2026-12-01T10:00:00Z", decided_at: null, decided_by: null,
}
const check: MemberCheck = {
  id: 8, user_id: "5", username: "Neuf", reasons: ["compte créé aujourd'hui", "avatar par défaut"],
  status: "pending", created_at: "2026-12-02T09:00:00Z", decided_at: null, decided_by: null,
}

const setup = (props: Partial<Parameters<typeof ModerationSuitePanel>[0]> = {}) =>
  render(<ModerationSuitePanel report={report} appeals={[appeal]} checks={[check]} canAct {...props} />)

beforeEach(() => {
  Object.values(a).forEach(f => f.mockReset())
  a.decideAppeal.mockResolvedValue({ ok: true })
  a.decideMemberCheck.mockResolvedValue({ ok: true, outcome: "approved" })
})
afterEach(cleanup)

describe("ModerationSuitePanel", () => {
  it("rapport : affiche les infractions par règle et les membres les plus touchés", () => {
    setup()
    const region = screen.getByRole("region", { name: "Rapport des 7 derniers jours" })
    expect(within(region).getByText(/spam/)).toBeTruthy()
    expect(within(region).getByText(/mot/)).toBeTruthy()
    expect(within(region).getByText(/Madame/)).toBeTruthy()
  })

  it("rapport indisponible : message au lieu de planter", () => {
    setup({ report: null })
    expect(screen.getByText(/rapport est injoignable/i).textContent).toContain(CRASH_MESSAGE)
  })

  it("comptes à vérifier : raisons visibles, approuver appelle l'API puis retire la ligne", async () => {
    setup()
    const region = screen.getByRole("region", { name: "Comptes à vérifier" })
    expect(within(region).getByText("Neuf")).toBeTruthy()
    expect(within(region).getByText(/avatar par défaut/)).toBeTruthy()
    await click(within(region).getByRole("button", { name: "Approuver" }))
    await confirm()
    expect(a.decideMemberCheck).toHaveBeenCalledWith(8, "approve")
    expect(within(region).queryByText("Neuf")).toBeNull()
    expect(within(region).getByText("Aucun compte à vérifier.")).toBeTruthy()
  })

  it("exclure un compte demande confirmation", async () => {
    setup()
    await click(screen.getByRole("button", { name: "Exclure" }))
    expect(a.decideMemberCheck).not.toHaveBeenCalled()
    await confirm()
    expect(a.decideMemberCheck).toHaveBeenCalledWith(8, "kick")
  })

  it("un compte déjà parti ou une exclusion refusée garde un message clair", async () => {
    a.decideMemberCheck.mockResolvedValue({ ok: false, outcome: "failed" })
    setup()
    await click(screen.getByRole("button", { name: "Exclure" }))
    await confirm()
    expect(screen.getByRole("alert").textContent).toMatch(/exclusion impossible/i)
    expect(screen.getByText("Neuf")).toBeTruthy()
  })

  it("contestations : motif visible, accepter et refuser appellent l'API", async () => {
    setup()
    const region = screen.getByRole("region", { name: "Contestations" })
    expect(within(region).getByText(/Je n'ai pas spammé/)).toBeTruthy()
    await click(within(region).getByRole("button", { name: "Accepter" }))
    await confirm()
    expect(a.decideAppeal).toHaveBeenCalledWith(3, "accept")
    expect(within(region).queryByText("Jean")).toBeNull()
  })

  it("refuser une contestation", async () => {
    setup()
    await click(screen.getByRole("button", { name: "Refuser" }))
    await confirm()
    expect(a.decideAppeal).toHaveBeenCalledWith(3, "reject")
  })

  it("erreur de l'API : message affiché et la ligne reste", async () => {
    a.decideAppeal.mockRejectedValue(new client.ApiError(502, "Le bot est injoignable"))
    setup()
    await click(screen.getByRole("button", { name: "Accepter" }))
    await confirm()
    expect(screen.getByRole("alert")).toBeTruthy()
    expect(screen.getByText("Jean")).toBeTruthy()
  })

  it("sans droit d'action : lecture seule", () => {
    setup({ canAct: false })
    expect(screen.getByText("Neuf")).toBeTruthy()
    expect(screen.getByText("Jean")).toBeTruthy()
    for (const name of ["Approuver", "Exclure", "Accepter", "Refuser"]) {
      expect(screen.queryByRole("button", { name })).toBeNull()
    }
  })

  it("listes vides : messages dédiés", () => {
    setup({ appeals: [], checks: [] })
    expect(screen.getByText("Aucune contestation en cours.")).toBeTruthy()
    expect(screen.getByText("Aucun compte à vérifier.")).toBeTruthy()
  })
})
