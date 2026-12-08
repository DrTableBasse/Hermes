import { describe, expect, it } from "vitest"
import { GAMES_TIMEOUT_MS, PROXY_TIMEOUT_MS, UPLOAD_TIMEOUT_MS, proxyTimeoutFor } from "@/lib/api/forward"

describe("proxyTimeoutFor", () => {
  it("envoi multipart : délai long (10 Mo sur une liaison lente)", () => {
    expect(proxyTimeoutFor("multipart/form-data; boundary=x", "tickets/7/reply", "POST")).toBe(UPLOAD_TIMEOUT_MS)
    expect(proxyTimeoutFor("Multipart/Form-Data; boundary=x")).toBe(UPLOAD_TIMEOUT_MS)
  })
  it("export des données : web-api a jusqu’à 60 s, le proxy attend plus", () => {
    expect(proxyTimeoutFor(null, "me/export", "GET")).toBe(GAMES_TIMEOUT_MS)
  })
  it("autres requêtes : délai court", () => {
    expect(proxyTimeoutFor("application/json")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor(null)).toBe(PROXY_TIMEOUT_MS)
    expect(UPLOAD_TIMEOUT_MS).toBeGreaterThan(PROXY_TIMEOUT_MS)
  })
  it("jeux : provision, réactivation, resync, création et désactivation → délai long", () => {
    expect(GAMES_TIMEOUT_MS).toBe(70_000)
    expect(proxyTimeoutFor("application/json", "admin/games/dbd/provision", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "admin/games/dbd/reactivate", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/games/resync-permissions", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/games", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "admin/games/dbd", "DELETE")).toBe(GAMES_TIMEOUT_MS)
  })
  it("tickets : la fermeture (transcription par le bot) → délai long, les messages restent courts", () => {
    expect(proxyTimeoutFor(null, "tickets/7/close", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "tickets/7/messages", "POST")).toBe(PROXY_TIMEOUT_MS)
  })
  it("jeux : lectures et édition simple → délai court", () => {
    expect(proxyTimeoutFor(null, "admin/games", "GET")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "admin/games/resync-permissions", "GET")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/games/dbd", "PUT")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "admin/stats", "GET")).toBe(PROXY_TIMEOUT_MS)
  })
  it("salons : application d'un modèle et resynchronisation staff → délai long des jeux", () => {
    expect(proxyTimeoutFor("application/json", "admin/channels/123/template/apply", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/channels/staff-resync/apply", "POST")).toBe(GAMES_TIMEOUT_MS)
  })
  it("salons : aperçus, lectures et édition → délai court", () => {
    expect(proxyTimeoutFor("application/json", "admin/channels/123/template/preview", "POST")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/channels/staff-resync/preview", "POST")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "admin/channels", "GET")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/channels", "POST")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/channels/123", "DELETE")).toBe(PROXY_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "admin/channels/123/template/apply", "GET")).toBe(PROXY_TIMEOUT_MS)
  })
  it("événements : report et annulation (MP aux inscrits) → délai long, création et inscription aussi", () => {
    expect(proxyTimeoutFor("application/json", "community-events/3", "PATCH")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "community-events/3/cancel", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "community-events/3/signup", "PUT")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor("application/json", "community-events", "POST")).toBe(GAMES_TIMEOUT_MS)
    expect(proxyTimeoutFor(null, "community-events/3", "GET")).toBe(PROXY_TIMEOUT_MS)
  })
})
