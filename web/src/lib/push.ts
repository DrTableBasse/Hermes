/**
 * Web Push côté navigateur : détection, enregistrement du service worker et abonnement.
 * Les notifications exigent une page sécurisée (HTTPS ou localhost) : sinon `insecure`.
 */
import { api } from "@/lib/api/client"

export type Availability = "ok" | "insecure" | "unsupported"

export type PushEnv = {
  isSecureContext: boolean
  hasServiceWorker: boolean
  hasPushManager: boolean
  hasNotification: boolean
}

/** Décision pure : l'origine non sécurisée prime, puisque le HTTPS est ce que le membre peut corriger. */
export function isPushAvailable(env: PushEnv): Availability {
  if (!env.isSecureContext) return "insecure"
  if (!env.hasServiceWorker || !env.hasPushManager || !env.hasNotification) return "unsupported"
  return "ok"
}

export function checkAvailability(): Availability {
  if (typeof window === "undefined") return "unsupported"
  return isPushAvailable({
    isSecureContext: window.isSecureContext,
    hasServiceWorker: "serviceWorker" in navigator,
    hasPushManager: "PushManager" in window,
    hasNotification: "Notification" in window,
  })
}

/** Clé VAPID publique (base64 « URL » sans remplissage) vers les octets attendus par `subscribe`. */
export function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4)
  const raw = atob(padded.replace(/-/g, "+").replace(/_/g, "/"))
  const out = new Uint8Array(raw.length)
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out
}

async function registration(): Promise<ServiceWorkerRegistration> {
  return navigator.serviceWorker.register("/sw.js")
}

/** Vrai si cet appareil est déjà abonné (le navigateur fait foi). */
export async function hasLocalSubscription(): Promise<boolean> {
  try {
    const reg = await navigator.serviceWorker.getRegistration("/sw.js")
    return (await reg?.pushManager.getSubscription()) != null
  } catch {
    return false
  }
}

/** Demande l'autorisation, abonne cet appareil et l'enregistre côté serveur. Lève en cas de refus. */
export async function subscribeThisDevice(publicKey: string): Promise<void> {
  const permission = await Notification.requestPermission()
  if (permission !== "granted") throw new Error("permission refusée")
  const reg = await registration()
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(publicKey) }))
  const json = sub.toJSON()
  await api.push.subscribe({
    endpoint: sub.endpoint,
    keys: { p256dh: json.keys?.p256dh ?? "", auth: json.keys?.auth ?? "" },
  })
}

export async function unsubscribeThisDevice(): Promise<void> {
  const reg = await navigator.serviceWorker.getRegistration("/sw.js")
  const sub = await reg?.pushManager.getSubscription()
  if (!sub) return
  await api.push.unsubscribe(sub.endpoint)
  await sub.unsubscribe()
}
