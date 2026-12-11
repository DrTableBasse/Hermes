import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { AdminTabs, TabPane, decided } from "@/components/admin/tabs"

const url = vi.hoisted(() => ({ params: null as URLSearchParams | null }))
vi.mock("next/navigation", () => ({ useSearchParams: () => url.params }))

const show = (query: string | null, fallback?: string) => {
  url.params = query === null ? null : new URLSearchParams(query)
  render(
    <AdminTabs tabs={[{ id: "reglages", label: "Réglages" }, { id: "journal", label: "Journal" }]} fallback={fallback}>
      <TabPane id="reglages">contenu réglages</TabPane>
      <TabPane id="journal">contenu journal</TabPane>
    </AdminTabs>,
  )
}
const hidden = (text: string) => screen.getByText(text).hidden
const current = () => screen.getByRole("link", { current: "page" }).textContent

afterEach(cleanup)

describe("onglets d’une page d’administration", () => {
  it("sans onglet dans l’URL : le premier", () => {
    show("")
    expect([hidden("contenu réglages"), hidden("contenu journal")]).toEqual([false, true])
    expect(current()).toBe("Réglages")
  })

  it("onglet demandé", () => {
    show("onglet=journal")
    expect([hidden("contenu réglages"), hidden("contenu journal")]).toEqual([true, false])
    expect(screen.getByRole("link", { name: "Journal" }).getAttribute("href")).toBe("?onglet=journal")
  })

  it("onglet inconnu : le premier, pas une page vide", () => {
    show("onglet=nimporte")
    expect(hidden("contenu réglages")).toBe(false)
  })

  it("clic : change d’onglet dans l’historique, sans recharger la page", () => {
    const push = vi.spyOn(window.history, "pushState")
    show("")
    const notCancelled = fireEvent.click(screen.getByRole("link", { name: "Journal" }))
    expect(notCancelled).toBe(false) // la navigation de Next n'a pas lieu
    expect(push).toHaveBeenCalledWith(null, "", "?onglet=journal")
  })

  it("compteur : diminue à chaque cas tranché, disparaît à zéro", () => {
    url.params = new URLSearchParams()
    render(<AdminTabs tabs={[{ id: "cas", label: "Cas ouverts", count: 2 }, { id: "journal", label: "Journal" }]} />)
    expect(screen.getAllByRole("link")[0].textContent).toBe("Cas ouverts (2)")
    act(() => decided())
    expect(screen.getAllByRole("link")[0].textContent).toBe("Cas ouverts (1)")
    act(() => decided())
    expect(screen.getAllByRole("link")[0].textContent).toBe("Cas ouverts")
  })

  it("onglet par défaut choisi par la page", () => {
    show("", "journal")
    expect([hidden("contenu réglages"), hidden("contenu journal")]).toEqual([true, false])
  })

  it("le lien d’un onglet garde les autres paramètres", () => {
    show("kind=automod&onglet=journal")
    expect(screen.getByRole("link", { name: "Réglages" }).getAttribute("href")).toBe("?kind=automod&onglet=reglages")
  })

  it("un seul onglet : son contenu, sans barre", () => {
    url.params = new URLSearchParams()
    render(
      <AdminTabs tabs={[{ id: "vocaux", label: "Salons vocaux" }]}>
        <TabPane id="vocaux">contenu vocaux</TabPane>
      </AdminTabs>,
    )
    expect(screen.queryByRole("navigation")).toBeNull()
    expect(hidden("contenu vocaux")).toBe(false)
  })

  it("hors routeur : tout est montré", () => {
    show(null)
    expect([hidden("contenu réglages"), hidden("contenu journal")]).toEqual([false, false])
  })
})
