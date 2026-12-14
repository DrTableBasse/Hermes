// Réglages et contenus : réglages, clés, streamers, tickets, boutique, événements, textes du site, journal.
import { text } from "node:stream/consumers"
import type { Page } from "@playwright/test"

import { confirmer, journal, rows } from "../support/actions"
import { recu } from "../support/bot"
import { expect, test, users } from "../support/fixtures"

const ADMIN = users.admin.discordId
const GENERAL = "900000000000000301"
const ROLE = "900000000000000202"

const echecs = async (db: Parameters<typeof journal>[0], action: string) =>
  (await rows(db, "SELECT action FROM audit_events WHERE action = $1 AND NOT success", [action])).length

test("enregistrer, effacer un réglage et créer son salon", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/reglages")
  const accueil = page.locator("#setting-welcome_channel")
  const stored = () => rows(db, "SELECT value FROM bot_settings WHERE key = 'welcome_channel'")

  await accueil.getByLabel("Salon d'accueil").selectOption({ label: "#général" })
  await accueil.getByRole("button", { name: "Enregistrer" }).click()
  await expect(accueil.getByRole("status")).toHaveText("Enregistré.")
  expect(await stored()).toEqual([{ value: GENERAL }])
  expect((await bot.calls()).some((call) => call.path === "/settings/reload")).toBe(true)
  await accueil.getByRole("button", { name: "Effacer" }).click()
  await expect(accueil.getByRole("status")).toContainText("la valeur par défaut")
  expect(await stored()).toEqual([])
  expect(await journal(db, ADMIN, "setting_update")).toHaveLength(2)

  const creer = accueil.getByRole("button", { name: "Créer le salon" })
  await bot.answer("POST", "^/settings/ensure-channel$", { status: 500, body: { detail: "panne voulue" } })
  await creer.click()
  await expect(accueil.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "setting_create_channel")).toBe(1)
  await bot.answer("POST", "^/settings/ensure-channel$", { body: { id: "900000000000000309", name: "accueil" } })
  await creer.click()
  await expect(accueil.getByRole("status")).toContainText("#accueil est prêt")
  expect(await recu(bot, "/settings/ensure-channel")).toEqual({ key: "welcome_channel" })
  expect(await journal(db, ADMIN, "setting_create_channel")).toEqual(["setting_create_channel"])
})

test("vérifier un réglage : succès, problème, bot en panne", async ({ as, bot }) => {
  const page = await as("admin")
  await page.goto("/admin/reglages")
  const accueil = page.locator("#setting-welcome_channel")
  const verifier = accueil.getByRole("button", { name: "Vérifier" })

  await verifier.click()
  await expect(accueil.getByText("Tout est en ordre.")).toBeVisible()
  expect((await bot.calls()).some((call) => call.path === "/checks/setting:welcome_channel")).toBe(true)

  await bot.answer("GET", "^/checks/setting:welcome_channel$", {
    body: { status: "problems", problems: ["Il manque à Hermes, dans #général : Envoyer des messages."], notes: [] },
  })
  await verifier.click()
  await expect(accueil.getByText("Il manque à Hermes, dans #général : Envoyer des messages.")).toBeVisible()

  await bot.answer("GET", "^/checks/setting:welcome_channel$", { status: 500, body: { detail: "panne voulue" } })
  await verifier.click()
  await expect(accueil.getByRole("alert")).toContainText("Hermes (le bot) ne répond pas")
})

test("envoyer un essai : succès, refus, salon d'essai absent", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/reglages")
  const accueil = page.locator("#setting-welcome_channel")
  const arrivee = accueil.getByRole("button", { name: "Essai : arrivée" })

  await bot.answer("POST", "^/tests/welcome$", { body: { status: "ok", message: "Essai envoyé dans #essais-hermes." } })
  await arrivee.click()
  await expect(accueil.getByText("Essai envoyé dans #essais-hermes.")).toBeVisible()
  expect(await recu(bot, "/tests/welcome")).toEqual({ actor_id: ADMIN })

  await bot.answer("POST", "^/tests/welcome$", { body: { status: "refused", message: "Le salon n'est pas réservé au staff" } })
  await arrivee.click()
  await expect(accueil.getByRole("alert")).toContainText("Le salon n'est pas réservé au staff")
  expect(await rows(db, "SELECT success FROM audit_events WHERE action = 'test_send' ORDER BY id")).toEqual([
    { success: true },
    { success: false },
  ])

  await bot.answer("GET", "^/tests/status$", { body: { ready: false, reason: "Règle d'abord le salon d'essai.", channel: null } })
  await page.reload()
  await expect(arrivee).toBeDisabled()
  await expect(accueil.getByText("Règle d'abord le salon d'essai.")).toBeVisible()
})

test("essayer une phrase, une alerte, et vérifier une fiche de streamer", async ({ as, bot }) => {
  const page = await as("admin")
  await page.goto("/admin/automod")
  await bot.answer("POST", "^/automod/test-phrase$", { body: { deleted: true, detail: "mot bloqué : zut", notes: [] } })
  await page.getByLabel("Phrase à essayer").fill("zut alors")
  await page.getByRole("button", { name: "Tester la phrase" }).click()
  await expect(page.getByText("Serait supprimée : mot bloqué : zut.")).toBeVisible()
  expect(await recu(bot, "/automod/test-phrase")).toEqual({ content: "zut alors" })

  await page.goto("/admin/reglages")
  await page.getByRole("button", { name: "Envoyer une alerte d’essai" }).click()
  await expect(page.getByText("Alerte d'essai envoyée dans le salon d'alertes.")).toBeVisible()
  const alerte = (await bot.webhooks()).find((corps) => corps.includes("Alerte d'essai"))!
  expect(JSON.parse(alerte).allowed_mentions).toEqual({ parse: [] }) // aucun ping

  await bot.answer("GET", "^/live-alerts$", {
    body: {
      alerts: [{ id: 1, platform: "youtube", name: "Chaîne d'essai", channel_id: GENERAL, role_id: null, message: null, enabled: true }],
      twitch: { configured: false, client_id: null, updated_at: null },
      youtube: { configured: false, updated_at: null },
    },
  })
  await page.goto("/admin/streamers")
  const suivis = page.getByRole("region", { name: "Streamers suivis" })
  await suivis.getByRole("button", { name: "Vérifier" }).click()
  await expect(suivis.getByText("Tout est en ordre.")).toBeVisible()
  expect((await bot.calls()).some((call) => call.path === "/checks/stream:1")).toBe(true)
})

test("mettre à jour les forums de jeux après un changement du staff", async ({ as, bot, db }) => {
  await bot.answer("GET", "^/games/resync-preview$", { body: { forums: 2, details: [] } })
  await bot.answer("GET", "^/games/status$", { body: { loaded: true, games: {}, resync_forums: 2 } })
  const page = await as("admin")
  await page.goto("/admin/reglages")
  const staff = page.locator("#setting-staff_roles")
  const lancer = async () => {
    await staff.getByRole("button", { name: "Mettre à jour les forums" }).click()
    await staff.getByRole("group", { name: "Confirmer la mise à jour des forums" }).getByRole("button", { name: "Confirmer" }).click()
  }
  await bot.answer("POST", "^/games/resync-permissions$", { status: 500, body: { detail: "panne voulue" } })
  await lancer()
  await expect(staff.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "game_resync_permissions")).toBe(1)
  await bot.answer("POST", "^/games/resync-permissions$", { body: { forums: 2, failed: [] } })
  await lancer()
  await expect(staff.getByRole("status")).toHaveText("Permissions réécrites : 2 forums de jeux.")
  expect(await journal(db, ADMIN, "game_resync_permissions")).toEqual(["game_resync_permissions"])
})

test("enregistrer et effacer les clés des plateformes, sans les journaliser", async ({ as, bot, db }) => {
  const SECRET = "faux-secret-e2e"
  await bot.answer("GET", "^/live-alerts$", {
    body: { alerts: [], twitch: { configured: true, client_id: "faux-client", updated_at: null }, youtube: { configured: true, updated_at: null } },
  })
  const page = await as("admin")
  await page.goto("/admin/reglages")
  const section = page.getByRole("region", { name: "Clés Twitch et YouTube" })
  const retour = section.getByRole("status")

  const twitch = section.getByRole("form", { name: "Clés Twitch" })
  await bot.answer("POST", "^/integrations/twitch$", { body: { status: "refused" } })
  await twitch.getByLabel("Secret").fill(SECRET)
  await twitch.getByRole("button", { name: "Enregistrer les clés Twitch" }).click()
  await expect(retour).toContainText("La plateforme refuse cette clé")
  await bot.answer("POST", "^/integrations/twitch$", { body: { status: "ok" } })
  await twitch.getByRole("button", { name: "Enregistrer les clés Twitch" }).click()
  await expect(retour).toHaveText("Clés acceptées par Twitch et enregistrées.")
  expect(await recu(bot, "/integrations/twitch")).toMatchObject({ client_id: "faux-client", client_secret: SECRET })
  await bot.answer("POST", "^/integrations/twitch/clear$", { body: { status: "ok" } })
  await twitch.getByRole("button", { name: "Effacer" }).click()
  await confirmer(page, "Effacer les clés Twitch ?", "Effacer")
  await expect(retour).toHaveText("Clés Twitch effacées.")

  const youtube = section.getByRole("form", { name: "Clé YouTube" })
  await bot.answer("POST", "^/integrations/youtube$", { body: { status: "ok" } })
  await youtube.getByLabel("Clé d’API").fill(SECRET)
  await youtube.getByRole("button", { name: "Enregistrer la clé YouTube" }).click()
  await expect(retour).toHaveText("Clé acceptée par YouTube et enregistrée.")
  await bot.answer("POST", "^/integrations/youtube/clear$", { body: { status: "ok" } })
  await youtube.getByRole("button", { name: "Effacer" }).click()
  await confirmer(page, "Effacer la clé YouTube ?", "Effacer")
  await expect(retour).toHaveText("Clé YouTube effacée.")

  expect(await journal(db, ADMIN, "%\\_key%")).toEqual(["twitch_keys_set", "twitch_keys_clear", "youtube_key_set", "youtube_key_clear"])
  // Le journal des requêtes s'écrit par lots : on attend les trois envois de clés, puis on y cherche le secret.
  const requetes = () => rows(db, "SELECT body::text AS body FROM site_requests WHERE path LIKE '/admin/integrations/%' AND method = 'PUT'")
  await expect.poll(async () => (await requetes()).length).toBe(3)
  const traces = [...(await requetes()), ...(await rows(db, "SELECT details::text AS body FROM audit_events"))]
  expect(traces.filter((row) => String(row.body).includes(SECRET))).toEqual([])
})

test("suivre, mettre en pause puis retirer un streamer", async ({ as, bot, db }) => {
  const NOM = "Chaîne d'essai"
  const alerte = { id: 1, platform: "youtube", name: NOM, channel_id: GENERAL, role_id: ROLE, message: null, enabled: true }
  const liste = (alerts: unknown[]) =>
    bot.answer("GET", "^/live-alerts$", {
      body: { alerts, twitch: { configured: false, client_id: null, updated_at: null }, youtube: { configured: false, updated_at: null } },
    })
  const page = await as("admin")
  await page.goto("/admin/streamers")
  const ajout = page.getByRole("region", { name: "Ajouter un streamer" })
  const retour = page.getByRole("main").getByRole("status")

  await ajout.getByLabel("Plateforme").selectOption("youtube")
  await ajout.getByLabel("Chaîne").fill("UCessai")
  await ajout.getByLabel("Salon de l’annonce").selectOption(GENERAL)
  await ajout.getByLabel("Rôle à mentionner").selectOption(ROLE)
  await bot.answer("POST", "^/live-alerts$", { body: { status: "not_found" } })
  await ajout.getByRole("button", { name: "Ajouter le streamer" }).click()
  await expect(retour).toHaveText("Refusé : Chaîne introuvable.")
  await bot.answer("POST", "^/live-alerts$", { body: { status: "ok", id: 1, name: NOM } })
  await liste([alerte])
  await ajout.getByRole("button", { name: "Ajouter le streamer" }).click()
  await expect(retour).toHaveText("Streamer ajouté.")
  expect(await recu(bot, "/live-alerts")).toMatchObject({ platform: "youtube", channel: "UCessai", discord_channel_id: GENERAL, role_id: ROLE })

  const suivis = page.getByRole("region", { name: "Streamers suivis" })
  // La liste est relue après le message : attendre qu'elle le soit avant de changer la réponse.
  await expect(suivis.getByRole("button", { name: "Mettre en pause" })).toBeEnabled()
  await bot.answer("POST", "^/live-alerts/1/update$", { body: { status: "ok" } })
  await liste([{ ...alerte, enabled: false }])
  await suivis.getByRole("button", { name: "Mettre en pause" }).click()
  await expect(retour).toHaveText(`${NOM} : annonces en pause.`)
  // La liste est relue après le message : attendre qu'elle le soit avant de changer la réponse.
  await expect(suivis.getByRole("button", { name: "Reprendre" })).toBeEnabled()
  expect(await recu(bot, "/live-alerts/1/update")).toMatchObject({ enabled: false, discord_channel_id: GENERAL })

  await bot.answer("POST", "^/live-alerts/1/remove$", { body: { status: "ok" } })
  await liste([])
  await suivis.getByRole("button", { name: "Retirer" }).click()
  await confirmer(page, `Retirer ${NOM} ?`, "Retirer")
  await expect(retour).toHaveText(`${NOM} retiré.`)
  expect(await journal(db, ADMIN, "stream\\_alert\\_%")).toEqual(["stream_alert_create", "stream_alert_update", "stream_alert_delete"])
})

test("créer, modifier et supprimer un type de ticket, mettre à jour le panneau", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/tickets?onglet=types")
  const main = page.getByRole("main")
  const type = () => rows(db, "SELECT label FROM ticket_types WHERE slug = 'neuf'")

  await main.getByRole("button", { name: "Nouveau type" }).click()
  const neuf = main.getByRole("group", { name: "Nouveau type" })
  await neuf.getByLabel("Identifiant").fill("essai")
  await neuf.getByLabel("Nom", { exact: true }).fill("Type neuf")
  await neuf.getByLabel("Nom du champ").fill("Ta demande")
  await neuf.getByRole("button", { name: "Créer", exact: true }).click()
  await expect(main.getByRole("alert")).toBeVisible()
  await neuf.getByLabel("Identifiant").fill("neuf")
  await neuf.getByRole("button", { name: "Créer", exact: true }).click()
  await expect(main.getByRole("status")).toHaveText("Enregistré : le panneau Discord est à jour.")
  expect(await type()).toEqual([{ label: "Type neuf" }])

  await main.getByRole("group", { name: "Type Type neuf" }).getByLabel("Nom", { exact: true }).fill("Type retouché")
  const retouche = main.getByRole("group", { name: "Type Type retouché" })
  await retouche.getByRole("button", { name: "Enregistrer" }).click()
  await expect.poll(type).toEqual([{ label: "Type retouché" }])

  await retouche.getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, "Supprimer ce type définitivement ?")
  await expect(main.getByRole("status")).toContainText("Type supprimé")
  expect(await type()).toEqual([])
  expect(await journal(db, ADMIN, "ticket\\_type\\_%")).toEqual(["ticket_type_create", "ticket_type_update", "ticket_type_delete"])

  const maj = main.getByRole("button", { name: "Mettre à jour le panneau Discord" })
  await bot.answer("POST", "^/tickets/panel/refresh$", { body: { ok: false } })
  await maj.click()
  await expect(main.getByRole("status")).toContainText("n’a pas pu être mis à jour")
  await bot.answer("POST", "^/tickets/panel/refresh$", { body: { ok: true } })
  await maj.click()
  await expect(main.getByRole("status")).toHaveText("Le panneau Discord est à jour.")
  expect(await journal(db, ADMIN, "ticket_panel_refresh")).toHaveLength(2)
})

test("tenir le catalogue, donner des pièces et régler le salon des publicités", async ({ as, bot, db }) => {
  const page = await as("admin")
  await page.goto("/admin/boutique")
  const main = page.getByRole("main")
  const article = () => rows(db, "SELECT price FROM shop_items WHERE name = 'Titre neuf'")
  const fiche = page.locator("form").filter({ has: page.getByLabel("Prix") })

  await fiche.getByLabel("Nom", { exact: true }).fill("Titre neuf")
  await fiche.getByLabel("Prix").fill("120")
  await fiche.getByRole("button", { name: "Ajouter l’article" }).click()
  const ligne = main.getByRole("listitem").filter({ hasText: "Titre neuf" })
  await expect(ligne).toContainText("120 pièces")
  await ligne.getByRole("button", { name: "Modifier" }).click()
  await fiche.getByLabel("Prix").fill("130")
  await fiche.getByRole("button", { name: "Enregistrer" }).click()
  await expect(ligne).toContainText("130 pièces")
  expect(await article()).toEqual([{ price: 130 }])
  await ligne.getByRole("button", { name: "Supprimer" }).click()
  await confirmer(page, "Supprimer « Titre neuf » ?")
  await expect(ligne).toHaveCount(0)
  expect(await article()).toEqual([])
  expect(await journal(db, ADMIN, "shop\\_item\\_%")).toEqual(["shop_item_create", "shop_item_update", "shop_item_delete"])

  await page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "Pièces" }).click()
  const pieces = page.locator("form").filter({ has: page.getByLabel("Montant (négatif pour retirer)") })
  await pieces.getByRole("combobox", { name: "Membre Discord" }).fill("Chipo")
  await pieces.getByRole("option", { name: users.autre.name }).click()
  await pieces.getByLabel("Montant (négatif pour retirer)").fill("100")
  await pieces.getByLabel("Motif").fill("Motif du test")
  await bot.answer("POST", "^/shop/pieces$", { status: 500, body: { detail: "panne voulue" } })
  await pieces.getByRole("button", { name: "Appliquer" }).click()
  await expect(main.getByRole("alert")).toBeVisible()
  expect(await echecs(db, "wafi_adjust")).toBe(1)
  await bot.answer("POST", "^/shop/pieces$", { body: { applied: true, balance: 100 } })
  await pieces.getByRole("button", { name: "Appliquer" }).click()
  await expect(pieces.getByRole("status")).toHaveText(`Fait. Solde de ${users.autre.name} : 100.`)
  expect(await recu(bot, "/shop/pieces")).toMatchObject({ user_id: users.autre.discordId, amount: 100, reason: "Motif du test" })
  expect(await journal(db, ADMIN, "wafi_adjust")).toEqual(["wafi_adjust"])

  await page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "Publicités" }).click()
  const pubs = page.locator("form").filter({ has: page.getByLabel("Salon de publication (identifiant)") })
  await pubs.getByLabel("Salon de publication (identifiant)").fill(GENERAL)
  await bot.answer("POST", "^/ads/channels$", { body: { ok: false, problem: "Salon refusé par l'essai" } })
  await pubs.getByRole("button", { name: "Enregistrer le salon" }).click()
  await expect(main.getByText("Salon refusé par l'essai")).toBeVisible()
  await bot.answer("POST", "^/ads/channels$", { body: { ok: true } })
  await pubs.getByRole("button", { name: "Enregistrer le salon" }).click()
  await expect(main.getByText("Publicités ouvertes.")).toBeVisible()
  expect(await recu(bot, "/ads/channels")).toEqual({ channel_id: GENERAL })
  expect(await echecs(db, "ads_channel_update")).toBe(1)
})

test("régler les salons loués, terminer une location et interdire un membre", async ({ as, bot, db }) => {
  const AUTRE = users.autre.discordId
  const avant = (await rows(db, "SELECT category_id, max_active FROM voice_room_config"))[0]
  const [{ id }] = await rows(db, "INSERT INTO voice_rentals (user_id, status, expires_at) VALUES ($1, 'active', NOW() + INTERVAL '3 days') RETURNING id", [AUTRE])
  try {
    const page = await as("admin")
    await page.goto("/admin/boutique?onglet=vocaux")
    const main = page.getByRole("main")
    const reglage = page.locator("form").filter({ has: page.getByLabel("Salons simultanés au maximum") })
    await reglage.getByLabel(/Identifiant de la catégorie Discord/).fill("900000000000000300")
    await reglage.getByLabel("Salons simultanés au maximum").fill("7")
    await reglage.getByRole("button", { name: "Enregistrer" }).click()
    await expect.poll(() => journal(db, ADMIN, "voice_config_update")).toEqual(["voice_config_update"])
    expect(await rows(db, "SELECT category_id::text, max_active FROM voice_room_config")).toEqual([{ category_id: "900000000000000300", max_active: 7 }])

    const location = main.getByRole("listitem").filter({ hasText: users.autre.name }).filter({ hasText: "jusqu’au" })
    const terminer = async () => {
      await location.getByRole("button", { name: "Terminer" }).click()
      await confirmer(page, "Supprimer ce salon, sans remboursement ?")
    }
    await bot.answer("POST", `^/voice-rooms/${id}/end$`, { body: { ended: false } })
    await terminer()
    await expect(main.getByRole("alert")).toContainText("Location déjà terminée")
    await bot.answer("POST", `^/voice-rooms/${id}/end$`, { body: { ended: true } })
    await terminer()
    await expect.poll(() => journal(db, ADMIN, "voice_rental_end")).toEqual(["voice_rental_end"])
    expect(await echecs(db, "voice_rental_end")).toBe(1)

    await location.getByRole("button", { name: "Interdire" }).click()
    await confirmer(page, "Interdire la location à ce membre ?")
    const lever = main.getByRole("button", { name: "Lever" })
    await expect(lever).toBeVisible()
    expect(await rows(db, "SELECT user_id::text FROM voice_rental_bans")).toEqual([{ user_id: AUTRE }])
    await lever.click()
    await expect(lever).toHaveCount(0)
    expect(await rows(db, "SELECT user_id FROM voice_rental_bans")).toEqual([])
    expect(await journal(db, ADMIN, "voice\\_ban\\_%")).toEqual(["voice_ban_add", "voice_ban_remove"])
  } finally {
    await db.query("DELETE FROM voice_rentals WHERE id = $1", [id])
    await db.query("UPDATE voice_room_config SET category_id = $1, max_active = $2", [avant.category_id, avant.max_active])
  }
})

test("régler les événements et créer le salon d'annonces", async ({ as, bot, db }) => {
  const [avant] = await rows(db, "SELECT announce_channel_id, max_minutes FROM community_event_config")
  try {
    const page = await as("admin")
    await page.goto("/admin/evenements?onglet=reglages")
    const main = page.getByRole("main")
    await main.getByLabel("Salon d’annonce").selectOption(GENERAL)
    await main.getByLabel("Durée maximale (minutes)").fill("90")
    await main.getByRole("button", { name: "Enregistrer les réglages" }).click()
    await expect(main.getByRole("status")).toHaveText("Réglages enregistrés.")
    expect(await rows(db, "SELECT announce_channel_id::text, max_minutes FROM community_event_config")).toEqual([{ announce_channel_id: GENERAL, max_minutes: 90 }])
    expect(await journal(db, ADMIN, "event_config_update")).toEqual(["event_config_update"])

    const creer = async () => {
      await main.getByRole("button", { name: "Créer le salon d’annonces" }).click()
      await confirmer(page, /Créer un salon d’annonces/, "Créer le salon")
    }
    await bot.answer("POST", "^/community-events/announce-channel$", { body: { status: "error", error: "Droits manquants" } })
    await creer()
    await expect(main.getByRole("alert")).toContainText("Droits manquants")
    expect(await echecs(db, "event_announce_channel")).toBe(1)
    await bot.answer("POST", "^/community-events/announce-channel$", { body: { status: "ok", id: "900000000000000303", name: "annonces" } })
    await creer()
    await expect(main.getByRole("status")).toHaveText("Salon d’annonces créé et réglé.")
    expect(await journal(db, ADMIN, "event_announce_channel")).toEqual(["event_announce_channel"])
  } finally {
    await db.query("UPDATE community_event_config SET announce_channel_id = $1, max_minutes = $2", [avant.announce_channel_id, avant.max_minutes])
  }
})

test("modifier le règlement, un grade et une carte de l'état-major", async ({ as, db }) => {
  const [regles] = await rows(db, "SELECT title, body_md FROM site_pages WHERE slug = 'reglement'")
  const [grade] = await rows(db, "SELECT name FROM grades WHERE slug = 'recrue'")
  const page = await as("admin")
  await page.goto("/admin/contenus")

  const texte = page.locator("form").filter({ has: page.getByLabel("Contenu (Markdown)") }).first()
  await texte.getByLabel("Contenu (Markdown)").fill("Règle écrite par le test.")
  await texte.getByRole("button", { name: "Enregistrer" }).click()
  await expect(texte.getByRole("status")).toContainText("Enregistré.")
  expect(await rows(db, "SELECT body_md FROM site_pages WHERE slug = 'reglement'")).toEqual([{ body_md: "Règle écrite par le test." }])
  await texte.getByLabel("Contenu (Markdown)").fill(regles.body_md)
  await texte.getByRole("button", { name: "Enregistrer" }).click()
  await expect(texte.getByRole("status")).toContainText("Enregistré.")

  await page.getByRole("navigation", { name: "Onglets de la page" }).getByRole("link", { name: "Grades" }).click()
  const recrue = page.getByRole("form", { name: `Grade ${grade.name}` })
  for (const nom of ["Bleusaille", grade.name]) {
    await recrue.getByLabel("Nom").fill(nom)
    await recrue.getByRole("button", { name: "Enregistrer" }).click()
    await expect(recrue.getByRole("status")).toHaveText("Enregistré.")
    expect(await rows(db, "SELECT name FROM grades WHERE slug = 'recrue'")).toEqual([{ name: nom }])
  }
  expect(await journal(db, ADMIN, "page_update")).toHaveLength(2)
  expect(await journal(db, ADMIN, "grade_update")).toHaveLength(2)

  await page.goto("/admin/etat-major")
  const carte = page.getByRole("form", { name: "Admin Essai" })
  await carte.getByLabel("Phrase de Admin Essai").fill("Phrase du test")
  await carte.getByRole("button", { name: "Enregistrer" }).click()
  await expect(carte.getByRole("status")).toContainText("Enregistré.")
  expect(await rows(db, "SELECT motto FROM staff_profiles WHERE user_id = $1", [ADMIN])).toEqual([{ motto: "Phrase du test" }])
  expect(await journal(db, ADMIN, "staff_update")).toEqual(["staff_update"])
})

/** Contenu du fichier que le lien « Exporter CSV » télécharge, ligne par ligne. */
async function exporter(page: Page) {
  const [fichier] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Exporter CSV" }).click()])
  expect(fichier.suggestedFilename()).toMatch(/\.csv$/)
  // Un flux, et non `path()` : il marche aussi quand le navigateur tourne dans un autre conteneur.
  return (await text(await fichier.createReadStream())).trim().split(/\r?\n/)
}

test("lire le journal et l'audit puis les exporter", async ({ as, db }) => {
  // Une modification à retrouver dans les trois journaux, quels que soient les parcours d'avant.
  await db.query(
    `INSERT INTO audit_events (kind, action, source, actor_id, actor_name, details)
     VALUES ('setting', 'automod_config_update', 'site', $1, 'Saucisson', '{"avant": {"seuil": 5}, "après": {"seuil": 4}}')`,
    [ADMIN],
  )
  const page = await as("admin")

  await page.goto("/admin/journal")
  await expect(page.getByRole("table")).toContainText("seuil : 5 → 4")
  const actions = await exporter(page)
  expect(actions.length).toBeGreaterThan(1)
  expect(actions.join("\n")).toContain("automod_config_update")

  await page.getByRole("tab", { name: "Requêtes" }).click()
  await expect(page.getByRole("heading", { name: /^Requêtes/ })).toBeVisible()
  await expect(page.getByRole("table")).toContainText("/admin/")
  const requetes = await exporter(page)
  expect(requetes.join("\n")).toContain("/admin/")

  await page.goto("/admin/moderation?onglet=journal")
  await expect(page.getByRole("heading", { name: /^Journal/ })).toBeVisible()
  // Le détail est replié : on le déplie avant de lire les valeurs.
  const detail = page.getByRole("row").filter({ hasText: "réglages de l’automod modifiés" }).last()
  await detail.getByText(/^Détail/).click()
  await expect(detail).toContainText("seuil5 → 4")
  const audit = await exporter(page)
  expect(audit.join("\n")).toContain("automod_config_update")
})

test("simuler une commande : résultat affiché, bot muet signalé", async ({ as, bot, db }) => {
  const member = (await rows(db, "SELECT user_id::text AS id, username FROM user_voice_data ORDER BY username LIMIT 1"))[0]
  const page = await as("admin")
  await bot.answer("GET", "^/commands$", { body: { commands: { portefeuille: true }, descriptions: {} } })
  await page.goto("/admin/commandes")
  await page.getByRole("combobox", { name: "Pour le membre" }).fill(String(member.username))
  await page.getByRole("option", { name: String(member.username), exact: true }).click()

  await bot.answer("POST", "^/simulations/command$", {
    body: { allowed: false, lines: [{ ok: false, text: "Commande désactivée pour tout le monde." }] },
  })
  await page.getByRole("button", { name: "Simuler" }).click()
  await expect(page.getByRole("status", { name: "Résultat de la simulation" })).toContainText("Commande désactivée")
  expect(await recu(bot, "/simulations/command")).toEqual({ member_id: member.id, target: "portefeuille" })

  await bot.answer("POST", "^/simulations/command$", { status: 500, body: { detail: "panne voulue" } })
  await page.getByRole("button", { name: "Simuler" }).click()
  await expect(page.getByRole("alert").filter({ hasText: "Le bot n'a pas pu faire la simulation" })).toBeVisible()
})

test("simuler : l'automod d'un membre et le début d'un événement", async ({ as, bot, db }) => {
  const member = (await rows(db, "SELECT user_id::text AS id, username FROM user_voice_data ORDER BY username LIMIT 1"))[0]
  const page = await as("admin")
  await page.goto("/admin/automod?onglet=simuler")
  await page.getByRole("combobox", { name: "Pour le membre" }).fill(String(member.username))
  await page.getByRole("option", { name: String(member.username), exact: true }).click()
  await bot.answer("POST", "^/simulations/automod$", {
    body: { allowed: false, lines: [{ ok: false, text: "Un cas est ouvert : le staff doit trancher." }] },
  })
  await page.getByRole("button", { name: "Simuler" }).click()
  await expect(page.getByRole("status", { name: "Résultat de la simulation" })).toContainText("Un cas est ouvert")
  expect(await recu(bot, "/simulations/automod")).toEqual({ member_id: member.id, target: "statut" })

  await page.goto("/admin/evenements?onglet=simuler")
  await page.getByRole("combobox", { name: "Pour le membre" }).fill(String(member.username))
  await page.getByRole("option", { name: String(member.username), exact: true }).click()
  await page.getByLabel("Date et heure de l’événement (Paris)").fill("24/12/2030 20:00")
  await bot.answer("POST", "^/simulations/event$", {
    body: { allowed: true, lines: [{ ok: true, text: "Dans les limites : il pourrait créer cet événement." }] },
  })
  await page.getByRole("button", { name: "Simuler" }).click()
  await expect(page.getByRole("status", { name: "Résultat de la simulation" })).toContainText("Dans les limites")
  expect(await recu(bot, "/simulations/event")).toEqual({ member_id: member.id, target: "24/12/2030 20:00" })
})

test("simuler l'ouverture d'un ticket", async ({ as, bot, db }) => {
  const member = (await rows(db, "SELECT user_id::text AS id, username FROM user_voice_data ORDER BY username LIMIT 1"))[0]
  const type = (await rows(db, "SELECT id::text AS id, label FROM ticket_types WHERE enabled ORDER BY position LIMIT 1"))[0]
  const page = await as("admin")
  await page.goto("/admin/tickets?onglet=simuler")
  await page.getByRole("combobox", { name: "Pour le membre" }).fill(String(member.username))
  await page.getByRole("option", { name: String(member.username), exact: true }).click()
  await bot.answer("POST", "^/simulations/ticket$", {
    body: { allowed: false, lines: [{ ok: false, text: "Ce membre a déjà un ticket de panneau ouvert : il doit le fermer d'abord." }] },
  })
  await page.getByRole("button", { name: "Simuler" }).click()
  await expect(page.getByRole("status", { name: "Résultat de la simulation" })).toContainText("déjà un ticket")
  expect(await recu(bot, "/simulations/ticket")).toEqual({ member_id: member.id, target: type.id })
})

test("simuler une publicité : le texte part, le refus s'affiche", async ({ as, bot, db }) => {
  const member = (await rows(db, "SELECT user_id::text AS id, username FROM user_voice_data ORDER BY username LIMIT 1"))[0]
  const page = await as("admin")
  await page.goto("/admin/boutique?onglet=simuler")
  const panel = page.getByRole("region", { name: "Simuler une publicité" })
  await panel.getByRole("combobox", { name: "Pour le membre" }).fill(String(member.username))
  await panel.getByRole("option", { name: String(member.username), exact: true }).click()
  await panel.getByLabel("Texte de la publicité").fill("Venez jouer avec nous ce soir")
  await bot.answer("POST", "^/simulations/ad$", {
    body: { allowed: false, lines: [{ ok: false, text: "Solde insuffisant." }] },
  })
  await panel.getByRole("button", { name: "Simuler" }).click()
  await expect(panel.getByRole("status", { name: "Résultat de la simulation" })).toContainText("Solde insuffisant")
  expect(await recu(bot, "/simulations/ad")).toEqual({ member_id: member.id, target: "Venez jouer avec nous ce soir" })
})

test("jeux : vérifier un jeu et envoyer l'essai de son ping", async ({ as, bot }) => {
  const page = await as("admin")
  await page.goto("/admin/jeux")
  const item = page.getByRole("listitem").filter({ hasText: "Jeu d'essai" })
  await item.getByRole("button", { name: "Vérifier" }).click()
  await expect.poll(async () => (await bot.calls()).some((call) => call.path === "/checks/game:essai")).toBe(true)
  await bot.answer("POST", "^/tests/game:essai$", { body: { status: "ok", message: "Essai envoyé dans #essais-hermes." } })
  await item.getByRole("button", { name: "Envoyer un essai" }).click()
  await expect(item.getByText("Essai envoyé dans #essais-hermes.")).toBeVisible()
  expect(await recu(bot, "/tests/game:essai")).toEqual({ actor_id: ADMIN })
})
