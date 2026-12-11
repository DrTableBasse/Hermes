import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const check = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api/client", async importOriginal => {
  const real = await importOriginal<typeof import("@/lib/api/client")>()
  return { ...real, api: { admin: { check } } }
})

import { CheckButton } from "@/components/admin/check-button"
import { ApiError } from "@/lib/api/client"

const click = () =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Vérifier" }))
  })
const show = (disabled = false) => render(<CheckButton target="setting:welcome_channel" name="Salon d’accueil" disabled={disabled} />)

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("Vérifier", () => {
  it("succès", async () => {
    check.mockResolvedValue({ status: "ok", problems: [], notes: [] })
    show()
    await click()
    expect(check).toHaveBeenCalledWith("setting:welcome_channel")
    expect(screen.getByRole("status").textContent).toBe("Tout est en ordre.")
  })

  it("problèmes et remarques, sans « tout est en ordre »", async () => {
    check.mockResolvedValue({ status: "problems", problems: ["Il manque à Hermes…"], notes: ["Accès donné à Zoé."] })
    show()
    await click()
    expect(screen.getByRole("status").textContent).toBe("Il manque à Hermes…Accès donné à Zoé.")
  })

  it("réglage sans effet : jamais « réussi »", async () => {
    check.mockResolvedValue({ status: "unused", problems: [], notes: ["Hermes n'utilise pas ce réglage."] })
    show()
    await click()
    expect(screen.getByRole("status").textContent).toBe("Hermes n'utilise pas ce réglage.")
  })

  it("plateforme muette : le message de l’API", async () => {
    check.mockRejectedValue(new ApiError(424, "La plateforme ne répond pas : réessaie dans un moment"))
    show()
    await click()
    expect(screen.getByRole("alert").textContent).toMatch(/La plateforme ne répond pas/)
    expect(screen.queryByRole("status")).toBeNull()
  })

  it("champ modifié non enregistré : désactivé", () => {
    show(true)
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Vérifier" }).disabled).toBe(true)
  })
})
