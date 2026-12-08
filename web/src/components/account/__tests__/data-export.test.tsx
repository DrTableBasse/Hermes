import { CRASH_MESSAGE } from "@/lib/crash-message"
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { DataExport } from "@/components/account/data-export"

const fetchMock = vi.fn()
const clicked: Array<{ download: string; href: string }> = []
const revoke = vi.fn()

const button = () => screen.getByRole("button") as HTMLButtonElement
const press = async () => {
  await act(async () => {
    fireEvent.click(button())
  })
}
const answer = (status: number) =>
  new Response(status === 200 ? "PK" : JSON.stringify({ detail: "brut" }), {
    status,
    headers: status === 200 ? { "content-disposition": 'attachment; filename="mes-donnees-2026-12-08.zip"' } : {},
  })

beforeEach(() => {
  vi.clearAllMocks()
  clicked.length = 0
  vi.stubGlobal("fetch", fetchMock)
  URL.createObjectURL = vi.fn(() => "blob:test")
  URL.revokeObjectURL = revoke
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push({ download: this.download, href: this.getAttribute("href") ?? "" })
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("DataExport", () => {
  it("présente la section, le contact et les mentions légales", () => {
    render(<DataExport />)
    expect(screen.getByRole("heading", { name: "Mes données" })).toBeTruthy()
    expect(screen.getByText(/la demande se fait par e-mail à contact@saucisse-land\.fr/)).toBeTruthy()
    expect(screen.getByRole("link", { name: "Mentions légales" }).getAttribute("href")).toBe("/mentions-legales")
    expect(button().textContent).toBe("Télécharger mes données")
  })

  it("télécharge le fichier sous le nom annoncé", async () => {
    fetchMock.mockResolvedValue(answer(200))
    render(<DataExport />)
    await press()
    expect(fetchMock).toHaveBeenCalledWith("/api/proxy/me/export")
    expect(clicked).toEqual([{ download: "mes-donnees-2026-12-08.zip", href: "blob:test" }])
    expect(revoke).toHaveBeenCalledWith("blob:test")
    expect(screen.getByRole("status").textContent).toBe("Fichier téléchargé.")
  })

  it.each([
    [429, "Limite de 3 exports par jour atteinte, réessaie demain."],
    [409, "Un export est déjà en préparation."],
    [500, `Préparation impossible, réessaie plus tard. ${CRASH_MESSAGE}`],
  ])("refus %i : message clair, aucun fichier", async (status, message) => {
    fetchMock.mockResolvedValue(answer(status))
    render(<DataExport />)
    await press()
    expect(screen.getByRole("alert").textContent).toBe(message)
    expect(clicked).toEqual([])
    expect(button().disabled).toBe(false)
  })

  it("réseau coupé", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"))
    render(<DataExport />)
    await press()
    expect(screen.getByRole("alert").textContent).toBe("Préparation impossible, réessaie plus tard.")
  })

  it("bouton désactivé pendant la préparation", async () => {
    fetchMock.mockReturnValue(new Promise(() => {}))
    render(<DataExport />)
    await press()
    expect(button().disabled).toBe(true)
    expect(button().textContent).toBe("Préparation…")
  })
})
