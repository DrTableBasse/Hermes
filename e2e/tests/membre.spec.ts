// Les actions d'un membre. Chaque cas vérifie un effet : la base, ou la requête reçue par le faux bot.
import type { Page } from "@playwright/test"

import { dans, rows } from "../support/actions"
import { expect, test, users } from "../support/fixtures"

const MEMBRE = users.membre.discordId
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64")

test("ouvrir un ticket", async ({ as, bot }) => {
  await bot.answer("POST", "^/tickets/open$", { body: { status: "opened", channel_id: "900000000000000402", guild_id: "900000000000000100" } })
  const page = await as("membre")
  await page.goto("/tickets")
  await page.getByLabel("Ta question").fill("Une question d'essai")
  await page.getByRole("button", { name: "Ouvrir le ticket" }).click()
  await expect(page.getByRole("main")).toContainText("Ton ticket est ouvert")
  expect((await bot.calls()).find((c) => c.path === "/tickets/open")?.body).toEqual({
    user_id: MEMBRE, type_id: 9001, answers: ["Une question d'essai"],
  })
})

test("ouvrir un ticket : refus quand il y en a déjà un", async ({ as, bot }) => {
  await bot.answer("POST", "^/tickets/open$", { body: { status: "already" } })
  const page = await as("membre")
  await page.goto("/tickets")
  await page.getByLabel("Ta question").fill("Encore")
  await page.getByRole("button", { name: "Ouvrir le ticket" }).click()
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Tu as déjà un ticket ouvert.")
})

const SEND = "^/tickets/channel/900000000000000401/messages$"

test("répondre dans un ticket, avec puis sans image", async ({ as, bot }) => {
  await bot.answer("POST", SEND, { body: { status: "ok", id: "900000000000000502" } })
  const page = await as("membre")
  await page.goto("/tickets/9001")
  const message = page.getByLabel("Ton message")
  await message.fill("Une réponse d'essai")
  await page.getByRole("button", { name: "Envoyer" }).click()
  await expect(message).toHaveValue("")
  await page.getByLabel("Joindre une image").setInputFiles({ name: "essai.png", mimeType: "image/png", buffer: PNG })
  await message.fill("Avec une image")
  await page.getByRole("button", { name: "Envoyer" }).click()
  await expect(message).toHaveValue("")

  const sent = (await bot.calls()).filter((c) => c.method === "POST").map((c) => c.body as Record<string, unknown>)
  expect(sent.map((b) => b.content)).toEqual(["Une réponse d'essai", "Avec une image"])
  expect(sent[0].image_b64).toBeUndefined()
  expect(sent[1].image_b64).toBe(PNG.toString("base64"))
})

test("répondre dans un ticket : le refus du bot s'affiche", async ({ as, bot }) => {
  await bot.answer("POST", SEND, { status: 409, body: { detail: "closed" } })
  const page = await as("membre")
  await page.goto("/tickets/9001")
  await page.getByLabel("Ton message").fill("Trop tard")
  await page.getByRole("button", { name: "Envoyer" }).click()
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Le message n'a pas pu être envoyé")
})

const CLOSE = "^/tickets/channel/900000000000000401/close$"

async function demanderFermeture(page: Page) {
  await page.goto("/tickets/9001")
  await page.getByRole("button", { name: "Fermer le ticket" }).click()
  await expect(page.getByRole("main")).toContainText("Fermer ce ticket ?")
}

test("fermer un ticket : refus tant qu'une publicité attend", async ({ as, bot }) => {
  await bot.answer("POST", CLOSE, { body: { status: "ad_pending" } })
  const page = await as("membre")
  await demanderFermeture(page)
  await page.getByRole("button", { name: "Confirmer la fermeture" }).click()
  await expect(page.getByRole("main").getByRole("alert")).toContainText("La publicité de ce ticket attend")
})

test("fermer un ticket", async ({ as, bot }) => {
  await bot.answer("POST", CLOSE, { body: { status: "closed" } })
  const page = await as("membre")
  await demanderFermeture(page)
  await bot.answer("GET", SEND, { body: { status: "closed", messages: [] } })
  await page.getByRole("button", { name: "Confirmer la fermeture" }).click()
  await expect(page.getByRole("main")).toContainText("Ce ticket est fermé")
  expect((await bot.calls()).find((c) => c.path.endsWith("/close"))?.body).toEqual({
    author_id: MEMBRE, author_name: users.membre.name,
  })
})

test("l'état-major modifie sa carte", async ({ as, db }) => {
  const page = await as("admin")
  await page.goto("/profil")
  const form = page.locator("form").filter({ has: page.getByLabel("Ta phrase") })
  await form.getByLabel("Ta phrase").fill("Toujours prêt")
  await form.getByRole("button", { name: /Enregistrer/ }).click()
  await expect(form).toContainText("Profil enregistré")
  expect(await rows(db, "SELECT motto FROM staff_profiles WHERE user_id = $1", [users.admin.discordId])).toEqual([
    { motto: "Toujours prêt" },
  ])
})

test("enregistrer puis retirer son anniversaire", async ({ as, db }) => {
  const page = await as("membre")
  await page.goto("/profil")
  const section = page.getByRole("region", { name: "Anniversaire" })
  await section.getByLabel("Mois").selectOption({ label: "mars" })
  await section.getByLabel("Jour").selectOption("14")
  await section.getByRole("button", { name: "Enregistrer" }).click()
  await expect(section).toContainText("Anniversaire enregistré.")
  expect(await rows(db, "SELECT day, month FROM birthdays WHERE user_id = $1", [MEMBRE])).toEqual([{ day: 14, month: 3 }])
  await section.getByRole("button", { name: "Retirer" }).click()
  await expect(section).toContainText("Anniversaire retiré.")
  expect(await rows(db, "SELECT 1 FROM birthdays WHERE user_id = $1", [MEMBRE])).toEqual([])
})

test("tout marquer lu", async ({ as, db }) => {
  const page = await as("membre")
  await page.goto("/")
  await page.getByRole("button", { name: /^Notifications, 1 non lue/ }).click()
  await page.getByRole("button", { name: "Tout marquer lu" }).click()
  await expect(page.getByRole("button", { name: "Notifications", exact: true })).toBeVisible()
  await expect.poll(() => rows(db, "SELECT 1 FROM user_notifications WHERE user_id = $1 AND NOT read", [MEMBRE])).toEqual([])
})

test("notifications sur cet appareil et préférences", async ({ as, db }) => {
  const page = await as("membre")
  // Le vrai abonnement passerait par les serveurs du navigateur : on le simule.
  await page.addInitScript(() => {
    let current: object | null = null
    const subscription = {
      endpoint: "https://fcm.googleapis.com/fcm/send/essai",
      toJSON: () => ({ keys: { p256dh: "cle-factice", auth: "auth-factice" } }),
      unsubscribe: async () => {
        current = null
        return true
      },
    }
    const manager = { getSubscription: async () => current, subscribe: async () => (current = subscription) }
    Object.defineProperty(ServiceWorkerRegistration.prototype, "pushManager", { get: () => manager })
    Notification.requestPermission = async () => "granted"
  })
  await page.goto("/profil/notifications")
  const mine = () => rows(db, "SELECT endpoint FROM push_subscriptions WHERE user_id = $1", [MEMBRE])
  await page.getByRole("button", { name: "Activer sur cet appareil", exact: true }).click()
  await expect(page.getByRole("button", { name: "Désactiver sur cet appareil" })).toBeVisible()
  expect(await mine()).toEqual([{ endpoint: "https://fcm.googleapis.com/fcm/send/essai" }])

  await page.getByLabel("Notifications de la cloche").click()
  await expect.poll(() => rows(db, "SELECT bell FROM push_preferences WHERE user_id = $1", [MEMBRE])).toEqual([{ bell: true }])

  await page.getByRole("button", { name: "Désactiver sur cet appareil" }).click()
  await expect(page.getByRole("button", { name: "Activer sur cet appareil", exact: true })).toBeVisible()
  expect(await mine()).toEqual([])
})

test("commenter, voter et supprimer son commentaire", async ({ as, db }) => {
  const page = await as("membre")
  await page.goto("/articles/article-essai")
  await page.getByLabel("Écrire un commentaire").fill("Un commentaire d'essai")
  await page.getByRole("button", { name: "Commenter" }).click()
  const comment = page.getByRole("listitem").filter({ hasText: "Un commentaire d'essai" })
  await expect(comment).toContainText("👍 0")

  const vote = comment.getByRole("button", { name: `Voter pour le commentaire de ${users.membre.name}` })
  await vote.click()
  await expect(vote).toContainText("👍 1")
  await page.reload()
  await expect(vote).toContainText("👍 1")
  await vote.click()
  await expect(vote).toContainText("👍 0")

  // La réponse d'un autre membre survit à la suppression du commentaire auquel elle répond.
  const autre = await as("autre")
  await autre.goto("/articles/article-essai")
  await autre.getByRole("button", { name: `Répondre à ${users.membre.name}` }).click()
  await autre.getByLabel(`Ta réponse à ${users.membre.name}`).fill("Réponse d'un autre")
  await autre.getByRole("button", { name: "Envoyer la réponse" }).click()
  const fil = autre.getByRole("listitem").filter({ hasText: "Un commentaire d'essai" })
  await expect(fil.getByRole("listitem")).toContainText("Réponse d'un autre")
  const parent = await db.query("SELECT id FROM article_comments WHERE article_id = 9001 AND parent_comment_id IS NULL")
  const lien = await db.query("SELECT parent_comment_id FROM article_comments WHERE content = 'Réponse d''un autre'")
  expect(lien.rows).toEqual([{ parent_comment_id: parent.rows[0].id }])
  await comment.getByRole("button", { name: "Supprimer" }).click()
  await expect(comment).toHaveCount(0)
  const restants = "SELECT content, parent_comment_id FROM article_comments WHERE article_id = 9001"
  expect(await rows(db, restants)).toEqual([{ content: "Réponse d'un autre", parent_comment_id: null }])
  await db.query("DELETE FROM article_comments WHERE article_id = 9001")
})

test("annoncer une partie, la rejoindre, la quitter, l'annuler", async ({ as, db }) => {
  const auteur = await as("membre")
  await auteur.goto("/jouer")
  await auteur.getByLabel("Départ").fill(dans(2))
  await auteur.getByLabel("Note").fill("Partie d'essai")
  await auteur.getByRole("button", { name: "Lancer la partie" }).click()
  const annonce = (page: Page) => page.getByRole("listitem").filter({ hasText: "Partie d'essai" })
  await expect(annonce(auteur)).toBeVisible()

  const autre = await as("autre")
  await autre.goto("/jouer")
  await annonce(autre).getByRole("button", { name: "Je viens" }).click()
  await expect(annonce(autre)).toContainText(`Avec ${users.autre.name}`)
  expect(await rows(db, "SELECT user_id FROM lfg_joins")).toEqual([{ user_id: users.autre.discordId }])
  await annonce(autre).getByRole("button", { name: "Je ne viens plus" }).click()
  await expect(annonce(autre).getByRole("button", { name: "Je viens" })).toBeVisible()
  expect(await rows(db, "SELECT user_id FROM lfg_joins")).toEqual([])

  await auteur.reload()
  await annonce(auteur).getByRole("button", { name: "Annuler l’annonce" }).click()
  await expect(annonce(auteur)).toHaveCount(0)
  expect(await rows(db, "SELECT 1 FROM lfg_posts WHERE cancelled_at IS NULL")).toEqual([])
})

test("télécharger ses données", async ({ as }) => {
  const page = await as("membre")
  await page.goto("/profil")
  const section = page.getByRole("region", { name: "Mes données" })
  const download = page.waitForEvent("download")
  await section.getByRole("button", { name: "Télécharger mes données" }).click()
  expect((await download).suggestedFilename()).toMatch(/\.zip$/)
  await expect(section).toContainText("Fichier téléchargé.")
})

test("se déconnecter détruit la session", async ({ as, db }) => {
  const page = await as("partant")
  await page.goto("/")
  await page.getByRole("banner").getByRole("button", { name: new RegExp(users.partant.name) }).click()
  await page.getByRole("button", { name: "Se déconnecter" }).click()
  await expect(page.getByRole("banner").getByRole("button", { name: "Connexion" })).toBeVisible()
  expect(await rows(db, "SELECT 1 FROM session WHERE \"userId\" = 'e2e-partant'")).toEqual([])
})
