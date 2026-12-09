// Rédaction et galerie : web-api écrit elle-même, on vérifie la base et le journal.
import { confirmer, journal, rows } from "../support/actions"
import { expect, test, users } from "../support/fixtures"

const ADMIN = users.admin.discordId
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64")

test("créer et supprimer une étiquette", async ({ as, db }) => {
  const page = await as("admin")
  page.on("dialog", (dialog) => void dialog.accept())
  await page.goto("/articles")
  await page.getByRole("button", { name: "Gérer les tags" }).click()
  await page.getByLabel("Nom").fill("Etiquette-essai")
  await page.getByRole("button", { name: "Créer", exact: true }).click()
  const remove = page.getByRole("button", { name: "Supprimer le tag Etiquette-essai" })
  await expect(remove).toBeVisible()
  expect(await rows(db, "SELECT name FROM tags")).toEqual([{ name: "Etiquette-essai" }])
  await remove.click()
  await expect(remove).toHaveCount(0)
  expect(await rows(db, "SELECT name FROM tags")).toEqual([])
  expect(await journal(db, ADMIN, "tag_%")).toEqual(["tag_create", "tag_delete"])
})

test("écrire, illustrer, publier puis supprimer un article", async ({ as, db }) => {
  const page = await as("admin")
  page.on("dialog", (dialog) => void dialog.accept())
  const article = () => rows(db, "SELECT title, published, content FROM articles WHERE id <> 9001")

  await page.goto("/editeur/nouveau")
  await page.getByLabel("Titre de l'article").fill("Billet écrit par le test")
  await page.getByLabel("Contenu de l'article (Markdown)").fill("Premier jet.")
  await page.getByLabel("Fichier image à insérer").setInputFiles({ name: "essai.png", mimeType: "image/png", buffer: PNG })
  await expect(page.getByLabel("Contenu de l'article (Markdown)")).toHaveValue(/!\[essai\.png\]\(\/media\//)
  await page.getByRole("button", { name: "Brouillon" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Billet écrit par le test")
  expect(await article()).toEqual([expect.objectContaining({ title: "Billet écrit par le test", published: false })])

  await page.getByRole("link", { name: "Modifier" }).click()
  await page.getByLabel("Titre de l'article").fill("Billet publié par le test")
  await page.getByRole("button", { name: "Mettre à jour et publier" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Billet publié par le test")
  expect(await article()).toEqual([expect.objectContaining({ title: "Billet publié par le test", published: true })])

  await page.getByRole("button", { name: "Supprimer", exact: true }).click()
  await expect(page).toHaveURL(/\/articles$/)
  expect(await article()).toEqual([])
  expect(await journal(db, ADMIN, "article_%")).toEqual(["article_create", "article_update", "article_delete"])
  expect(await journal(db, ADMIN, "media_%")).toEqual(["media_upload"])
})

test("masquer, réafficher puis supprimer un élément de la galerie", async ({ as, db }) => {
  const page = await as("admin")
  await page.goto("/admin/galerie")
  const item = page.getByRole("listitem").filter({ hasText: users.membre.name }).filter({ hasText: "Ouvrir le clip" })
  const hidden = () => rows(db, "SELECT hidden FROM gallery_items WHERE id = 9001")
  await item.getByRole("button", { name: "Masquer" }).click()
  await expect(item).toContainText("Élément masqué du site.")
  expect(await hidden()).toEqual([{ hidden: true }])
  await item.getByRole("button", { name: "Afficher" }).click()
  await expect(item).toContainText("Élément de nouveau visible.")
  expect(await hidden()).toEqual([{ hidden: false }])
  await item.getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, "Supprimer définitivement ?", "Supprimer")
  await expect(page.getByRole("main")).toContainText("Élément supprimé.")
  expect(await hidden()).toEqual([])
  expect(await journal(db, ADMIN, "gallery_%")).toEqual(["gallery_update", "gallery_update", "gallery_delete"])
})
