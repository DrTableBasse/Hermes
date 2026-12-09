// Les personnes semées par seed.sql. Identifiants et jetons inventés.
export const users = {
  membre: { name: "Merguez", discordId: "900000000000000001", token: "e2eTokenMembre0000000000000000001" },
  autre: { name: "Chipolata", discordId: "900000000000000002", token: "e2eTokenAutre00000000000000000002" },
  delegue: { name: "Andouille", discordId: "900000000000000003", token: "e2eTokenDelegue000000000000000003" },
  admin: { name: "Saucisson", discordId: "900000000000000004", token: "e2eTokenAdmin00000000000000000004" },
  partant: { name: "Saucisse", discordId: "900000000000000005", token: "e2eTokenPartant000000000000000005" },
} as const

export type Role = keyof typeof users

/** Le même secret que dans compose.e2e.yml. */
export const AUTH_SECRET = "factice-factice-factice-factice-factice"
