import { betterAuth } from "better-auth"
import { ADMIN_ROLE_NAME, readAdminRoleRef, type RoleRef } from "./admin-role"
import { pool } from "./db"
import { computePermissions } from "./permissions"
import type { RoleRefreshDeps, StaffRoles } from "./role-refresh"

const DISCORD_API        = "https://discord.com/api/v10"
const GUILD_ID           = process.env.GUILD_ID ?? ""
const BOT_TOKEN          = process.env.DISCORD_TOKEN ?? ""

let _guildRoles: Record<string, string> = {}
let _adminRole: RoleRef = { name: ADMIN_ROLE_NAME }
let _guildRolesLoadedAt = 0
let _guildRolesPromise: Promise<void> | null = null
const GUILD_ROLES_TTL_MS = 10 * 60 * 1000

let _ownerId: string | null = null
let _ownerLoadedAt = 0
let _ownerPromise: Promise<string | null> | null = null
const OWNER_TTL_MS = 10 * 60 * 1000

const NO_RIGHTS = (): StaffRoles => ({ isAdmin: false, isRedacteur: false, permissions: [] })

// Réglage admin_role (identifiant) ; ligne absente → nom de l'environnement ; base illisible → inchangé.
// Le rédacteur n'est plus un rôle à part : il découle du droit `articles.write`.
async function loadStaffRoles(): Promise<void> {
  const ref = await readAdminRoleRef()
  if (ref) _adminRole = ref
}

function hasRole(ref: RoleRef, memberRoleIds: string[]): boolean {
  if ("id" in ref) return memberRoleIds.includes(ref.id)
  return memberRoleIds.some(id => _guildRoles[id] === ref.name)
}

function loadGuildRoles(): Promise<void> {
  if (Date.now() - _guildRolesLoadedAt < GUILD_ROLES_TTL_MS && _guildRolesLoadedAt > 0) {
    return Promise.resolve()
  }
  if (_guildRolesPromise) return _guildRolesPromise
  _guildRolesPromise = (async () => {
    await loadStaffRoles()
    if (!BOT_TOKEN || !GUILD_ID) return
    try {
      const res = await fetch(`${DISCORD_API}/guilds/${GUILD_ID}/roles`, {
        headers: { Authorization: `Bot ${BOT_TOKEN}` },
        signal: AbortSignal.timeout(5000),
      })
      if (res.ok) {
        const roles = (await res.json()) as Array<{ id: string; name: string }>
        _guildRoles = Object.fromEntries(roles.map(r => [r.id, r.name]))
        _guildRolesLoadedAt = Date.now()
      }
    } catch {}
  })().finally(() => { _guildRolesPromise = null })
  return _guildRolesPromise
}

/**
 * Propriétaire du serveur (`owner_id`), mis en cache 10 min. Discord en échec et cache expiré :
 * `null`, donc aucun droit de propriétaire (jamais d'élévation sur une réponse manquante).
 */
function loadOwnerId(): Promise<string | null> {
  if (_ownerLoadedAt > 0 && Date.now() - _ownerLoadedAt < OWNER_TTL_MS) {
    return Promise.resolve(_ownerId)
  }
  if (_ownerPromise) return _ownerPromise
  _ownerPromise = (async () => {
    if (!BOT_TOKEN || !GUILD_ID) return null
    try {
      const res = await fetch(`${DISCORD_API}/guilds/${GUILD_ID}`, {
        headers: { Authorization: `Bot ${BOT_TOKEN}` },
        signal: AbortSignal.timeout(5000),
      })
      if (!res.ok) return null
      const guild = (await res.json()) as { owner_id?: string }
      if (!guild.owner_id) return null
      _ownerId = guild.owner_id
      _ownerLoadedAt = Date.now()
      return _ownerId
    } catch {
      return null
    }
  })().finally(() => { _ownerPromise = null })
  return _ownerPromise
}

/** Droits accordés aux rôles du membre ; une ligne visant un rôle qu'il n'a pas n'est pas lue. */
async function loadGrants(roleIds: string[]): Promise<Array<{ roleId: string; permission: string }>> {
  if (roleIds.length === 0) return []
  const res = await pool.query<{ discord_role_id: string; permission: string }>(
    `SELECT discord_role_id::text, permission FROM site_permissions WHERE discord_role_id = ANY($1::bigint[])`,
    [roleIds]
  )
  return res.rows.map(r => ({ roleId: r.discord_role_id, permission: r.permission }))
}

/**
 * Droits du membre ; `null` si Discord ne répond pas de façon exploitable (réseau, 429, 5xx, jeton
 * refusé) ou si la lecture de `site_permissions` échoue. Un membre absent du serveur (404) n'a
 * aucun droit.
 */
async function resolveDiscordRolesStrict(discordId: string): Promise<StaffRoles | null> {
  const [, ownerId] = await Promise.all([loadGuildRoles(), loadOwnerId()])
  let roleIds: string[]
  try {
    const res = await fetch(`${DISCORD_API}/guilds/${GUILD_ID}/members/${discordId}`, {
      headers: { Authorization: `Bot ${BOT_TOKEN}` },
      signal: AbortSignal.timeout(5000),
    })
    if (res.status === 404) return NO_RIGHTS()
    if (!res.ok) return null
    roleIds = ((await res.json()) as { roles: string[] }).roles
  } catch {
    return null
  }
  try {
    const isOwner     = ownerId !== null && ownerId === discordId
    const isAdminRole = hasRole(_adminRole, roleIds)
    const grants      = isOwner || isAdminRole ? [] : await loadGrants(roleIds)
    const permissions = computePermissions({ isOwner, isAdminRole, roleIds, grants })
    return {
      isAdmin:     isOwner || isAdminRole,
      isRedacteur: permissions.includes("articles.write"),
      permissions,
    }
  } catch (e) {
    console.error("[auth] lecture de site_permissions impossible:", e)
    return null
  }
}

/** À la connexion : sans réponse de Discord (ou de la base), aucun droit. */
export async function resolveDiscordRoles(discordId: string): Promise<StaffRoles> {
  return (await resolveDiscordRolesStrict(discordId)) ?? NO_RIGHTS()
}

async function storeRoles(userId: string, { isAdmin, isRedacteur, permissions }: StaffRoles): Promise<void> {
  await pool.query(
    `UPDATE "user"
        SET "isAdmin" = $1, "isRedacteur" = $2, "sitePermissions" = $3, "updatedAt" = NOW()
      WHERE id = $4`,
    [isAdmin, isRedacteur, permissions, userId]
  )
}

/** Accès en base de `role-refresh.ts` (droits réévalués toutes les 10 minutes). */
export const roleRefreshDeps: RoleRefreshDeps = {
  async lookup(token) {
    const res = await pool.query<{ id: string; discordId: string | null; updatedAt: Date }>(
      `SELECT u.id, u."discordId", u."updatedAt"
         FROM session s JOIN "user" u ON u.id = s."userId"
        WHERE s.token = $1 AND s."expiresAt" > NOW()`,
      [token]
    )
    const row = res.rows[0]
    return row ? { userId: row.id, discordId: row.discordId, checkedAt: new Date(row.updatedAt) } : null
  },
  resolve: resolveDiscordRolesStrict,
  store: storeRoles,
  now: () => Date.now(),
}

export const auth = betterAuth({
  database: pool,
  secret:  process.env.BETTER_AUTH_SECRET!,
  baseURL: process.env.BETTER_AUTH_URL ?? "http://localhost:3000",
  // Connexion Discord uniquement : le site n'appelle que sign-in/social, le callback, get-session
  // et sign-out. Les routes qui écrivent dans "user" (update-user recopiait tout champ déclaré
  // sans `input: false`, dont discordId) ou qui ouvrent un autre moyen de connexion sont fermées.
  disabledPaths: [
    "/update-user",
    "/update-session",
    "/sign-up/email",
    "/sign-in/email",
    "/change-email",
    "/change-password",
    "/delete-user",
    "/delete-user/callback",
    "/link-social",
    "/unlink-account",
    "/request-password-reset",
    "/reset-password",
    "/send-verification-email",
    "/verify-email",
    "/verify-password",
  ],
  // Session lue dans un cookie signé pendant 30 s au lieu d'une requête en base à chaque get-session (barre de
  // navigation, chaque page). Choix du propriétaire (2026-12-15) : une déconnexion ou un droit retiré prend
  // effet au plus 30 s après, comme dans web-api.
  session: {
    cookieCache: { enabled: true, maxAge: 30 },
  },
  user: {
    additionalFields: {
      // Pas `input: false` : mapProfileToUser doit l'écrire à l'inscription (BetterAuth ignore
      // les champs `input: false` du profil). Seul update-user l'acceptait du client : fermé.
      discordId: {
        type:     "string",
        unique:   true,
        required: false,
      },
      // Droits : écrits par storeRoles uniquement (création de session, réévaluation).
      isAdmin: {
        type:         "boolean",
        defaultValue: false,
        input:        false,
      },
      isRedacteur: {
        type:         "boolean",
        defaultValue: false,
        input:        false,
      },
      // Droits effectifs (colonne TEXT[] de la migration 021), écrits par storeRoles : lus par le
      // menu (« Admin », « Écrire un article »). Jamais saisis par le client ; sans valeur à la
      // création, la colonne prend son défaut '{}'.
      sitePermissions: {
        type:     "string[]",
        required: false,
        input:    false,
      },
    },
  },
  databaseHooks: {
    session: {
      create: {
        after: async (session) => {
          try {
            const row = await pool.query<{ discordId: string }>(
              `SELECT "discordId" FROM "user" WHERE id = $1`,
              [session.userId]
            )
            const discordId = row.rows[0]?.discordId
            if (!discordId) return
            await storeRoles(session.userId, await resolveDiscordRoles(discordId))
          } catch (e) {
            console.error("[auth] role refresh failed:", e)
          }
        },
      },
    },
  },
  socialProviders: {
    discord: {
      clientId:     process.env.DISCORD_CLIENT_ID!,
      clientSecret: process.env.DISCORD_CLIENT_SECRET!,
      // Sans ceci la bibliothèque demande aussi l'adresse e-mail, dont le site n'a pas l'usage.
      disableDefaultScope: true,
      scope:        ["identify"],
      // Type DiscordProfile fourni par better-auth (inféré)
      mapProfileToUser: async (profile) => {
        const discordId = profile.id
        const username  = profile.global_name ?? profile.username
        const avatarHash = profile.avatar ?? undefined
        const avatar = avatarHash
          ? `https://cdn.discordapp.com/avatars/${discordId}/${avatarHash}.png`
          : null


        // Keep user_voice_data in sync for bot stats
        try {
          await pool.query(
            `INSERT INTO user_voice_data (user_id, username, discord_avatar, last_seen)
             VALUES ($1, $2, $3, NOW())
             ON CONFLICT (user_id) DO UPDATE
               SET username       = EXCLUDED.username,
                   discord_avatar = COALESCE(EXCLUDED.discord_avatar, user_voice_data.discord_avatar),
                   last_seen      = NOW(),
                   updated_at     = NOW()`,
            [discordId, username, avatar]
          )
        } catch (e) {
          console.error("[auth] user_voice_data upsert failed:", e)
        }

        // Droits écrits par le hook de session (storeRoles), pas par le profil (`input: false`).
        // BetterAuth exige une adresse : valeur technique, jamais celle du membre.
        return { name: username, image: avatar ?? undefined, discordId, email: `${discordId}@discord.invalid`, emailVerified: false }
      },
    },
  },
})

export type Session = typeof auth.$Infer.Session
