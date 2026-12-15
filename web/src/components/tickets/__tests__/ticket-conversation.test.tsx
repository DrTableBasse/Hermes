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
  return { api: { tickets: { messages: vi.fn(), send: vi.fn(), sendImage: vi.fn(), close: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { TicketConversation } from "@/components/tickets/ticket-conversation"

const t = client.api.tickets
const msg = (id: string, over: Partial<TicketMessage> = {}): TicketMessage => ({
  id, author_id: "5", author_name: "Staff", avatar_url: null, content: `msg ${id}`, from_site: false,
  created_at: "2026-12-03T12:00:00Z", attachments: [], mine: false, ...over,
})
const conv = (messages: TicketMessage[], status: "open" | "closed" = "open", awaiting: "staff" | "member" = "staff"): Conv => ({
  ticket: { id: 3, ticket_number: 23, subject: "Support — Test", status, awaiting: status === "open" ? awaiting : null }, messages,
})

const flush = () => act(async () => { await Promise.resolve() })
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers()
  t.messages.mockReset()
  t.send.mockReset()
  t.sendImage.mockReset()
  t.close.mockReset()
  t.close.mockResolvedValue({ ok: true })
  t.sendImage.mockResolvedValue({ id: "11" })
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

  it("indicateur : en attente du staff, ou le staff a répondu, ou rien si fermé", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.getByRole("status").textContent).toMatch(/En attente d’une réponse du staff/)
    cleanup()
    t.messages.mockResolvedValue(conv([msg("1")], "open", "member"))
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.getByRole("status").textContent).toMatch(/Le staff a répondu/)
    cleanup()
    t.messages.mockResolvedValue(conv([msg("1")], "closed"))
    render(<TicketConversation ticketId={3} />)
    await flush()
    expect(screen.queryByText(/En attente d’une réponse|Le staff a répondu/)).toBeNull()
  })

  it("envoie une image seule, légende facultative, puis vide le choix", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    const file = new File(["x"], "capture.png", { type: "image/png" })
    fireEvent.change(screen.getByLabelText("Joindre une image"), { target: { files: [file] } })
    expect(screen.getByText("capture.png")).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Envoyer" })) })
    await flush()
    expect(t.sendImage).toHaveBeenCalledWith(3, file, "")
    expect(t.send).not.toHaveBeenCalled()
    expect(screen.queryByText("capture.png")).toBeNull()
  })

  it("image et texte ensemble : le texte sert de légende", async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    const file = new File(["x"], "a.jpg", { type: "image/jpeg" })
    fireEvent.change(screen.getByLabelText("Joindre une image"), { target: { files: [file] } })
    fireEvent.change(screen.getByLabelText("Ton message"), { target: { value: " Voici " } })
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Envoyer" })) })
    expect(t.sendImage).toHaveBeenCalledWith(3, file, "Voici")
  })

  it.each([
    ["document.pdf", "application/pdf", 10],
    ["grosse.png", "image/png", 5 * 1024 * 1024 + 1],
  ])("refuse tout de suite %s (type ou taille) sans appeler l'API", async (name, type, size) => {
    render(<TicketConversation ticketId={3} />)
    await flush()
    const file = new File(["x"], name, { type })
    Object.defineProperty(file, "size", { value: size })
    fireEvent.change(screen.getByLabelText("Joindre une image"), { target: { files: [file] } })
    expect(screen.getByRole("alert").textContent).toMatch(/PNG, JPEG, GIF ou WebP|5 Mo/)
    expect(screen.queryByText(name)).toBeNull()
    expect(t.sendImage).not.toHaveBeenCalled()
  })

  it("échec d'envoi d'image : message, le fichier reste choisi", async () => {
    t.sendImage.mockRejectedValue(new client.ApiError(413, "Fichier trop volumineux"))
    render(<TicketConversation ticketId={3} />)
    await flush()
    const file = new File(["x"], "a.png", { type: "image/png" })
    fireEvent.change(screen.getByLabelText("Joindre une image"), { target: { files: [file] } })
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Envoyer" })) })
    expect(screen.getByRole("alert").textContent).toMatch(/volumineux/)
    expect(screen.getByText("a.png")).toBeTruthy()
  })

  it("affiche les images jointes en aperçu cliquable", async () => {
    t.messages.mockResolvedValue(conv([msg("1", {
      attachments: [{ url: "https://cdn.discordapp.com/i.png", filename: "i.png", image: true }],
    })]))
    render(<TicketConversation ticketId={3} />)
    await flush()
    const img = document.querySelector("img[src='https://cdn.discordapp.com/i.png']") as HTMLImageElement
    expect(img).toBeTruthy()
    expect(img.getAttribute("alt")).toBe("i.png")
    expect(img.closest("a")!.getAttribute("href")).toBe("https://cdn.discordapp.com/i.png")
  })
})

describe("TicketConversation : fermeture", () => {
  const button = (name: string) => screen.getByRole("button", { name })
  const click = async (name: string) => {
    await act(async () => {
      fireEvent.click(button(name))
    })
  }
  const show = async () => {
    render(<TicketConversation ticketId={3} />)
    await flush()
  }

  it("demande confirmation avant d'appeler l'API, et se laisse annuler", async () => {
    await show()
    await click("Fermer le ticket")
    expect(t.close).not.toHaveBeenCalled()
    await click("Annuler")
    expect(screen.queryByRole("button", { name: "Confirmer la fermeture" })).toBeNull()
  })

  it("ferme le ticket et passe en lecture seule", async () => {
    await show()
    t.messages.mockResolvedValue(conv([], "closed"))
    await click("Fermer le ticket")
    await click("Confirmer la fermeture")
    expect(t.close).toHaveBeenCalledWith(3)
    expect(screen.getByText(/Ce ticket est fermé/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Fermer le ticket" })).toBeNull()
  })

  it("reste fermé si la relecture arrive avant que le bot ait noté la fermeture", async () => {
    await show() // la relecture suivante dit encore « open » (conv par défaut)
    await click("Fermer le ticket")
    await click("Confirmer la fermeture")
    await flush()
    expect(screen.getByText(/Ce ticket est fermé/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Fermer le ticket" })).toBeNull()
  })

  it("affiche le refus du serveur", async () => {
    t.close.mockRejectedValue(new client.ApiError(409, "La publicité attend."))
    await show()
    await click("Fermer le ticket")
    await click("Confirmer la fermeture")
    expect(screen.getByRole("alert").textContent).toBe("La publicité attend.")
  })

  it("n'offre rien sur un ticket fermé", async () => {
    t.messages.mockResolvedValue(conv([msg("1")], "closed"))
    await show()
    expect(screen.queryByRole("button", { name: "Fermer le ticket" })).toBeNull()
  })

  it("permet de fermer quand la discussion est injoignable (salon supprimé)", async () => {
    t.messages.mockRejectedValue(new client.ApiError(502, "x"))
    await show()
    await click("Fermer le ticket")
    await click("Confirmer la fermeture")
    expect(t.close).toHaveBeenCalledWith(3)
    expect(screen.getByRole("status").textContent).toMatch(/Ticket fermé/)
  })

  it("n'offre pas la fermeture d'un ticket qui n'est pas le sien", async () => {
    t.messages.mockRejectedValue(new client.ApiError(403, "x"))
    await show()
    expect(screen.queryByRole("button", { name: "Fermer le ticket" })).toBeNull()
  })
})
