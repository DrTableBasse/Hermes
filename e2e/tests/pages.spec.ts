// Tour de toutes les pages en visiteur, membre et administrateur, puis droits de l'administration.
import pg from "pg"
import { readdirSync } from "node:fs"
import { join, relative, sep } from "node:path"
import { fileURLToPath } from "node:url"
import type { Page } from "@playwright/test"

import { expect, test, users, type Fixtures } from "../support/fixtures"
import type { Role } from "../support/users"

/** `ok` : la page s'ouvre ; `accueil` : renvoi vers `/` ; `refus` : page 403 de l'administration. */
type Issue = "ok" | "accueil" | "refus" | "introuvable"
type Entry = { route: string; url?: string; visiteur: Issue; membre: Issue; admin: Issue }

const publique = (route: string, url?: string): Entry => ({ route, url, visiteur: "ok", membre: "ok", admin: "ok" })
const connectee = (route: string, url?: string): Entry => ({ route, url, visiteur: "accueil", membre: "ok", admin: "ok" })
const redaction = (route: string, url?: string): Entry => ({ route, url, visiteur: "accueil", membre: "accueil", admin: "ok" })
const gestion = (route: string): Entry => ({ route, visiteur: "accueil", membre: "refus", admin: "ok" })

const ADMIN_PAGES = [
  "", "/acces", "/analytique", "/automod", "/boutique", "/commandes", "/contenus", "/etat-major", "/evenements",
  "/galerie", "/jeux", "/journal", "/moderation", "/permissions", "/quetes", "/reglages", "/regles", "/roles",
  "/salons", "/streamers", "/tickets",
].map((page) => `/admin${page}`)

// Identifiants : ceux de seed.sql.
const PAGES: Entry[] = [
  publique("/"),
  publique("/articles"),
  publique("/articles/[slug]", "/articles/article-essai"),
  publique("/boutique"),
  publique("/classement"),
  publique("/comparer", `/comparer?a=${users.membre.discordId}&b=${users.autre.discordId}`),
  publique("/etat-major"),
  publique("/evenements"),
  publique("/evenements/[id]", "/evenements/9001"),
  publique("/galerie"),
  publique("/hermes"),
  publique("/jouer"),
  publique("/mentions-legales"),
  publique("/progression"),
  publique("/reglement"),
  publique("/top-semaine"),
  publique("/u/[userId]", `/u/${users.membre.discordId}`),
  connectee("/profil"),
  connectee("/profil/notifications"),
  connectee("/quetes"),
  connectee("/tickets"),
  connectee("/tickets/[id]", "/tickets/9001"),
  redaction("/editeur/nouveau"),
  redaction("/editeur/[id]", "/editeur/9001"),
  ...ADMIN_PAGES.map(gestion),
  { route: "/[...rest]", url: "/cette-page-n-existe-pas", visiteur: "introuvable", membre: "introuvable", admin: "introuvable" },
]

// Les encarts de panne du site : une page peut répondre 200 et ne rien afficher d'utile.
const PANNE = /injoignable|ne répond|viandé|indisponible|illisible/i

async function visit(page: Page, url: string, issue: Issue) {
  const faults: string[] = []
  page.on("console", (message) => {
    // La page 404 voulue fait écrire au navigateur une erreur sur son propre statut.
    if (message.type() === "error" && !(issue === "introuvable" && message.text().includes("404"))) {
      faults.push(`console : ${message.text()} ${message.location().url}`)
    }
  })
  page.on("pageerror", (error) => faults.push(`exception : ${error.message}`))
  page.on("response", (response) => {
    if (response.status() >= 500) faults.push(`${response.status()} ${response.url()}`)
  })

  const response = await page.goto(url)
  await page.waitForLoadState("networkidle")

  expect(response?.status(), url).toBe(issue === "introuvable" ? 404 : 200)
  const path = new URL(page.url()).pathname
  expect(path, url).toBe(issue === "accueil" ? "/" : url.split("?")[0])
  await expect(page.getByRole("heading", { level: 1 }).first(), url).toBeVisible()
  const main = page.getByRole("main")
  if (issue === "refus") await expect(main, url).toContainText("Erreur 403")
  else await expect(main, url).not.toContainText("Erreur 403")
  await expect(page.locator("body"), url).not.toContainText(PANNE)
  expect(faults, url).toEqual([])
}

// Les parcours d'avant ont journalisé des refus voulus, dont les motifs ressemblent aux encarts de panne :
// le tour part d'un journal vide.
let debut: Date
test.beforeAll(async () => {
  const db = new pg.Client({ host: "127.0.0.1", port: 3102, user: "hermes", password: "e2e", database: "hermes" })
  await db.connect()
  await db.query("DELETE FROM audit_events")
  debut = (await db.query("SELECT NOW() AS now")).rows[0].now
  await db.end()
})

for (const role of [null, "membre", "admin"] as const) {
  const key = role ?? "visiteur"
  for (const entry of PAGES) {
    test(`${key} : ${entry.route}`, async ({ as }) => {
      await visit(await as(role), entry.url ?? entry.route, entry[key])
    })
  }
}

// Le délégué n'a que `streamers.manage` : sa page, et le refus partout ailleurs.
for (const route of ADMIN_PAGES) {
  test(`délégué : ${route}`, async ({ as }: { as: Fixtures["as"] }) => {
    await visit(await as("delegue" satisfies Role), route, route === "/admin/streamers" ? "ok" : "refus")
  })
}

// Une page rendue sur le serveur peut avaler une erreur de web-api et répondre 200 avec un bloc en moins.
const erreursServeur = async (db: pg.Client) =>
  (await db.query("SELECT DISTINCT method, path, status FROM site_requests WHERE status >= 500 AND occurred_at >= $1", [debut])).rows

test("aucune erreur de web-api pendant le tour", async ({ db }) => {
  // Le journal des requêtes s'écrit par lots toutes les 2 s.
  await new Promise((resolve) => setTimeout(resolve, 3000))
  expect(await erreursServeur(db)).toEqual([])
})

test("une erreur de web-api serait vue", async ({ db }) => {
  const temoin = { method: "GET", path: "/temoin-e2e", status: 500 }
  await db.query("INSERT INTO site_requests (method, path, status, duration_ms) VALUES ($1, $2, $3, 1)", Object.values(temoin))
  try {
    expect(await erreursServeur(db)).toContainEqual(temoin)
  } finally {
    await db.query("DELETE FROM site_requests WHERE path = $1", [temoin.path])
  }
})

test("un encart d'erreur fait échouer le tour", async ({ as, bot }) => {
  test.fail()
  await bot.answer("GET", "^/live-alerts$", { status: 500, body: { detail: "panne voulue" } })
  await visit(await as("admin"), "/admin/streamers", "ok")
})

test("toutes les pages du site sont dans le tour", () => {
  const root = fileURLToPath(new URL("../../web/src/app/[locale]", import.meta.url))
  const routes = (readdirSync(root, { recursive: true }) as string[])
    .filter((file) => file.endsWith("page.tsx"))
    .map((file) => `/${relative(root, join(root, file, "..")).split(sep).join("/")}`.replace(/\/$/, "") || "/")
  expect(PAGES.map((entry) => entry.route).sort()).toEqual(routes.sort())
})
