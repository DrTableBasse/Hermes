import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const client = vi.hoisted(() => ({
  api: {
    voiceRooms: {
      renew: vi.fn(), abandon: vi.fn(), admin: vi.fn(), messages: vi.fn(), setConfig: vi.fn(), end: vi.fn(),
      ban: vi.fn(), unban: vi.fn(),
    },
  },
}))
vi.mock("@/lib/api/client", () => client)
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }))

import { VoiceRoomAdmin } from "@/components/shop/voice-room-admin"
import { VoiceRoomPanel } from "@/components/shop/voice-room-panel"

const rooms = client.api.voiceRooms
const rental = { id: 7, status: "active" as const, expires_at: "2026-12-11T10:00:00Z", abandoned: false }
const click = async (name: string | RegExp) => {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })) })
}

beforeEach(() => {
  let now = 0  // ConfirmButton ignore un clic trop proche de l’ouverture
  vi.spyOn(Date, "now").mockImplementation(() => (now += 1000))
  rooms.renew.mockResolvedValue({ balance: 10, expires_at: "2026-12-18T10:00:00Z" })
  rooms.abandon.mockResolvedValue({ ok: true })
  rooms.end.mockResolvedValue({ ok: true })
  rooms.ban.mockResolvedValue({ ok: true })
  rooms.admin.mockResolvedValue({
    category_id: null, max_active: 10, bans: [],
    rentals: [{ id: 7, user_id: "5", name: "Bob", status: "active", expires_at: rental.expires_at, abandoned: false, end_reason: null }],
  })
  rooms.messages.mockResolvedValue({
    messages: [{
      message_id: "55", author_id: "5", author_name: "bob", original_content: "avant", content: "après",
      created_at: "2026-12-04T10:00:00Z", edited_at: "2026-12-04T10:01:00Z", deleted_at: "2026-12-04T10:02:00Z",
      attachments: [{ name: "sur.png", url: "https://x/a.png" }, { name: "piege", url: "javascript:alert(1)" }],
    }],
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("VoiceRoomPanel", () => {
  it("ne montre rien sans location", () => {
    const { container } = render(<VoiceRoomPanel rental={null} onBalance={() => {}} />)
    expect(container.textContent).toBe("")
  })

  it("renouvelle seulement après confirmation", async () => {
    const onBalance = vi.fn()
    render(<VoiceRoomPanel rental={rental} onBalance={onBalance} />)
    await click("Renouveler une semaine")
    expect(rooms.renew).not.toHaveBeenCalled()
    await click("Confirmer")
    expect(onBalance).toHaveBeenCalledWith(10)
  })

  it("affiche l’erreur de l’API", async () => {
    rooms.abandon.mockRejectedValue(new Error("Le bot est injoignable"))
    render(<VoiceRoomPanel rental={rental} onBalance={() => {}} />)
    await click("Abandonner le salon")
    await click("Confirmer")
    expect(screen.getByRole("alert").textContent).toContain("injoignable")
  })
})

describe("VoiceRoomAdmin", () => {
  it("termine et interdit après confirmation", async () => {
    await act(async () => { render(<VoiceRoomAdmin />) })
    await click("Terminer")
    expect(rooms.end).not.toHaveBeenCalled()
    await click("Confirmer")
    expect(rooms.end).toHaveBeenCalledWith(7)
    await click("Interdire")
    await click("Confirmer")
    expect(rooms.ban).toHaveBeenCalledWith("5")
  })

  it("montre le journal avec l’original, la suppression et les liens sûrs seulement", async () => {
    await act(async () => { render(<VoiceRoomAdmin />) })
    await click("Journal")
    const text = document.body.textContent ?? ""
    for (const part of ["avant", "après", "supprimé", "peuvent avoir expiré", "piege"]) expect(text).toContain(part)
    expect(screen.getByRole("link", { name: "sur.png" }).getAttribute("href")).toBe("https://x/a.png")
    expect(screen.queryByRole("link", { name: "piege" })).toBeNull()
  })
})
