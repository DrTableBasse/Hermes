// Boutique, tombolas et paris, salon vocal, événements. Tout est relayé au bot : on vérifie la requête
// qu'il reçoit et le message affiché, succès comme refus. L'effet en base appartient au bot.
import type { Page } from "@playwright/test"

import { confirmer, dans } from "../support/actions"
import { expect, test, users } from "../support/fixtures"

const MEMBRE = users.membre.discordId

const recu = async (calls: () => Promise<{ method: string; path: string; body: unknown }[]>, path: string) =>
  (await calls()).find((c) => c.method === "POST" && c.path === path)?.body

async function acheter(page: Page) {
  await page.goto("/boutique")
  await page.getByRole("button", { name: "Acheter Titre d'essai" }).click()
  await page.getByRole("button", { name: "Confirmer Titre d'essai, 50 pièces" }).click()
}

test("acheter un article", async ({ as, bot }) => {
  await bot.answer("POST", "^/shop/buy$", { body: { status: "bought", balance: 950 } })
  const page = await as("membre")
  await acheter(page)
  await expect(page.getByRole("main")).toContainText("Achat effectué.")
  await expect(page.getByTestId("balance")).toContainText("950")
  expect(await recu(bot.calls, "/shop/buy")).toEqual({ user_id: MEMBRE, item_id: 9001 })
})

test("acheter un article : refus", async ({ as, bot }) => {
  await bot.answer("POST", "^/shop/buy$", { body: { status: "owned" } })
  const page = await as("membre")
  await acheter(page)
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Tu as déjà cet article.")
})

const PARI = {
  id: 7, kind: "bet", title: "Pari d'essai", options: ["Oui", "Non"], prize: null, pot: 0, ticket_price: 1,
  max_per_user: 100, closes_at: "2099-01-01T00:00:00+00:00", totals: [0, 0], mine: null, creator: false,
}

async function miser(page: Page) {
  await page.goto("/boutique")
  await page.getByLabel("Mise pour Pari d'essai").fill("20")
  await page.getByRole("button", { name: "Participer à Pari d'essai" }).click()
  await page.getByRole("button", { name: "Confirmer (20 pièces sur Oui)" }).click()
}

test("miser sur un pari", async ({ as, bot }) => {
  await bot.answer("GET", "^/shop/events$", { body: { events: [PARI] } })
  await bot.answer("POST", "^/shop/events/7/stake$", { body: { status: "ok", balance: 980 } })
  const page = await as("membre")
  await miser(page)
  await expect(page.getByRole("main")).toContainText("C’est noté.")
  expect(await recu(bot.calls, "/shop/events/7/stake")).toEqual({ user_id: MEMBRE, choice: 0, qty: 20 })
})

test("miser sur un pari : refus", async ({ as, bot }) => {
  await bot.answer("GET", "^/shop/events$", { body: { events: [PARI] } })
  await bot.answer("POST", "^/shop/events/7/stake$", { body: { status: "closed" } })
  const page = await as("membre")
  await miser(page)
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Les participations sont closes.")
})

test("salon vocal : refus de renouvellement, renouvellement, abandon", async ({ as, bot }) => {
  const page = await as("membre")
  await page.goto("/boutique")
  const renouveler = async () => {
    await page.getByRole("button", { name: "Renouveler une semaine" }).click()
    await confirmer(page, "Payer une semaine de plus ?")
  }
  await bot.answer("POST", "^/voice-rooms/renew$", { body: { status: "too_far" } })
  await renouveler()
  await expect(page.getByRole("main").getByRole("alert")).toContainText("4 semaines d'avance")

  await bot.answer("POST", "^/voice-rooms/renew$", { body: { status: "renewed", balance: 900, expires_at: "2099-01-01T00:00:00+00:00" } })
  await renouveler()
  await expect(page.getByRole("main")).toContainText("Salon renouvelé.")

  await bot.answer("POST", "^/voice-rooms/abandon$", { body: { status: "abandoned" } })
  await page.getByRole("button", { name: "Abandonner le salon" }).click()
  await confirmer(page, "Ne plus renouveler ce salon ?")
  await expect(page.getByRole("main")).toContainText("C’est noté : plus de rappel.")
  expect(await recu(bot.calls, "/voice-rooms/abandon")).toEqual({ user_id: MEMBRE })
})

async function proposer(page: Page) {
  await page.goto("/evenements")
  await page.getByRole("button", { name: "Proposer un événement" }).click()
  await page.getByLabel("Titre").fill("Soirée proposée")
  await page.getByLabel("Début (heure de Paris)").fill(dans(48))
  await page.getByLabel("Durée (minutes)").fill("90")
  await page.getByLabel("Jeu (facultatif)").selectOption({ label: "Jeu d'essai" })
  await page.getByRole("button", { name: "Publier l’événement" }).click()
}

test("proposer un événement", async ({ as, bot }) => {
  await bot.answer("POST", "^/community-events$", { body: { status: "ok", id: 12 } })
  const page = await as("membre")
  await proposer(page)
  await expect(page.getByRole("main")).toContainText("Événement publié.")
  expect(await recu(bot.calls, "/community-events")).toMatchObject({
    actor_id: MEMBRE, title: "Soirée proposée", minutes: 90, game_key: "essai",
  })
})

test("proposer un événement : limite atteinte", async ({ as, bot }) => {
  await bot.answer("POST", "^/community-events$", { body: { status: "quota", error: "Limite d'essai atteinte." } })
  const page = await as("membre")
  await proposer(page)
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Limite d'essai atteinte.")
})

test("s'inscrire à un événement, avec refus", async ({ as, bot }) => {
  const page = await as("autre")
  await page.goto("/evenements/9001")
  await bot.answer("POST", "^/community-events/9001/signup$", { body: { status: "full" } })
  await page.getByRole("button", { name: "Je viens" }).click()
  await expect(page.getByRole("main").getByRole("alert")).toContainText("L'événement est complet.")

  await bot.answer("POST", "^/community-events/9001/signup$", { body: { status: "ok" } })
  // L'ancien message s'efface dès le clic : c'est la réponse du serveur qui prouve le succès.
  const [reponse] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === "PUT" && r.url().endsWith("/community-events/9001/signup")),
    page.getByRole("button", { name: "Peut-être" }).click(),
  ])
  expect(reponse.status()).toBe(200)
  await expect(page.getByRole("button", { name: "Peut-être" })).toBeEnabled()
  await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0)
  await expect
    .poll(async () => (await bot.calls()).filter((c) => c.path === "/community-events/9001/signup").map((c) => c.body))
    .toContainEqual({ user_id: users.autre.discordId, answer: "maybe" })
})

test("l'organisateur modifie puis annule son événement", async ({ as, bot }) => {
  const page = await as("membre")
  await page.goto("/evenements/9001")
  const enregistrer = async (titre: string) => {
    await page.getByRole("button", { name: "Modifier" }).click()
    await page.getByLabel("Titre").fill(titre)
    await page.getByRole("button", { name: "Enregistrer les changements" }).click()
  }
  await bot.answer("POST", "^/community-events/9001/update$", { body: { status: "forbidden", error: "Refus d'essai." } })
  await enregistrer("Titre refusé")
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Refus d'essai.")
  await page.getByRole("button", { name: "Fermer" }).click()

  await bot.answer("POST", "^/community-events/9001/update$", { body: { status: "ok", id: 9001 } })
  await enregistrer("Nouveau titre")
  await expect(page.getByRole("main")).toContainText("Événement modifié.")
  expect((await bot.calls()).filter((c) => c.path.endsWith("/update")).at(-1)?.body).toEqual({
    actor_id: MEMBRE, title: "Nouveau titre",
  })

  await bot.answer("POST", "^/community-events/9001/cancel$", { body: { status: "ok", id: 9001 } })
  await page.getByRole("button", { name: "Annuler l’événement" }).click()
  await confirmer(page, "Annuler cet événement et prévenir les inscrits ?")
  await expect(page.getByRole("main")).toContainText("Événement annulé.")
  expect(await recu(bot.calls, "/community-events/9001/cancel")).toEqual({ actor_id: MEMBRE })
})
