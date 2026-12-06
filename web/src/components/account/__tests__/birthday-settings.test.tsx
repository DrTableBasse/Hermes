import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return { api: { birthday: { me: vi.fn(), put: vi.fn(), remove: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => ({ api: mocks.api, ApiError: mocks.ApiError }))

import { BirthdaySettings } from "@/components/account/birthday-settings"

const SAVED = { day: 14, month: 7, next_change: "2999-01-05T12:00:00+00:00" }

async function renderWith(birthday: typeof SAVED | null = null) {
  mocks.api.birthday.me.mockResolvedValue({ birthday })
  render(<BirthdaySettings />)
  await act(async () => {})
}

const day = () => screen.getByLabelText("Jour") as HTMLSelectElement
const month = () => screen.getByLabelText("Mois") as HTMLSelectElement
const choose = (el: HTMLSelectElement, value: string) => fireEvent.change(el, { target: { value } })
const click = async (name: string) => {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }))
  })
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe("BirthdaySettings", () => {
  it("sans date : mention du consentement, pas de bouton Retirer", async () => {
    await renderWith()
    expect(screen.getByText(/Jour et mois seulement, jamais l’année/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Retirer" })).toBeNull()
  })

  it("préremplit la date enregistrée et annonce le prochain changement", async () => {
    await renderWith(SAVED)
    expect(day().value).toBe("14")
    expect(month().value).toBe("7")
    expect(screen.getByText(/Prochain changement possible/)).toBeTruthy()
  })

  it("limite les jours au mois choisi", async () => {
    await renderWith()
    choose(day(), "31")
    choose(month(), "4")
    expect(day().options).toHaveLength(30)
    expect(day().value).toBe("30")
    choose(month(), "2")
    expect(day().options).toHaveLength(29)
  })

  it("enregistre la date", async () => {
    await renderWith()
    mocks.api.birthday.put.mockResolvedValue({ status: "ok" })
    mocks.api.birthday.me.mockResolvedValue({ birthday: SAVED })
    choose(month(), "7")
    choose(day(), "14")
    await click("Enregistrer")
    expect(mocks.api.birthday.put).toHaveBeenCalledWith(14, 7)
    expect(screen.getByRole("status").textContent).toBe("Anniversaire enregistré.")
    expect(screen.getByRole("button", { name: "Retirer" })).toBeTruthy()
  })

  it("refus : affiche le message du serveur", async () => {
    await renderWith(SAVED)
    mocks.api.birthday.put.mockRejectedValue(new mocks.ApiError(409, "Prochain changement possible le 05/01/2999."))
    await click("Enregistrer")
    expect(screen.getByRole("alert").textContent).toBe("Prochain changement possible le 05/01/2999.")
  })

  it("retire la date", async () => {
    await renderWith(SAVED)
    mocks.api.birthday.remove.mockResolvedValue({ ok: true })
    await click("Retirer")
    expect(mocks.api.birthday.remove).toHaveBeenCalled()
    expect(screen.queryByRole("button", { name: "Retirer" })).toBeNull()
  })

  it("lecture impossible : pas de formulaire", async () => {
    mocks.api.birthday.me.mockRejectedValue(new Error("503"))
    render(<BirthdaySettings />)
    await act(async () => {})
    expect(screen.queryByLabelText("Jour")).toBeNull()
    expect(screen.getByText(/indisponible/)).toBeTruthy()
  })
})
