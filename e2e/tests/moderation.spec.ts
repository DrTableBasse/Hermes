// Modération, automod, contestations, commandes, accès et permissions. Les sanctions et décisions sont
// relayées au bot (requête reçue + message, succès et refus) ; le reste est écrit par web-api (base + journal).
import type { Page } from "@playwright/test"
import type pg from "pg"

import { confirmer, journal, rows } from "../support/actions"
import { recu } from "../support/bot"
import { expect, test, users } from "../support/fixtures"

const ADMIN = users.admin.discordId
const AUTRE = users.autre.discordId
const ROLE = "900000000000000202"

const echecs = async (db: pg.Client, action: string) =>
  (await rows(db, "SELECT 1 FROM audit_events WHERE actor_id = $1 AND action = $2 AND NOT success", [ADMIN, action])).length

const alerte = (page: Page) => page.getByRole("main").getByRole("alert")

async function sanctionner(page: Page) {
  await page.goto("/admin/moderation")
  const panel = page.getByRole("region", { name: "Sanctionner un membre" })
  await panel.getByRole("combobox", { name: "Membre Discord" }).fill("Chipo")
  await panel.getByRole("option", { name: users.autre.name }).click()
  await panel.getByLabel("Raison").fill("Motif du test")
  return panel
}

test("avertir, exclure temporairement, expulser et bannir", async ({ as, bot, db }) => {
  for (const path of ["^/warns$", "^/moderation/(timeout|kick|ban)$"]) await bot.answer("POST", path, { body: { success: true } })
  const panel = await sanctionner(await as("admin"))
  const status = panel.getByRole("status")
  const sanction = { user_id: AUTRE, reason: "Motif du test", moderator_id: ADMIN }
  // La raison se vide après chaque sanction.
  const raison = () => panel.getByLabel("Raison").fill("Motif du test")
  const page = panel.page()

  await panel.getByRole("button", { name: "Avertir", exact: true }).click()
  await expect(status).toContainText("Avertissement enregistré : Chipolata.")
  expect(await recu(bot, "/warns")).toEqual(sanction)

  await raison()
  await panel.getByLabel("Durée (min)").fill("15")
  await panel.getByRole("button", { name: "Exclure temporairement" }).click()
  await confirmer(page, "Exclure Chipolata temporairement ?")
  await expect(status).toContainText("Exclusion temporaire appliquée : Chipolata.")
  expect(await recu(bot, "/moderation/timeout")).toEqual({ ...sanction, duration_minutes: 15 })

  await raison()
  await panel.getByRole("button", { name: "Expulser" }).click()
  await confirmer(page, "Expulser Chipolata du serveur ?")
  await expect(status).toContainText("Membre expulsé : Chipolata.")
  expect(await recu(bot, "/moderation/kick")).toEqual(sanction)

  await raison()
  await panel.getByRole("button", { name: "Bannir" }).click()
  await confirmer(page, "Bannir Chipolata définitivement ?", "Bannir")
  await expect(status).toContainText("Membre banni : Chipolata.")
  expect(await recu(bot, "/moderation/ban")).toEqual(sanction)

  const done = await rows(db, "SELECT action FROM audit_events WHERE actor_id = $1 AND target_id = $2 AND success AND action = ANY($3) ORDER BY id",
    [ADMIN, AUTRE, ["warn", "timeout", "kick", "ban"]])
  expect(done.map((row) => row.action)).toEqual(["warn", "timeout", "kick", "ban"])
})

test("sanctionner : refus du bot", async ({ as, bot, db }) => {
  await bot.answer("POST", "^/warns$", { status: 403, body: { detail: "Hermes ne peut pas sanctionner ce membre" } })
  const panel = await sanctionner(await as("admin"))
  await panel.getByRole("button", { name: "Avertir", exact: true }).click()
  await expect(panel.getByRole("alert")).toBeVisible()
  await expect(panel.getByRole("status")).toHaveCount(0)
  expect(await echecs(db, "warn")).toBe(1)
})

test("retirer un avertissement", async ({ as, db }) => {
  const page = await as("admin")
  await page.goto("/admin/moderation")
  const list = page.getByRole("region", { name: /Sanctions du serveur/ })
  const warn = list.getByRole("listitem").filter({ hasText: "Avertissement d'essai" })
  await warn.getByRole("button", { name: "Retirer" }).click()
  await confirmer(page, "Retirer cette sanction ?", "Retirer")
  await expect(warn).toHaveCount(0)
  expect(await rows(db, "SELECT 1 FROM warn WHERE reason = 'Avertissement d''essai'")).toEqual([])
  expect(await journal(db, ADMIN, "delete_warn")).toEqual(["delete_warn"])
})

test("onglets de l'automod : un clic change de volet, le retour arrière le rétablit", async ({ as }) => {
  const page = await as("admin")
  await page.goto("/admin/automod")
  const onglets = page.getByRole("navigation", { name: "Onglets de la page" })
  const spam = page.getByRole("switch", { name: "Spam" })
  const journal = page.getByRole("region", { name: "Journal récent" })
  await expect(journal).toBeHidden()
  await onglets.getByRole("link", { name: "Journal" }).click()
  await expect(journal).toBeVisible()
  await expect(spam).toBeHidden()
  await expect(page).toHaveURL(/onglet=journal/)
  await page.goBack()
  await expect(spam).toBeVisible()
  await expect(journal).toBeHidden()
})

test("régler l'automod", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/automod")
  const spam = page.getByRole("switch", { name: "Spam" })
  await expect(spam).toHaveAttribute("aria-checked", "true")
  await spam.click()
  await expect(spam).toHaveAttribute("aria-checked", "false")
  await page.getByLabel("Infractions avant mute").fill("4")
  await page.getByRole("button", { name: "Enregistrer les seuils" }).click()
  await expect(page.getByRole("main")).toContainText("Seuils enregistrés.")
  expect(await rows(db, "SELECT spam_enabled, strike_threshold FROM automod_config")).toEqual([{ spam_enabled: false, strike_threshold: 4 }])
  expect((await bot.calls()).filter((c) => c.path === "/automod/reload")).toHaveLength(2)
  expect(await journal(db, ADMIN, "automod_config_update")).toHaveLength(2)
})

for (const [nom, action, cas, name, bouton, question] of [
  ["lever le mute", "lift", 9001, users.autre.name, "Lever le mute", "Lever le mute de Chipolata ?"],
  ["exclure", "kick", 9002, users.delegue.name, "Exclure", "Exclure Andouille du serveur ?"],
] as const) {
  test(`cas automod : ${nom}, refus puis succès`, async ({ as, bot, db }) => {
    const page = await as("admin")
    await page.goto("/admin/automod?onglet=cas")
    const row = page.getByRole("region", { name: "Cas ouverts" }).getByRole("row").filter({ hasText: name })
    const onglet = page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "Cas ouverts" })
    const aTrancher = async () => Number((await onglet.textContent())?.match(/\((\d+)\)/)?.[1] ?? 0)
    const avant = await aTrancher()
    const decide = async () => {
      await row.getByRole("button", { name: bouton }).click()
      await confirmer(page, question)
    }
    await bot.answer("POST", `^/automod/cases/${cas}/${action}$`, { body: { ok: false } })
    await decide()
    await expect(alerte(page)).toContainText("Décision non appliquée")
    await expect(row).toBeVisible()
    expect(await echecs(db, `automod_case_${action}`)).toBe(1)

    await bot.answer("POST", `^/automod/cases/${cas}/${action}$`, { body: { ok: true } })
    await decide()
    await expect(row).toHaveCount(0)
    await expect.poll(aTrancher).toBe(avant - 1)
    expect(await recu(bot, `/automod/cases/${cas}/${action}`)).toEqual({ actor_name: users.admin.name })
    expect(await journal(db, ADMIN, `automod_case_${action}`)).toHaveLength(1)
  })
}

test("auditer puis corriger le rôle de mute", async ({ as, bot, db }) => {
  await bot.answer("GET", "^/automod/audit$", {
    body: { gaps: [{ channel_id: "900000000000000301", name: "général", missing: ["send_messages"], overridden_by: [] }] },
  })
  const page = await as("admin")
  await page.goto("/admin/automod")
  await page.getByRole("button", { name: "Auditer le rôle de mute" }).click()
  const corriger = async () => {
    await page.getByRole("button", { name: "Corriger les salons" }).click()
    await confirmer(page, /Refuser l’écriture et la voix/, "Corriger")
  }
  await bot.answer("POST", "^/automod/audit/fix$", { status: 500, body: { detail: "panne" } })
  await corriger()
  await expect(alerte(page)).toBeVisible()
  expect(await echecs(db, "automod_audit_fix")).toBe(1)

  await bot.answer("POST", "^/automod/audit/fix$", { body: { fixed: ["900000000000000301"] } })
  await corriger()
  await expect(page.getByRole("main")).toContainText("1 salon(s) corrigé(s).")
  expect(await journal(db, ADMIN, "automod_audit_fix")).toHaveLength(1)
})

test("comptes à vérifier : approuver, puis exclusion refusée et acceptée", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/automod?onglet=cas")
  const section = page.getByRole("region", { name: "Comptes à vérifier" })
  const row = (name: string) => section.getByRole("row").filter({ hasText: name })

  await bot.answer("POST", "^/moderation/checks/9001/approve$", { body: { ok: true, outcome: "approved" } })
  await row(users.autre.name).getByRole("button", { name: "Approuver" }).click()
  await confirmer(page, "Approuver Chipolata ?")
  await expect(row(users.autre.name)).toHaveCount(0)
  expect(await recu(bot, "/moderation/checks/9001/approve")).toEqual({ actor_name: users.admin.name })

  const exclure = async () => {
    await row(users.delegue.name).getByRole("button", { name: "Exclure" }).click()
    await confirmer(page, "Exclure Andouille du serveur ?")
  }
  await bot.answer("POST", "^/moderation/checks/9002/kick$", { body: { ok: false, outcome: "failed" } })
  await exclure()
  await expect(alerte(page)).toContainText("Exclusion impossible")
  await bot.answer("POST", "^/moderation/checks/9002/kick$", { body: { ok: true, outcome: "kicked" } })
  await exclure()
  await expect(row(users.delegue.name)).toHaveCount(0)
  expect(await echecs(db, "member_check_kick")).toBe(1)
  expect(await journal(db, ADMIN, "member_check_%")).toEqual(["member_check_approve", "member_check_kick"])
})

test("contestations : accepter, puis refuser (déjà tranchée, puis succès)", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/automod?onglet=cas")
  const section = page.getByRole("region", { name: "Contestations" })
  const row = (name: string) => section.getByRole("row").filter({ hasText: name })

  await bot.answer("POST", "^/moderation/appeals/9001/accept$", { body: { ok: true } })
  await row(users.autre.name).getByRole("button", { name: "Accepter" }).click()
  await confirmer(page, /Accepter la contestation de Chipolata/)
  await expect(row(users.autre.name)).toHaveCount(0)
  expect(await recu(bot, "/moderation/appeals/9001/accept")).toEqual({ actor_name: users.admin.name })

  const refuser = async () => {
    await row(users.delegue.name).getByRole("button", { name: "Refuser" }).click()
    await confirmer(page, "Refuser la contestation de Andouille ?")
  }
  await bot.answer("POST", "^/moderation/appeals/9002/reject$", { body: { ok: false } })
  await refuser()
  await expect(alerte(page)).toContainText("déjà tranchée")
  await bot.answer("POST", "^/moderation/appeals/9002/reject$", { body: { ok: true } })
  await refuser()
  await expect(row(users.delegue.name)).toHaveCount(0)
  expect(await journal(db, ADMIN, "appeal_%")).toEqual(["appeal_accept", "appeal_reject"])
})

test("couper une commande : refus puis succès", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/commandes")
  const toggle = page.getByRole("switch", { name: "/portefeuille" })

  await bot.answer("POST", "^/commands/toggle$", { status: 400, body: { detail: "Commande protégée" } })
  await toggle.click()
  await expect(alerte(page)).toContainText("/portefeuille : ")
  await expect(toggle).toHaveAttribute("aria-checked", "true")
  expect(await echecs(db, "command_toggle")).toBe(1)

  await bot.answer("POST", "^/commands/toggle$", { body: { success: true } })
  await toggle.click()
  await expect(toggle).toHaveAttribute("aria-checked", "false")
  const sent = (await bot.calls()).filter((c) => c.path === "/commands/toggle").at(-1)?.body
  expect(sent).toEqual({ command_name: "portefeuille", enabled: false, moderator_id: ADMIN, guild_id: "900000000000000100" })
  expect(await journal(db, ADMIN, "command_toggle")).toEqual(["command_toggle"])
})

const droits = (db: pg.Client) =>
  rows(db, "SELECT permission FROM site_permissions WHERE discord_role_id = $1 ORDER BY permission", [ROLE])

test("donner un droit du site à un rôle, puis par lot", async ({ as, db }) => {
  const page = await as("admin")
  await page.goto("/admin/acces")
  const role = page.getByRole("region", { name: "Membre", exact: true })
  await role.getByRole("checkbox", { name: "Voir la modération et le journal" }).check()
  await role.getByRole("button", { name: "Enregistrer" }).click()
  await expect(role.getByRole("status")).toContainText("Accès de « Membre » enregistrés")
  expect(await droits(db)).toEqual([{ permission: "moderation.view" }])

  await page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "Par groupe" }).click()
  const lot = page.getByRole("region", { name: "Groupe de rôles" })
  await lot.getByRole("button", { name: "Configurer un groupe de rôles" }).click()
  await lot.getByRole("checkbox", { name: "Membre", exact: true }).check()
  await lot.getByRole("checkbox", { name: "Voir l'analytique" }).check()
  await lot.getByRole("button", { name: "Appliquer…" }).click()
  await lot.getByRole("button", { name: "Confirmer pour 1 rôle" }).click()
  await expect(lot).toContainText("1 rôle modifié sur 1.")
  expect(await droits(db)).toEqual([{ permission: "analytics.view" }, { permission: "moderation.view" }])
  expect(await journal(db, ADMIN, "update")).toHaveLength(2)
})

test("changer une permission Discord : refus du bot puis succès", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/permissions")
  await page.getByLabel("Rôle", { exact: true }).selectOption(ROLE)
  const panel = page.getByRole("tabpanel", { name: "Discord" })
  const enregistrer = async () => {
    await panel.getByRole("checkbox", { name: "Envoyer des messages", exact: true }).check()
    await panel.getByRole("button", { name: "Enregistrer", exact: true }).click()
    await panel.getByRole("button", { name: "Confirmer l’enregistrement" }).click()
  }
  const path = `^/discord/roles/${ROLE}/permissions$`
  await bot.answer("PATCH", path, { status: 403, body: { detail: "Ce rôle n'est pas sous le rôle le plus haut du bot" } })
  await enregistrer()
  await expect(panel.getByRole("alert")).toContainText("rôle le plus haut du bot")
  expect(await echecs(db, "role_permissions_update")).toBe(1)

  await bot.answer("PATCH", path, { body: { role: { id: ROLE, name: "Membre", position: 1, managed: false, is_default: false, permissions: 3072 } } })
  await panel.getByRole("button", { name: "Annuler les changements" }).click()
  await enregistrer()
  await expect(panel.getByRole("status")).toContainText("Permissions de « Membre » enregistrées sur Discord.")
  const sent = (await bot.calls()).filter((c) => c.method === "PATCH").at(-1)?.body
  expect(sent).toEqual({ actor_id: ADMIN, actor_name: users.admin.name, permissions: 3072, confirm_administrator: false })
  expect(await journal(db, ADMIN, "role_permissions_update")).toHaveLength(1)
})

test("restreindre une commande Hermes, puis la rouvrir quand le bot ne relit pas", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/permissions")
  await page.getByRole("tab", { name: "Hermes" }).click()
  const command = page.getByRole("region", { name: "/portefeuille" })
  const allowed = () => rows(db, "SELECT role_id FROM command_permissions WHERE command_name = 'portefeuille'")

  await command.getByLabel("Rôle à autoriser pour /portefeuille").selectOption(ROLE)
  await command.getByRole("button", { name: "Restreindre à ce rôle" }).click()
  await command.getByRole("button", { name: "Enregistrer" }).click()
  await expect(command.getByRole("status")).toContainText("Seulement : Membre")
  expect(await allowed()).toEqual([{ role_id: ROLE }])
  expect(await recu(bot, "/command-permissions/reload")).toBeNull()

  await bot.answer("POST", "^/command-permissions/reload$", { status: 500, body: { detail: "panne" } })
  await command.getByRole("button", { name: "Retirer Membre" }).click()
  await command.getByRole("button", { name: "Enregistrer" }).click()
  await expect(command.getByRole("alert")).toContainText("le bot ne l’a pas encore pris en compte")
  await expect(command.getByRole("button", { name: "Réessayer" })).toBeVisible()
  expect(await allowed()).toEqual([])
  expect(await journal(db, ADMIN, "command_permissions_update")).toHaveLength(2)
})
