import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({ testPhrase: vi.fn(), testAlert: vi.fn() }))
vi.mock("@/lib/api/client", async importOriginal => {
  const real = await importOriginal<typeof import("@/lib/api/client")>()
  return { ...real, api: { admin: mocks } }
})

import { AlertTest } from "@/components/admin/alert-test"
import { PhraseTest } from "@/components/admin/phrase-test"
import { ApiError } from "@/lib/api/client"

const click = (name: string) =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name }))
  })
const type = (value: string) => fireEvent.change(screen.getByLabelText("Phrase à essayer"), { target: { value } })

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("Essayer une phrase", () => {
  it("supprimée, avec la règle ; le verdict disparaît quand la phrase change", async () => {
    mocks.testPhrase.mockResolvedValue({ deleted: true, detail: "mot bloqué : zut", notes: ["Le spam n’est pas testé."] })
    render(<PhraseTest />)
    type("zut")
    await click("Tester la phrase")
    expect(mocks.testPhrase).toHaveBeenCalledWith("zut")
    expect(screen.getByRole("status").textContent).toBe("Serait supprimée : mot bloqué : zut.Le spam n’est pas testé.")
    type("autre")
    expect(screen.queryByRole("status")).toBeNull()
  })

  it("non supprimée ; vide : bouton inactif", async () => {
    mocks.testPhrase.mockResolvedValue({ deleted: false, detail: null, notes: [] })
    render(<PhraseTest />)
    expect(screen.getByRole<HTMLButtonElement>("button").disabled).toBe(true)
    type("bonjour")
    await click("Tester la phrase")
    expect(screen.getByRole("status").textContent).toBe("Ne serait pas supprimée.")
  })
})

describe("Alerte d’essai", () => {
  it("succès puis refus", async () => {
    mocks.testAlert.mockResolvedValueOnce({ message: "Alerte d'essai envoyée." })
    mocks.testAlert.mockRejectedValueOnce(new ApiError(409, "Aucun webhook d'alerte n'est configuré"))
    render(<AlertTest />)
    await click("Envoyer une alerte d’essai")
    expect(screen.getByRole("status").textContent).toBe("Alerte d'essai envoyée.")
    await click("Envoyer une alerte d’essai")
    expect(screen.getByRole("alert").textContent).toBe("Refusé : Aucun webhook d'alerte n'est configuré.")
  })
})

describe("phrase : réglages non enregistrés", () => {
  it("bouton inactif, et la raison est dite", () => {
    render(<PhraseTest unsaved />)
    type("zut")
    expect(screen.getByRole<HTMLButtonElement>("button").disabled).toBe(true)
    expect(screen.getByText(/Enregistre d’abord/)).toBeTruthy()
  })
})
