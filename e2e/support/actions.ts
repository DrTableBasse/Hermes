// Gestes et lectures communs aux parcours.
import type { Page } from "@playwright/test"
import type pg from "pg"

import { expect } from "./fixtures"

export const rows = async (db: pg.Client, sql: string, values?: unknown[]) => (await db.query(sql, values)).rows

/** Date et heure locales (Paris) au format d'un champ `datetime-local`. */
export const dans = (hours: number) =>
  new Date(Date.now() + hours * 3_600_000)
    .toLocaleString("sv-SE", { timeZone: "Europe/Paris" })
    .slice(0, 16)
    .replace(" ", "T")

/** Répond à un bouton de confirmation. Le site ignore un « Confirmer » trop proche de l'ouverture : on insiste. */
export async function confirmer(page: Page, question: string | RegExp, label = "Confirmer") {
  const group = page.getByRole("group", { name: question })
  await expect(group).toBeVisible()
  await expect(async () => {
    if (await group.isVisible()) await group.getByRole("button", { name: label, exact: true }).click({ timeout: 500 })
    await expect(group).toHaveCount(0, { timeout: 200 })
  }).toPass()
}
