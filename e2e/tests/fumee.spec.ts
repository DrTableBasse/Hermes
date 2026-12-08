import { expect, test, users } from "../support/fixtures"

test("un visiteur voit l'accueil", async ({ as }) => {
  const page = await as(null)
  const response = await page.goto("/")
  expect(response?.status()).toBe(200)
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
})

test("un membre connecté voit son profil", async ({ as }) => {
  const page = await as("membre")
  await page.goto("/profil")
  await expect(page.getByRole("main")).toContainText(users.membre.name)
})

test("l'administrateur ouvre l'administration", async ({ as }) => {
  const page = await as("admin")
  await page.goto("/admin")
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
  await expect(page.getByRole("main")).not.toContainText("Erreur 403")
})

test("un membre n'ouvre pas l'administration", async ({ as }) => {
  const page = await as("membre")
  await page.goto("/admin")
  await expect(page.getByRole("main")).toContainText("Erreur 403")
})

test("la navigation montre la personne connectée", async ({ as }) => {
  const page = await as("membre")
  await page.goto("/")
  await expect(page.getByRole("banner")).toContainText(users.membre.name)
})
