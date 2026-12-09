import { test as base, expect, type BrowserContext, type Page } from "@playwright/test"
import { serializeSignedCookie } from "better-call"
import pg from "pg"

import { AUTH_SECRET, users, type Role } from "./users"

const BOT = "http://127.0.0.1:3101"
// GIF d'un pixel : remplace les images de l'extérieur.
const PIXEL = Buffer.from("R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==", "base64")

type Call = { method: string; path: string; query: string; body: unknown; unknown?: boolean; invalid?: string }
type Answer = { status?: number; body?: unknown; delayMs?: number }

const control = async (path: string, body?: unknown) => {
  const res = await fetch(`${BOT}${path}`, body ? { method: "POST", body: JSON.stringify(body) } : undefined)
  return res.json()
}

const fakeBot = {
  reset: () => control("/__reset"),
  calls: () => control("/__calls") as Promise<Call[]>,
  webhooks: () => control("/__webhooks") as Promise<string[]>,
  /** Programme la réponse d'une route ; `path` est une expression régulière sur le chemin. */
  answer: (method: string, path: string, answer: Answer) => control("/__answer", { method, path, ...answer }),
}

/** Adresse propre au test : les limites de débit se comptent par test. */
const addressOf = (testId: string) => {
  let hash = 0
  for (const char of testId) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return `10.${(hash >>> 16) & 255}.${(hash >>> 8) & 255}.${hash & 255}`
}

async function sessionCookie(role: Role) {
  const line = await serializeSignedCookie("better-auth.session_token", users[role].token, AUTH_SECRET)
  return line.slice(line.indexOf("=") + 1).split(";")[0]
}

export type Fixtures = {
  /** Ouvre une page en tant que ce rôle ; `null` : visiteur. */
  as: (role: Role | null) => Promise<Page>
  bot: typeof fakeBot
  db: pg.Client
}

export const test = base.extend<Fixtures>({
  bot: [
    async ({}, use) => {
      await fakeBot.reset()
      await use(fakeBot)
      const faulty = (await fakeBot.calls()).filter((call) => call.unknown || call.invalid)
      expect(faulty, "appels au bot sans réponse déclarée ou hors contrat").toEqual([])
    },
    { auto: true },
  ],

  db: async ({}, use) => {
    const client = new pg.Client({ host: "127.0.0.1", port: 3102, user: "hermes", password: "e2e", database: "hermes" })
    await client.connect()
    await use(client)
    await client.end()
  },

  as: async ({ browser, baseURL }, use, testInfo) => {
    const contexts: BrowserContext[] = []
    await use(async (role) => {
      const ip = addressOf(`${testInfo.testId}:${role}`)
      const context = await browser.newContext({
        baseURL,
        locale: "fr-FR",
        timezoneId: "Europe/Paris",
        extraHTTPHeaders: { "x-e2e-ip": ip, "x-forwarded-for": ip },
      })
      contexts.push(context)
      // Le navigateur ne sort pas du PC. Réponse factice plutôt qu'abandon : pas d'erreur de console.
      await context.route(
        (url) => url.hostname !== "localhost",
        (route) =>
          route.request().resourceType() === "image"
            ? route.fulfill({ status: 200, contentType: "image/gif", body: PIXEL })
            : route.fulfill({ status: 200, contentType: "text/plain", body: "" }),
      )
      if (role) {
        await context.addCookies([{ name: "better-auth.session_token", value: await sessionCookie(role), url: baseURL! }])
      }
      return context.newPage()
    })
    await Promise.all(contexts.map((context) => context.close()))
  },
})

export { expect, users }
