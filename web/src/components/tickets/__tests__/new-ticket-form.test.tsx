import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { PublicTicketType } from "@/lib/api/types"

const client = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return { api: { tickets: { open: vi.fn() } }, ApiError }
})
vi.mock("@/lib/api/client", () => client)

import { NewTicketForm } from "@/components/tickets/new-ticket-form"

const types: PublicTicketType[] = [
  {
    id: 1, slug: "support", label: "Support", emoji: "🛠️", description: "Un problème, une question",
    fields: [
      { label: "Sujet", required: true, long: false, placeholder: "Résume" },
      { label: "Description", required: true, long: true, placeholder: null },
    ],
  },
  {
    id: 2, slug: "partenariat", label: "Partenariat", emoji: "🤝", description: "",
    fields: [
      { label: "Nom du serveur", required: true, long: false, placeholder: null },
      { label: "Lien", required: false, long: false, placeholder: "https://" },
    ],
  },
]

const open = client.api.tickets.open
const click = async (el: HTMLElement) => {
  await act(async () => {
    fireEvent.click(el)
  })
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

beforeEach(() => {
  open.mockReset()
  open.mockResolvedValue({ channel_id: "555", guild_id: "99" })
})
afterEach(cleanup)

describe("NewTicketForm", () => {
  it("affiche le premier type et ses champs, avec zone de texte pour un champ long", () => {
    render(<NewTicketForm types={types} />)
    expect((screen.getByLabelText("Type de ticket") as HTMLSelectElement).value).toBe("1")
    expect(screen.getByLabelText("Sujet").tagName).toBe("INPUT")
    expect(screen.getByLabelText("Description").tagName).toBe("TEXTAREA")
    expect((screen.getByLabelText("Sujet") as HTMLInputElement).placeholder).toBe("Résume")
    expect(screen.getByText("Un problème, une question")).toBeTruthy()
  })

  it("change de champs quand on change de type, sans garder les anciennes réponses", () => {
    render(<NewTicketForm types={types} />)
    type("Sujet", "ancien")
    fireEvent.change(screen.getByLabelText("Type de ticket"), { target: { value: "2" } })
    expect(screen.queryByLabelText("Sujet")).toBeNull()
    expect(screen.getByLabelText("Nom du serveur")).toBeTruthy()
    fireEvent.change(screen.getByLabelText("Type de ticket"), { target: { value: "1" } })
    expect((screen.getByLabelText("Sujet") as HTMLInputElement).value).toBe("")
  })

  it("limite la longueur des champs comme Discord (100 caractères, 1000 pour un champ long)", () => {
    render(<NewTicketForm types={types} />)
    expect((screen.getByLabelText("Sujet") as HTMLInputElement).maxLength).toBe(100)
    expect((screen.getByLabelText("Description") as HTMLTextAreaElement).maxLength).toBe(1000)
  })

  it("un champ requis vide bloque l'envoi", async () => {
    render(<NewTicketForm types={types} />)
    type("Sujet", "Mon rang")
    await click(screen.getByRole("button", { name: "Ouvrir le ticket" }))
    expect(open).not.toHaveBeenCalled()
    expect(screen.getByRole("alert").textContent).toMatch(/Description/)
  })

  it("envoie les réponses dans l'ordre des champs et affiche le lien du salon", async () => {
    render(<NewTicketForm types={types} />)
    type("Sujet", "Mon rang")
    type("Description", "Il est faux")
    await click(screen.getByRole("button", { name: "Ouvrir le ticket" }))
    expect(open).toHaveBeenCalledWith(1, ["Mon rang", "Il est faux"])
    const link = screen.getByRole("link", { name: /Ouvrir le salon/ })
    expect(link.getAttribute("href")).toBe("https://discord.com/channels/99/555")
  })

  it("409 : explique qu'un ticket est déjà ouvert", async () => {
    open.mockRejectedValue(new client.ApiError(409, "Tu as déjà un ticket ouvert."))
    render(<NewTicketForm types={types} />)
    type("Sujet", "a")
    type("Description", "b")
    await click(screen.getByRole("button", { name: "Ouvrir le ticket" }))
    expect(screen.getByRole("alert").textContent).toMatch(/déjà un ticket ouvert/)
  })

  it("422 : affiche les erreurs du formulaire renvoyées par le serveur", async () => {
    open.mockRejectedValue(new client.ApiError(422, "« Sujet » est obligatoire."))
    render(<NewTicketForm types={types} />)
    type("Sujet", "a")
    type("Description", "b")
    await click(screen.getByRole("button", { name: "Ouvrir le ticket" }))
    expect(screen.getByRole("alert").textContent).toMatch(/Sujet/)
  })

  it("403 : invite à rejoindre le serveur Discord", async () => {
    open.mockRejectedValue(new client.ApiError(403, "Rejoins d'abord le serveur Discord pour ouvrir un ticket."))
    render(<NewTicketForm types={types} />)
    type("Sujet", "a")
    type("Description", "b")
    await click(screen.getByRole("button", { name: "Ouvrir le ticket" }))
    expect(screen.getByRole("alert").textContent).toMatch(/Rejoins d'abord le serveur Discord/)
  })

  it("sans type disponible : un message, pas de formulaire", () => {
    render(<NewTicketForm types={[]} />)
    expect(screen.getByText(/Aucun type de ticket/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Ouvrir le ticket" })).toBeNull()
  })
})
