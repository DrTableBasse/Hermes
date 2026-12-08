import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { adminErrorText, channelActionErrorText } from "@/components/admin/form"
import { api, ApiError, CRASH_MESSAGE } from "@/lib/api/client"

const fetchMock = vi.fn()

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  fetchMock.mockReset()
  vi.unstubAllGlobals()
})

const failing = async (status: number, body: unknown) => {
  fetchMock.mockResolvedValue(new Response(body === null ? "" : JSON.stringify(body), { status }))
  return api.quests.list().catch((e: ApiError) => e) as Promise<ApiError>
}

const times = (text: string) => text.split(CRASH_MESSAGE).length - 1

describe("message quand le serveur plante", () => {
  it("porte le texte demandé", () => {
    expect(CRASH_MESSAGE).toBe(
      "Le bot s'est viandé, ouvre un ticket sur le salon #nous-contacter pour contacter le staff !",
    )
  })

  it("remplace une erreur 500 sans détail", async () => {
    expect((await failing(500, null)).message).toBe(CRASH_MESSAGE)
  })

  it("garde devant le détail rédigé par le serveur", async () => {
    const error = await failing(503, { detail: "Bot injoignable : réessayez dans un instant" })
    expect(error.message).toBe(`Bot injoignable : réessayez dans un instant. ${CRASH_MESSAGE}`)
  })

  it("laisse un refus tel quel", async () => {
    expect((await failing(409, { detail: "Quota atteint" })).message).toBe("Quota atteint")
  })

  it.each([500, 502, 503, 504])("apparaît une seule fois dans l’administration (%i)", (status) => {
    expect(times(adminErrorText(new ApiError(status, CRASH_MESSAGE)))).toBe(1)
    expect(times(channelActionErrorText(new ApiError(status, CRASH_MESSAGE)))).toBe(1)
  })
})

describe("plateforme de diffusion muette (424)", () => {
  it("affiche son message, sans « Le bot s'est viandé »", () => {
    const text = "La plateforme ne répond pas : rien n'a été enregistré, réessaie"
    expect(adminErrorText(new ApiError(424, text))).toBe(text)
  })
})
