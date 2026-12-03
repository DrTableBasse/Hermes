import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const cookieJar = vi.hoisted(() => new Map<string, string>())
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (cookieJar.has(name) ? { value: cookieJar.get(name) } : undefined) }),
}))
const notFound = vi.hoisted(() => vi.fn(() => { throw new Error("NEXT_NOT_FOUND") }))
vi.mock("next/navigation", () => ({ notFound }))
vi.mock("@/components/tickets/ticket-conversation", () => ({
  TicketConversation: ({ ticketId }: { ticketId: number }) => <div data-testid="conv">{ticketId}</div>,
}))

import TicketPage from "@/app/[locale]/tickets/[id]/page"

const run = (id: string) => TicketPage({ params: Promise.resolve({ id }) })

beforeEach(() => cookieJar.set("better-auth.session_token", "tok"))
afterEach(() => {
  cleanup()
  cookieJar.clear()
  vi.clearAllMocks()
})

describe("page /tickets/[id]", () => {
  it("affiche la discussion du ticket demandé", async () => {
    render(await run("23"))
    expect(screen.getByTestId("conv").textContent).toBe("23")
  })

  it.each(["abc", "0", "-3", "1.5", "12abc"])("identifiant invalide « %s » : 404", async id => {
    await expect(run(id)).rejects.toThrow("NEXT_NOT_FOUND")
    expect(notFound).toHaveBeenCalled()
  })

  it("sans session : invite à se connecter, pas de discussion", async () => {
    cookieJar.clear()
    render(await run("23"))
    expect(screen.queryByTestId("conv")).toBeNull()
    expect(screen.getByRole("status").textContent).toMatch(/Connecte-toi/)
  })
})
