import { describe, expect, it } from "vitest"
import { isPushAvailable, urlBase64ToUint8Array } from "@/lib/push"

const full = { isSecureContext: true, hasServiceWorker: true, hasPushManager: true, hasNotification: true }

describe("isPushAvailable", () => {
  it("disponible sur une page sécurisée avec service worker, push et notifications", () => {
    expect(isPushAvailable(full)).toBe("ok")
  })

  it("origine non sécurisée (HTTP sur adresse locale) : insecure, même si le reste est présent", () => {
    expect(isPushAvailable({ ...full, isSecureContext: false })).toBe("insecure")
  })

  it.each([
    { hasServiceWorker: false },
    { hasPushManager: false },
    { hasNotification: false },
  ])("navigateur sans une des API (%o) : unsupported", missing => {
    expect(isPushAvailable({ ...full, ...missing })).toBe("unsupported")
  })

  it("l'origine non sécurisée prime sur le manque d'API (le message utile est le HTTPS)", () => {
    expect(isPushAvailable({ isSecureContext: false, hasServiceWorker: false, hasPushManager: false, hasNotification: false })).toBe("insecure")
  })
})

describe("urlBase64ToUint8Array", () => {
  it("décode la base64 « URL » de la clé VAPID (sans remplissage, tirets et soulignés)", () => {
    // « ??>> » en base64 classique : "Pz8+Pg==" ; en base64 URL sans remplissage : "Pz8-Pg"
    expect(Array.from(urlBase64ToUint8Array("Pz8-Pg"))).toEqual([63, 63, 62, 62])
    expect(Array.from(urlBase64ToUint8Array("_-8"))).toEqual([255, 239])
  })
})
