// Pannes du bot : ce que lit la personne, et ce qui part dans le salon d'alertes.
import type { Page } from "@playwright/test"

import { confirmer } from "../support/actions"
import { expect, test } from "../support/fixtures"

async function acheter(page: Page) {
  await page.goto("/boutique")
  await page.getByRole("button", { name: "Acheter Titre d'essai" }).click()
  await page.getByRole("button", { name: "Confirmer Titre d'essai, 50 pièces" }).click()
}

test("une panne du bot est dite à la personne", async ({ as, bot }) => {
  await bot.answer("POST", "^/shop/buy$", { status: 500, body: { detail: "panne voulue" } })
  const page = await as("membre")
  await acheter(page)
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Le bot s'est viandé")
})

test("un bot muet part dans le salon d'alertes", async ({ as, bot }) => {
  test.setTimeout(60_000)
  const alerte = { id: 1, platform: "youtube", name: "Chaîne muette", channel_id: "900000000000000301", role_id: null, message: null, enabled: true }
  await bot.answer("GET", "^/live-alerts$", {
    body: { alerts: [alerte], twitch: { configured: false, client_id: null, updated_at: null }, youtube: { configured: false, updated_at: null } },
  })
  // web-api attend ce retrait 1,5 s : au-delà, le bot est tenu pour muet.
  await bot.answer("POST", "^/live-alerts/1/remove$", { delayMs: 5_000, body: { status: "ok" } })
  const page = await as("admin")
  await page.goto("/admin/streamers")
  await page.getByRole("button", { name: "Retirer" }).click()
  await confirmer(page, "Retirer Chaîne muette ?", "Retirer")
  await expect(page.getByRole("main").getByRole("status")).toContainText("Le bot s'est viandé")
  const recues = async () => (await bot.webhooks()).join("\n")
  await expect.poll(recues, { timeout: 40_000 }).toContain("/live-alerts/:id/remove")
  // Le texte de l'alerte, et un ping réservé à la seule personne configurée.
  const alerteRecue = await recues()
  expect(alerteRecue).toContain("Le bot n'a pas r")
  expect(alerteRecue).toContain("<@900000000000000004>")
  expect(alerteRecue).toMatch(/"users":\s*\["900000000000000004"\]/)
})
