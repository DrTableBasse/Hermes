import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

const list = vi.hoisted(() => vi.fn())
const create = vi.hoisted(() => vi.fn())
const remove = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api/client", () => ({ api: { comments: { list, create, delete: remove, vote: vi.fn() } } }))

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

describe("ArticleComments : réponses", () => {
  const comment = (id: number, parent_id: number | null, content: string, user_id = "2") => ({
    id, article_id: 1, user_id, content, parent_id, vote_count: 0,
    created_at: "2026-12-01T10:00:00Z", username: "Chipolata", discord_avatar: null,
  })
  const viewer = { user_id: "1", is_admin: true }
  const item = (text: string) => screen.getByText(text).closest("li")!

  it("une réponse est affichée sous son commentaire, même écrite après un autre", async () => {
    list.mockResolvedValue({ comments: [comment(1, null, "Premier"), comment(2, null, "Second"), comment(3, 1, "Pour le premier")] })
    render(<ArticleComments articleId={1} viewer={null} />)
    await waitFor(() => expect(screen.getByText("Pour le premier")).toBeTruthy())
    expect(within(item("Premier")).getByText("Pour le premier")).toBeTruthy()
    expect(within(item("Second")).queryByText("Pour le premier")).toBeNull()
    expect(screen.queryByRole("button", { name: /Répondre/ })).toBeNull()
  })

  it("répondre à une réponse la rattache au commentaire d'origine", async () => {
    list.mockResolvedValue({ comments: [comment(1, null, "Premier"), comment(3, 1, "Déjà répondu")] })
    create.mockResolvedValue(comment(4, 1, "Moi aussi", "1"))
    render(<ArticleComments articleId={1} viewer={viewer} />)
    await waitFor(() => expect(screen.getByText("Déjà répondu")).toBeTruthy())
    fireEvent.click(within(item("Déjà répondu")).getByRole("button", { name: /Répondre/ }))
    fireEvent.change(screen.getByLabelText("Ta réponse à Chipolata"), { target: { value: "Moi aussi" } })
    fireEvent.click(screen.getByRole("button", { name: "Envoyer la réponse" }))
    await waitFor(() => expect(within(item("Premier")).getByText("Moi aussi")).toBeTruthy())
    expect(create).toHaveBeenCalledWith({ article_id: 1, content: "Moi aussi", parent_id: 1 })
    expect(screen.queryByLabelText("Ta réponse à Chipolata")).toBeNull()
  })

  it("réponse refusée : le message est dans le formulaire de réponse, la saisie est gardée", async () => {
    list.mockResolvedValue({ comments: [comment(1, null, "Premier")] })
    create.mockRejectedValue(new Error("Commentaire introuvable"))
    render(<ArticleComments articleId={1} viewer={viewer} />)
    await waitFor(() => expect(screen.getByText("Premier")).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: /Répondre/ }))
    const field = screen.getByLabelText("Ta réponse à Chipolata") as HTMLTextAreaElement
    fireEvent.change(field, { target: { value: "Trop tard" } })
    fireEvent.click(screen.getByRole("button", { name: "Envoyer la réponse" }))
    await waitFor(() => expect(within(field.closest("form")!).getByRole("alert").textContent).toBe("Commentaire introuvable"))
    expect(field.value).toBe("Trop tard")
  })

  it("supprimer un commentaire garde ses réponses, remontées au premier niveau", async () => {
    list.mockResolvedValue({ comments: [comment(1, null, "Premier"), comment(3, 1, "Réponse gardée")] })
    remove.mockResolvedValue(undefined)
    render(<ArticleComments articleId={1} viewer={viewer} />)
    await waitFor(() => expect(screen.getByText("Réponse gardée")).toBeTruthy())
    fireEvent.click(within(item("Premier")).getAllByRole("button", { name: "Supprimer" })[0])
    await waitFor(() => expect(screen.queryByText("Premier")).toBeNull())
    expect(screen.getByText("Réponse gardée")).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Commentaires (1)" })).toBeTruthy()
  })
})
