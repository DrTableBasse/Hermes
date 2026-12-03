import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { TicketConversation as Conv, TicketMessage } from "@/lib/api/types"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return { api: { tickets: { messages: vi.fn(), send: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { TicketConversation } from "@/components/tickets/ticket-conversation"

const t = client.api.tickets
const msg = (id: string, over: Partial<TicketMessage> = {}): TicketMessage => ({
  id, author_id: "5", author_name: "Staff", avatar_url: null, content: `msg ${id}`, from_site: false,
  created_at: "2026-12-03T12:00:00Z", attachments: [], mine: false, ...over,
})
const conv = (messages: TicketMessage[], status: "open" | "closed" = "open"): Conv => ({
  ticket: { id: 3, ticket_number: 23, subject: "Support — Test", status }, messages,
})

const flush = () => act(async () => { await Promise.resolve() })
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers()
  t.messages.mockReset()
  t.send.mockReset()
  t.messages.mockResolvedValue(conv([msg("1"), msg("2", { mine: true, author_name: "Moi", from_site: true })]))
  t.send.mockResolvedValue({ id: "9" })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("TicketConversation", () => {
  it("affiche l'en-tête du ticket et les messages, les siens distingués", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/#0023/)
    expect(screen.getByText("msg 1")).toBeTruthy()
    expect(screen.getByText("msg 2").closest("li")!.getAttribute("data-mine")).toBe("true")
    expect(screen.getByText("msg 1").closest("li")!.getAttribute("data-mine")).toBe("false")
    expect(t.messages).toHaveBeenCalledWith(3, undefined)
  })

  it("interroge ensuite à partir du dernier message et ajoute les nouveaux sans doublon", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    t.messages.mockResolvedValue(conv([msg("3"), msg("2")]))
    await tick(5000)
    expect(t.messages).toHaveBeenLastCalledWith(3, "2")
    expect(screen.getAllByText(/^msg \d$/).map(e => e.textContent)).toEqual(["msg 1", "msg 2", "msg 3"])
  })

  it("ne rafraîchit pas quand l'onglet est caché", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    const spy = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden")
    t.messages.mockClear()
    await tick(15000)
    expect(t.messages).not.toHaveBeenCalled()
    spy.mockRestore()
  })

  it("envoie le message, vide la zone et l'affiche sans attendre le prochain relevé", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    fireEvent.change(screen.getByLabelText("Ton message"), { target: { value: "  Bonjour  " } })
    t.messages.mockResolvedValue(conv([msg("10", { mine: true, content: "Bonjour", from_site: true })]))
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Envoyer" })) })
    await flush()
    expect(t.send).toHaveBeenCalledWith(3, "Bonjour")
    expect((screen.getByLabelText("Ton message") as HTMLTextAreaElement).value).toBe("")
    expect(screen.getByText("Bonjour")).toBeTruthy()
  })

  it("n'envoie pas un message vide", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    fireEvent.change(screen.getByLabelText("Ton message"), { target: { value: "   " } })
    expect((screen.getByRole("button", { name: "Envoyer" }) as HTMLButtonElement).disabled).toBe(true)
  })

  it("garde le texte saisi quand l'envoi échoue et explique pourquoi", async () => {
    t.send.mockRejectedValue(new client.ApiError(502, "Le message n'a pas pu être envoyé, réessaie."))
    render(<TicketConversation ticketId={3} />)
    await flush()
    fireEvent.change(screen.getByLabelText("Ton message"), { target: { value: "Important" } })
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Envoyer" })) })
    expect(screen.getByRole("alert").textContent).toMatch(/pas pu être envoyé/)
    expect((screen.getByLabelText("Ton message") as HTMLTextAreaElement).value).toBe("Important")
  })

  it("ticket fermé : lecture seule, pas de zone de saisie, plus de relevé", async () => {
    t.messages.mockResolvedValue(conv([msg("1")], "closed"))
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.queryByLabelText("Ton message")).toBeNull()
    expect(screen.getByText(/ticket est fermé/)).toBeTruthy()
    t.messages.mockClear()
    await tick(15000)
    expect(t.messages).not.toHaveBeenCalled()
  })

  it("403 : message clair, pas de conversation", async () => {
    t.messages.mockRejectedValue(new client.ApiError(403, "Forbidden"))
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.getByRole("alert").textContent).toMatch(/introuvable ou ne t’appartient pas/)
    expect(screen.queryByLabelText("Ton message")).toBeNull()
  })

  it("liens des pièces jointes ; le contenu est du texte, jamais du HTML", async () => {
    t.messages.mockResolvedValue(conv([msg("1", {
      content: "<img src=x onerror=alert(1)>",
      attachments: [{ url: "https://cdn.discordapp.com/f.png", filename: "f.png", image: true }],
    })]))
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeTruthy()
    const link = screen.getByRole("link", { name: /f\.png/ })
    expect(link.getAttribute("href")).toBe("https://cdn.discordapp.com/f.png")
    expect(link.getAttribute("rel")).toBe("noopener noreferrer")
    expect(document.querySelector("img[src='x']")).toBeNull()
  })
})
