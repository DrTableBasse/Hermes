// Rôles, règles, salons et modèles, jeux, quêtes. Discord passe par le bot (requête reçue + message,
// succès et refus) ; règles, jeux et quêtes ont en plus leur ligne en base, et tout est journalisé.
import type { Page } from "@playwright/test"
import type pg from "pg"

import { confirmer, journal, rows } from "../support/actions"
import { recu } from "../support/bot"
import { expect, test, users } from "../support/fixtures"

const ADMIN = users.admin.discordId
const AUTRE = users.autre.discordId
const ADMINISTRATION = "900000000000000201"
const MEMBRE = "900000000000000202"
const CATEGORIE = "900000000000000300"
const SALON = "900000000000000301"
const par = { actor_name: users.admin.name }

const echecs = async (db: pg.Client, action: string) =>
  (await rows(db, "SELECT 1 FROM audit_events WHERE actor_id = $1 AND action = $2 AND NOT success", [ADMIN, action])).length

const principal = (page: Page) => page.getByRole("main")
const refus = { status: 403, body: { detail: "Hermes n'a pas la permission" } }

test("créer, renommer et supprimer un rôle", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/roles")
  const annonce = page.getByRole("status", { name: "Rôles" })

  await page.getByRole("button", { name: "Nouveau rôle" }).click()
  const creation = page.getByRole("region", { name: "Nouveau rôle" })
  await creation.getByLabel("Nom du rôle").fill("Rôle d'essai")
  await bot.answer("POST", "^/discord/roles$", refus)
  await creation.getByRole("button", { name: "Créer le rôle" }).click()
  await expect(creation.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "role_create")).toBe(1)
  await bot.answer("POST", "^/discord/roles$", { body: { id: "900000000000000299", name: "Rôle d'essai" } })
  await creation.getByRole("button", { name: "Créer le rôle" }).click()
  await expect(annonce).toContainText("Rôle « Rôle d'essai » créé.")
  expect(await recu(bot, "/discord/roles")).toMatchObject({ ...par, name: "Rôle d'essai" })

  await bot.answer("PATCH", `^/discord/roles/${MEMBRE}$`, { body: { id: MEMBRE, name: "Membres" } })
  await page.getByRole("button", { name: "Modifier « Membre »" }).click()
  const edition = page.getByRole("region", { name: "Modifier « Membre »" })
  await edition.getByLabel("Nom du rôle").fill("Membres")
  await edition.getByRole("button", { name: "Enregistrer" }).click()
  await expect(annonce).toContainText("Rôle « Membres » enregistré.")
  expect(await recu(bot, `/discord/roles/${MEMBRE}`, "PATCH")).toEqual({ ...par, name: "Membres" })

  await bot.answer("DELETE", `^/discord/roles/${MEMBRE}$`, { body: { ok: true } })
  await page.getByRole("row").filter({ has: page.getByRole("rowheader", { name: "Membre", exact: true }) }).getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, "Supprimer « Membre » et le retirer à 3 membres ?", "Supprimer")
  await expect(annonce).toContainText("Rôle « Membre » supprimé.")
  expect(await recu(bot, `/discord/roles/${MEMBRE}`, "DELETE")).toEqual(par)
  for (const action of ["role_create", "role_update", "role_delete"]) expect(await journal(db, ADMIN, action)).toEqual([action])
})

test("attribuer un rôle en lot et suivre le travail", async ({ as, bot, db }) => {
  await bot.answer("GET", "^/discord/jobs/lot1$", { body: { state: "done", done: 1, total: 1, errors: 0 } })
  const page = await as("admin")
  await page.goto("/admin/roles?onglet=lot")
  const lot = page.getByRole("region", { name: "Attribuer en lot" })
  await lot.getByLabel("Rôle", { exact: true }).selectOption(MEMBRE)
  await lot.getByRole("combobox", { name: "Ajouter un membre" }).fill("Chipo")
  await lot.getByRole("option", { name: users.autre.name }).click()
  const envoyer = async () => {
    await lot.getByRole("button", { name: "Confirmer" }).click()
    await confirmer(page, "Ajouter « Membre » à 1 membre ?")
  }
  await bot.answer("POST", `^/discord/roles/${MEMBRE}/bulk$`, refus)
  await envoyer()
  await expect(lot.getByRole("alert")).toBeVisible()
  await bot.answer("POST", `^/discord/roles/${MEMBRE}/bulk$`, { body: { job_id: "lot1" } })
  await envoyer()
  await expect(lot.getByRole("status", { name: "Suivi du lot" })).toContainText("Terminé : 1 membre traité sur 1")
  expect(await recu(bot, `/discord/roles/${MEMBRE}/bulk`)).toEqual({ ...par, action: "add", user_ids: [AUTRE], from_role_id: null })
  expect(await journal(db, ADMIN, "member_role_bulk")).toHaveLength(1)
})

test("donner puis retirer un rôle depuis la fiche d'un membre", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/moderation")
  const fiche = page.getByRole("region", { name: "Fiche d’un membre" })
  await fiche.getByRole("combobox", { name: "Rechercher un membre" }).fill("Chipo")
  await fiche.getByRole("option", { name: users.autre.name }).click()
  const roles = fiche.getByRole("group", { name: "Rôles du membre" })
  const path = (role: string) => `/discord/members/${AUTRE}/roles/${role}`

  await roles.getByLabel("Rôle à donner").selectOption(MEMBRE)
  await bot.answer("POST", `^${path(MEMBRE)}$`, refus)
  await roles.getByRole("button", { name: "Donner" }).click()
  await expect(roles.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "member_role_add")).toBe(1)
  await bot.answer("POST", `^${path(MEMBRE)}$`, { body: { ok: true } })
  await roles.getByRole("button", { name: "Donner" }).click()
  await expect(roles.getByRole("status")).toContainText("Rôle « Membre » donné à Chipolata.")
  expect(await recu(bot, path(MEMBRE))).toEqual(par)

  await bot.answer("DELETE", `^${path(ADMINISTRATION)}$`, { body: { ok: true } })
  await roles.getByRole("list", { name: "Rôles portés" }).getByRole("button", { name: "Retirer" }).click()
  await confirmer(page, "Retirer « Administration » à Chipolata ?", "Retirer")
  await expect(roles.getByRole("status")).toContainText("Rôle « Administration » retiré à Chipolata.")
  expect(await recu(bot, path(ADMINISTRATION), "DELETE")).toEqual(par)
  expect(await journal(db, ADMIN, "member_role_%")).toEqual(expect.arrayContaining(["member_role_add", "member_role_remove"]))
})

test("créer, appliquer, modifier puis supprimer une règle", async ({ as, bot, db }) => {
  await bot.answer("GET", "^/role-rules/\\d+/preview$", {
    body: { gain: [{ id: AUTRE, name: users.autre.name }], lose: [], missing_role: false },
  })
  await bot.answer("GET", "^/discord/jobs/regle1$", {
    body: { state: "done", done: 1, total: 1, errors: 0, added: 1, removed: 0, skipped: 0 },
  })
  const page = await as("admin")
  await page.goto("/admin/regles")
  const annonce = page.getByRole("status", { name: "Règles" })
  const regles = () => rows(db, "SELECT condition_value, reconcile FROM role_rules WHERE role_id = $1", [MEMBRE])

  await page.getByRole("button", { name: "Nouvelle règle" }).click()
  const form = page.getByRole("region", { name: "Nouvelle règle" })
  await form.getByLabel("Valeur").fill("12345")
  await form.getByLabel("Rôle", { exact: true }).selectOption(MEMBRE)
  await form.getByRole("button", { name: "Créer la règle" }).click()
  await expect(annonce).toContainText("Règle créée en mode aperçu.")
  expect(await regles()).toEqual([{ condition_value: "12345", reconcile: false }])

  const row = page.getByRole("row").filter({ hasText: "Membre" })
  await row.getByRole("button", { name: "Voir l’aperçu" }).click()
  await expect(page.getByRole("list", { name: "Gagnent le rôle (1)" })).toContainText(users.autre.name)
  const valider = async () => {
    await row.getByRole("button", { name: "Valider" }).click()
    await confirmer(page, /^Appliquer « /, "Appliquer")
  }
  await bot.answer("POST", "^/role-rules/\\d+/apply$", refus)
  await valider()
  await expect(principal(page).getByRole("alert")).toBeVisible()
  expect(await echecs(db, "role_rule_apply")).toBe(1)
  await bot.answer("POST", "^/role-rules/\\d+/apply$", { body: { job_id: "regle1" } })
  await valider()
  await expect(page.getByRole("status", { name: "Application de la règle" })).toContainText("Terminé : 1 ajouté")
  await expect(row).toContainText("Appliquée")
  expect(await regles()).toEqual([{ condition_value: "12345", reconcile: true }])

  await row.getByRole("button", { name: "Modifier" }).click()
  const edition = page.getByRole("region", { name: /^Modifier la règle/ })
  await edition.getByLabel("Valeur").fill("23456")
  await edition.getByRole("button", { name: "Enregistrer" }).click()
  await expect(annonce).toContainText("Règle enregistrée.")
  expect(await regles()).toEqual([{ condition_value: "23456", reconcile: false }])

  await row.getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, /^Supprimer la règle/, "Supprimer")
  await expect(annonce).toContainText("Règle supprimée.")
  expect(await regles()).toEqual([])
  expect(await journal(db, ADMIN, "role_rule_%")).toEqual(
    ["role_rule_create", "role_rule_apply", "role_rule_update", "role_rule_update", "role_rule_delete"])
})

test("créer, renommer, déplacer et supprimer un salon", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/salons")
  const annonce = page.getByRole("status", { name: "Salons" })
  const acteur = { actor_id: ADMIN, ...par }

  await page.getByRole("button", { name: "Nouveau salon" }).click()
  const form = page.getByRole("region", { name: "Nouveau salon" })
  await form.getByLabel("Nom").fill("essai")
  await form.getByLabel("Catégorie").selectOption(CATEGORIE)
  await bot.answer("POST", "^/discord/channels$", refus)
  await form.getByRole("button", { name: "Créer le salon" }).click()
  await expect(form.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "channel_create")).toBe(1)
  await bot.answer("POST", "^/discord/channels$", { body: { id: "900000000000000399", name: "essai" } })
  await form.getByRole("button", { name: "Créer le salon" }).click()
  await expect(annonce).toContainText("Salon « essai » créé.")
  expect(await recu(bot, "/discord/channels")).toEqual({ ...acteur, name: "essai", type: "text", parent_id: CATEGORIE })

  const path = `/discord/channels/${SALON}`
  await bot.answer("PATCH", `^${path}$`, { body: { id: SALON, name: "discussion" } })
  await page.getByRole("button", { name: "Renommer « général »" }).click()
  await page.getByLabel("Nouveau nom de « général »").fill("discussion")
  await page.getByRole("button", { name: "Renommer", exact: true }).click()
  await expect(annonce).toContainText("Salon renommé en « discussion ».")
  expect(await recu(bot, path, "PATCH")).toEqual({ ...acteur, name: "discussion" })

  await page.getByRole("button", { name: "Déplacer « général »" }).click()
  await page.getByLabel("Catégorie de « général »").selectOption("")
  await page.getByRole("button", { name: "Déplacer", exact: true }).click()
  await expect(annonce).toContainText("« général » sorti de sa catégorie.")
  expect(await recu(bot, path, "PATCH")).toEqual({ ...acteur, parent_id: null })

  await bot.answer("DELETE", `^${path}$`, { body: { ok: true } })
  await page.getByRole("button", { name: "Supprimer « général »" }).click()
  await page.getByLabel(/^Retapez « général »/).fill("général")
  await page.getByRole("button", { name: "Supprimer définitivement" }).click()
  await expect(annonce).toContainText("Salon « général » supprimé.")
  expect(await recu(bot, path, "DELETE")).toEqual(acteur)
  expect(await journal(db, ADMIN, "channel\\_%")).toEqual(["channel_create", "channel_update", "channel_update", "channel_delete"])
})

const changement = {
  token: "jeton1",
  count: 1,
  channels: [{
    id: SALON, name: "général", type: "text",
    changes: [{ target_type: "role", target_id: "900000000000000100", target_name: "@everyone", action: "add", before: null, after: { allow: ["view_channel"], deny: [] } }],
  }],
}
const applique = { applied: 1, failed: [], memo_failed: [] }

test("appliquer un modèle d'accès : aperçu périmé puis succès", async ({ as, bot, db }) => {
  const base = `^/discord/channels/${SALON}/template`
  await bot.answer("POST", `${base}/preview$`, { body: changement })
  const page = await as("admin")
  await page.goto("/admin/salons")
  await page.getByRole("button", { name: "Accès… « général »" }).click()
  const panel = page.getByRole("region", { name: /Accès à/ })
  await panel.getByRole("radio", { name: /^Public/ }).check()
  const appliquer = async () => {
    await panel.getByRole("button", { name: "Voir l’aperçu" }).click()
    await expect(panel.getByRole("list", { name: "Aperçu des changements" })).toContainText("@everyone : voir oui")
    await panel.getByRole("button", { name: "Appliquer", exact: true }).click()
  }
  await bot.answer("POST", `${base}/apply$`, { status: 409, body: { detail: "L'aperçu n'est plus à jour" } })
  await appliquer()
  await expect(panel.getByRole("alert")).toContainText("aperçu")
  expect(await echecs(db, "channel_template_apply")).toBe(1)
  await bot.answer("POST", `${base}/apply$`, { body: applique })
  await appliquer()
  await expect(page.getByRole("status", { name: "Salons" })).toContainText("Accès appliqué à 1 salon.")
  expect(await recu(bot, `/discord/channels/${SALON}/template/apply`))
    .toEqual({ actor_id: ADMIN, ...par, template: "public", roles: [], sync_children: false, token: "jeton1" })
  expect(await journal(db, ADMIN, "channel_template_apply")).toHaveLength(1)
})

test("remettre à jour les salons Staff", async ({ as, bot, db }) => {
  await db.query("INSERT INTO bot_settings (key, value) VALUES ('staff_roles', $1) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", [ADMINISTRATION])
  try {
    await bot.answer("GET", "^/discord/channels/tree$", {
      body: {
        channels: [{ id: SALON, name: "général", type: "text", position: 1, parent_id: null, overwrites: 0, template: { template: "staff", roles: [MEMBRE] }, visible_to_actor: true }],
        templates: ["public", "staff"],
      },
    })
    await bot.answer("POST", "^/discord/channels/staff-resync/preview$", { body: changement })
    await bot.answer("POST", "^/discord/channels/staff-resync/apply$", { body: applique })
    const page = await as("admin")
    await page.goto("/admin/salons")
    const bandeau = page.getByRole("region", { name: "Rôles Staff modifiés" })
    await bandeau.getByRole("button", { name: "Mettre à jour les salons Staff" }).click()
    await bandeau.getByRole("button", { name: "Appliquer aux 1 salon" }).click()
    await expect(page.getByRole("status", { name: "Salons" })).toContainText("Accès appliqué à 1 salon.")
    expect(await recu(bot, "/discord/channels/staff-resync/apply")).toEqual({ actor_id: ADMIN, ...par, token: "jeton1" })
    expect(await journal(db, ADMIN, "channel_staff_resync")).toHaveLength(1)
  } finally {
    await db.query("DELETE FROM bot_settings WHERE key = 'staff_roles'")
  }
})

test("ajouter un jeu, le provisionner après un refus, puis le modifier", async ({ as, bot, db }) => {
  const jeu = () => rows(db, "SELECT name, tagline FROM site_games WHERE key = 'jeu-neuf'")
  const page = await as("admin")
  await page.goto("/admin/jeux")
  try {
    await page.getByRole("button", { name: "Ajouter un jeu" }).click()
    const form = page.getByRole("region", { name: "Nouveau jeu" })
    await form.getByLabel("Nom").fill("Jeu neuf")
    await form.getByLabel("Émoji").fill("🧪")
    await bot.answer("POST", "^/games/jeu-neuf/provision$", refus)
    await form.getByRole("button", { name: "Ajouter le jeu" }).click()
    const item = page.getByRole("listitem").filter({ hasText: "/jeu-neuf" })
    await expect(item.getByRole("alert")).toBeVisible()
    expect(await jeu()).toEqual([{ name: "Jeu neuf", tagline: null }])
    expect(await echecs(db, "game_provision")).toBe(1)

    await bot.answer("POST", "^/games/jeu-neuf/provision$", {
      body: { created: ["role", "forum"], role_id: "900000000000000298", forum_id: "900000000000000398", command: "jeu-neuf" },
    })
    await item.getByRole("button", { name: "Créer le rôle, le forum et la commande" }).click()
    await expect(item.getByRole("status")).toContainText("« Jeu neuf » prêt : rôle créé, forum créé")

    await item.getByRole("button", { name: "Modifier" }).click()
    await item.getByLabel("Accroche").fill("Accroche du test")
    await item.getByRole("button", { name: "Enregistrer" }).click()
    await expect(item.getByRole("status")).toContainText("« Jeu neuf » enregistré.")
    expect(await jeu()).toEqual([{ name: "Jeu neuf", tagline: "Accroche du test" }])
    for (const action of ["game_create", "game_provision", "game_update"]) expect(await journal(db, ADMIN, action)).toEqual([action])
  } finally {
    await db.query("DELETE FROM site_games WHERE key = 'jeu-neuf'")
  }
})

test("désactiver puis réactiver un jeu", async ({ as, bot, db }) => {
  const actif = () => rows(db, "SELECT active FROM site_games WHERE key = 'essai'")
  const page = await as("admin")
  await page.goto("/admin/jeux")
  const item = page.getByRole("listitem").filter({ hasText: "Jeu d'essai" })
  const desactiver = async () => {
    await item.getByRole("button", { name: "Désactiver" }).click()
    await confirmer(page, /^Désactiver « Jeu d'essai »/, "Désactiver")
  }
  await bot.answer("POST", "^/games/essai/archive$", refus)
  await desactiver()
  await expect(item.getByRole("alert")).toBeVisible()
  expect(await actif()).toEqual([{ active: true }])
  await bot.answer("POST", "^/games/essai/archive$", { body: { ok: true } })
  await desactiver()
  await expect(item.getByRole("status")).toContainText("désactivé")
  expect(await actif()).toEqual([{ active: false }])

  await bot.answer("POST", "^/games/essai/unarchive$", { body: { ok: true } })
  await item.getByRole("button", { name: "Réactiver" }).click()
  await expect(item.getByRole("status")).toContainText("réactivé")
  expect(await actif()).toEqual([{ active: true }])
  expect(await journal(db, ADMIN, "game_reactivate")).toEqual(["game_reactivate"])
  expect(await journal(db, ADMIN, "game_archive")).toEqual(["game_archive"])
})

test("créer, modifier et supprimer une quête, puis déployer un tirage", async ({ as, db }) => {
  const page = await as("admin")
  await page.goto("/admin/quetes?onglet=bibliotheque")
  const library = page.getByRole("region", { name: /^Bibliothèque/ })
  const quete = () => rows(db, "SELECT title, target_value FROM quest_templates WHERE title LIKE 'Quête du test%'")

  await library.getByRole("button", { name: "Nouvelle quête" }).click()
  await library.getByLabel("Titre").fill("Quête du test")
  await library.getByRole("button", { name: "Créer", exact: true }).click()
  const item = library.getByRole("listitem").filter({ hasText: "Quête du test" })
  await expect(item).toBeVisible()
  expect(await quete()).toEqual([{ title: "Quête du test", target_value: 100 }])

  await item.getByRole("button", { name: "Modifier" }).click()
  await library.getByLabel("Objectif").fill("42")
  await library.getByRole("button", { name: "Enregistrer" }).click()
  await expect(item).toContainText("objectif 42")
  expect(await quete()).toEqual([{ title: "Quête du test", target_value: 42 }])

  await item.getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, "Supprimer « Quête du test » ?", "Supprimer")
  await expect(item).toHaveCount(0)
  expect(await quete()).toEqual([])

  await page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "En cours" }).click()
  const enCours = page.getByRole("region", { name: "Quêtes en cours" })
  await enCours.getByRole("button", { name: "Déployer de nouvelles quêtes" }).click()
  await confirmer(page, "Remplacer les quêtes en cours par un nouveau tirage ?", "Déployer")
  await expect(enCours.getByRole("status")).toContainText("quête(s) déployée(s)")
  expect((await rows(db, "SELECT 1 FROM weekly_quests WHERE is_active")).length).toBeGreaterThan(0)
  expect(await journal(db, ADMIN, "quest_%")).toEqual(
    ["quest_template_create", "quest_template_update", "quest_template_delete", "quest_deploy"])
})
