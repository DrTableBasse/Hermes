import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const list = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api/client", () => ({ api: { comments: { list, create: vi.fn(), delete: vi.fn(), vote: vi.fn() } } }))

import { ArticleComments } from "@/components/articles/article-comments"

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("ArticleComments", () => {
  it("chargement : aucun compteur ni « aucun commentaire » avant la réponse", async () => {
    list.mockReturnValue(new Promise(() => {}))
    render(<ArticleComments articleId={1} viewer={null} />)
    expect(screen.getByRole("heading", { name: "Commentaires" })).toBeTruthy()
    expect(screen.queryByText(/Aucun commentaire/)).toBeNull()
  })

  it("échec du chargement : message d'indisponibilité, pas de « (0) » fictif", async () => {
    list.mockRejectedValue(new Error("503"))
    render(<ArticleComments articleId={1} viewer={null} />)
    await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/indisponibles/))
    expect(screen.getByRole("heading", { name: "Commentaires" })).toBeTruthy()
    expect(screen.queryByText(/\(0\)/)).toBeNull()
    expect(screen.queryByText(/Aucun commentaire/)).toBeNull()
  })

  it("commentaire d'un auteur anonymisé : « Ancien membre », suppression réservée aux administrateurs", async () => {
    const anonymous = {
      id: 5, article_id: 1, user_id: null, content: "Salut", parent_id: null, vote_count: 0,
      created_at: "2026-12-01T10:00:00Z", username: null, discord_avatar: null,
    }
    list.mockResolvedValue({ comments: [anonymous] })
    const { unmount } = render(<ArticleComments articleId={1} viewer={{ user_id: "null", is_admin: false }} />)
    await waitFor(() => expect(screen.getByText("Ancien membre")).toBeTruthy())
    expect(screen.queryByRole("button", { name: "Supprimer" })).toBeNull()
    unmount()
    render(<ArticleComments articleId={1} viewer={{ user_id: "1", is_admin: true }} />)
    await waitFor(() => expect(screen.getByRole("button", { name: "Supprimer" })).toBeTruthy())
  })

  it("succès : compteur réel ; liste vide : message dédié", async () => {
    list.mockResolvedValue({ comments: [] })
    render(<ArticleComments articleId={1} viewer={null} />)
    await waitFor(() => expect(screen.getByRole("heading", { name: "Commentaires (0)" })).toBeTruthy())
    expect(screen.getByText(/Aucun commentaire/)).toBeTruthy()
  })
})
