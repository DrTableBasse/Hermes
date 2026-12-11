import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({ testStatus: vi.fn(), sendTest: vi.fn() }))
vi.mock("@/lib/api/client", async importOriginal => {
  const real = await importOriginal<typeof import("@/lib/api/client")>()
  return { ...real, api: { admin: mocks } }
})

import { TEST_CHANNEL_CHANGED, TestButton } from "@/components/admin/test-button"
import { ApiError } from "@/lib/api/client"

const ready = { ready: true, reason: null, channel: "essais" }
const button = () => screen.getByRole<HTMLButtonElement>("button")
const show = async (props: Partial<Parameters<typeof TestButton>[0]> = {}) => {
  await act(async () => {
    render(<TestButton target="welcome" name="Message de bienvenue" {...props} />)
  })
}
const click = () =>
  act(async () => {
    fireEvent.click(button())
  })

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("Envoyer un essai", () => {
  it("envoie et affiche où", async () => {
    mocks.testStatus.mockResolvedValue(ready)
    mocks.sendTest.mockResolvedValue({ message: "Essai envoyé dans #essais." })
    await show()
    await click()
    expect(mocks.sendTest).toHaveBeenCalledWith("welcome")
    expect(screen.getByRole("status").textContent).toBe("Essai envoyé dans #essais.")
  })

  it("sans salon d’essai : désactivé et dit pourquoi, puis se réactive quand il change", async () => {
    mocks.testStatus.mockResolvedValue({ ready: false, reason: "Règle d'abord le salon d'essai.", channel: null })
    await show()
    expect(button().disabled).toBe(true)
    expect(screen.getByText("Règle d'abord le salon d'essai.")).toBeTruthy()
    mocks.testStatus.mockResolvedValue(ready)
    await act(async () => {
      window.dispatchEvent(new Event(TEST_CHANNEL_CHANGED))
    })
    expect(button().disabled).toBe(false)
  })

  it("refus du bot affiché", async () => {
    mocks.testStatus.mockResolvedValue(ready)
    mocks.sendTest.mockRejectedValue(new ApiError(409, "Cette fiche n'existe plus"))
    await show()
    await click()
    expect(screen.getByRole("alert").textContent).toBe("Refusé : Cette fiche n'existe plus.")
  })

  it("état illisible : le bouton reste utilisable ; modification non enregistrée : non", async () => {
    mocks.testStatus.mockRejectedValue(new Error("x"))
    await show()
    expect(button().disabled).toBe(false)
    cleanup()
    await show({ disabled: true })
    expect(button().disabled).toBe(true)
  })

  it("plusieurs boutons, un seul appel", async () => {
    mocks.testStatus.mockResolvedValue(ready)
    await act(async () => {
      render(
        <>
          <TestButton target="welcome" name="a" />
          <TestButton target="goodbye" name="b" />
        </>,
      )
    })
    expect(mocks.testStatus).toHaveBeenCalledTimes(1)
  })
})

describe("état du salon d’essai", () => {
  it("un changement pendant une lecture : la réponse ancienne est ignorée", async () => {
    let late: (v: unknown) => void = () => {}
    mocks.testStatus.mockImplementationOnce(() => new Promise(resolve => (late = resolve)))
    await show()
    mocks.testStatus.mockResolvedValue(ready)
    await act(async () => {
      window.dispatchEvent(new Event(TEST_CHANNEL_CHANGED))
    })
    await act(async () => late({ ready: false, reason: "périmé", channel: null }))
    expect(button().disabled).toBe(false)
    expect(screen.queryByText("périmé")).toBeNull()
  })
})
