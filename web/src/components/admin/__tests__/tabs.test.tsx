import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { AdminTabs, TabPane } from "@/components/admin/tabs"

const url = vi.hoisted(() => ({ params: null as URLSearchParams | null }))
vi.mock("next/navigation", () => ({ useSearchParams: () => url.params }))

const show = (query: string | null) => {
  url.params = query === null ? null : new URLSearchParams(query)
  render(
    <>
      <AdminTabs tabs={[{ id: "reglages", label: "Réglages" }, { id: "journal", label: "Journal" }]} />
      <TabPane id="reglages">contenu réglages</TabPane>
      <TabPane id="journal">contenu journal</TabPane>
    </>,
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

  it("hors routeur : tout est montré", () => {
    show(null)
    expect([hidden("contenu réglages"), hidden("contenu journal")]).toEqual([false, false])
  })
})
