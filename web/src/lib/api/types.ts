/**
 * Types des réponses de web-api, relevés sur les routes `web-api/routes/*.py`.
 *
 * - Les identifiants Discord sont toujours des `string` : `SnowflakeJSONResponse`
 *   convertit tout entier > 2^53 en chaîne.
 * - Les identifiants de table (articles, tags, commentaires, quêtes…) restent des `number`.
 * - Une valeur que web-api peut renvoyer à `null` (donnée absente, bot muet) est typée `| null` :
 *   l'interface affiche alors « — », jamais un chiffre inventé.
 * - Dates : chaînes ISO 8601, sauf `Warn.create_time` (timestamp Unix en secondes).
 */

import type { SitePermission } from "@/lib/permissions"

/** Identifiant Discord (snowflake). */
export type Snowflake = string

// ── Grades ───────────────────────────────────────────────────────────────────

/** Forme publique d'un grade, jointe aux niveaux (`public_grade`). */
export interface PublicGrade {
  name: string
  slug: string
  color: string
}

export interface Grade extends PublicGrade {
  level_min: number
}

export interface GradesResponse {
  grades: Grade[]
}

// ── Page d'accueil : /live, /live/feed ───────────────────────────────────────

export interface CurvePoint {
  /** Début de l'heure, ISO 8601 UTC. */
  hour: string
  /** Moyenne des connectés ; `null` quand aucun relevé n'existe pour cette heure. */
  online: number | null
}

export interface LiveState {
  members: number
  online: number
  in_voice: number
  /** URL des avatars des membres en vocal. */
  voice_avatars: string[]
  /** Joueurs par clé de jeu, transmis tels quels par le bot. */
  game_players: Record<string, number>
  /** `true` : le bot est muet, valeurs du dernier relevé en base. */
  stale: boolean
  updated_at: string
  messages_today: number
  /** 24 points, du plus ancien au plus récent. */
  curve_24h: CurvePoint[]
}

export type LiveFeedType = "level_up" | "achievement"

export interface LiveFeedItem {
  type: LiveFeedType
  user_id: Snowflake
  username: string
  avatar: string | null
  label: string
  at: string
}

export interface LiveFeed {
  items: LiveFeedItem[]
}

// ── Events : /events ─────────────────────────────────────────────────────────

export interface EventOrganizer {
  id: Snowflake
  name: string
  avatar: string | null
  grade: PublicGrade
}

/**
 * Event programmé Discord : charge utile du bot (`bot/api.py::_event_payload`)
 * enrichie par web-api (`xp_reward`, `organizer`).
 */
export interface DiscordEvent {
  id: string
  name: string
  description: string | null
  /** Début, ISO 8601. */
  start: string
  end: string | null
  /** Le bot ne relaie que les events à venir ou en cours. */
  status: "scheduled" | "active"
  /** Lieu, ou nom du salon ; `null` sinon. */
  location: string | null
  /** Inscrits ; `null` si Discord ne le fournit pas. */
  user_count: number | null
  creator_id: Snowflake | null
  image: string | null
  url: string
  /** Récompense lue dans la description (`XP: 200`), `null` si absente. */
  xp_reward: number | null
  /** `null` : pas d'organisateur, ou base indisponible. */
  organizer: EventOrganizer | null
}

export interface EventsResponse {
  events: DiscordEvent[]
  /** Présent (`true`) quand la réponse est un dernier état connu. */
  stale?: boolean
}

// ── Statut d'Hermes : /hermes/status ─────────────────────────────────────────

export interface HermesAvailability {
  /** `null` tant que le bot a moins de 30 jours de relevés. */
  percent: number | null
  /** Premier relevé, ISO 8601 ; `null` sans aucun relevé. */
  since: string | null
}

export interface HermesToday {
  /** Aucune table ne journalise l'XP distribuée : toujours `null` pour l'instant. */
  xp_distributed: number | null
  achievements: number | null
  tickets: number | null
  /** Aucune table ne journalise les rappels de bump : toujours `null` pour l'instant. */
  bump_reminders: number | null
}

export interface HermesCurvePoint {
  hour: string
  /** `null` : heure sans relevé. */
  messages: number | null
}

export interface HermesStatus {
  online: boolean
  /** `null` quand le bot est hors ligne ou muet. */
  latency_ms: number | null
  availability: HermesAvailability
  commands_served: number | null
  today: HermesToday
  daily_curve: HermesCurvePoint[]
  /** Présent (`true`) quand une requête a échoué : valeurs de repli. */
  stale?: boolean
}

// ── Galerie : /gallery, /gallery/highlights ──────────────────────────────────

export type GalleryKind = "image" | "clip"

export interface GalleryAuthor {
  id: Snowflake
  name: string
  avatar: string | null
}

export interface GalleryItem {
  id: number
  kind: GalleryKind
  /** Image : chemin `/media/gallery/…` ; clip : URL du clip. */
  url: string | null
  /** Fournisseur du clip ; `null` pour une image. */
  provider: string | null
  caption: string | null
  author: GalleryAuthor
  created_at: string | null
}

export interface GalleryResponse {
  items: GalleryItem[]
}

// ── État-major : /staff ──────────────────────────────────────────────────────

export interface StaffMember {
  id: Snowflake
  name: string
  avatar: string | null
  role: string | null
  /** `null` quand la base est indisponible. */
  grade: PublicGrade | null
  /** `null` quand la base est indisponible. */
  level: number | null
  motto: string | null
  /** Clés de jeux actifs. */
  games: string[]
}

export interface StaffResponse {
  staff: StaffMember[]
  /** Présent (`true`) quand la liste est dégradée ou périmée. */
  stale?: boolean
}

// ── Contenus : /games, /pages/{slug}, /settings/public ───────────────────────

export interface Game {
  key: string
  name: string
  color: string
  image: string | null
  /** Accroche saisie dans l'admin (120 caractères au plus) ; `null` : texte générique. */
  tagline: string | null
  /** `null` : bot muet ou compteur invalide. */
  players: number | null
  forum_url: string | null
  /** Commande slash du jeu, `null` tant qu'elle n'est pas inscrite (non provisionné ou archivé). */
  command_name?: string | null
}

/** Qui joue ce soir ? : une annonce de partie. `mine` et `joined` valent `false` hors connexion. */
export interface LfgPost {
  id: number
  game_key: string
  user_id: Snowflake
  username: string
  avatar: string | null
  /** Heure de départ, ISO 8601. */
  starts_at: string
  slots: number
  slots_left: number
  note: string | null
  joiners: { user_id: Snowflake; username: string }[]
  mine: boolean
  joined: boolean
}

export interface LfgBoard {
  posts: LfgPost[]
  /** Joueurs en ligne par jeu (nombres seulement) ; `null` : bot muet. */
  presence: { key: string; online: number }[] | null
  /** Jeux dont le membre connecté détient le rôle ; `null` : hors connexion ou bot muet. */
  my_games: string[] | null
  /** Identifiant du membre connecté, `null` pour un visiteur. */
  viewer: Snowflake | null
}

export interface LfgInput {
  game_key: string
  /** ISO 8601 avec fuseau. */
  starts_at: string
  slots: number
  note?: string
}

/** Notifications push : disponibilité (clés serveur présentes) et clé publique VAPID. */
export interface PushConfig {
  enabled: boolean
  public_key: string | null
}

export interface PushPreferences {
  lfg: boolean
  /** Jeux dont les nouvelles annonces sont reçues. */
  lfg_games: string[]
  bell: boolean
  alerts: boolean
  /** Au moins un appareil abonné. */
  subscribed: boolean
  /** Le membre peut recevoir les alertes d'administration. */
  can_alerts: boolean
}

/** Anniversaire du membre : jour et mois, jamais l'année. */
export interface Birthday {
  day: number
  month: number
  /** Date (ISO) à partir de laquelle la date peut être modifiée. */
  next_change: string
}

export interface PushSubscriptionInput {
  endpoint: string
  keys: { p256dh: string; auth: string }
}

export interface GamesResponse {
  games: Game[]
  /** Présent (`true`) quand la base est illisible. */
  stale?: boolean
}

export interface SitePage {
  slug: string
  title: string
  body_md: string
  updated_at: string | null
}

export interface PublicSettings {
  invite_url: string | null
  ticket_panel_url: string | null
}

// ── Utilisateur connecté : /auth/me ──────────────────────────────────────────

export interface SessionUser {
  user_id: Snowflake
  is_admin: boolean
  is_redacteur: boolean
  /** Droits effectifs, triés (tout le catalogue pour le propriétaire et le rôle admin). */
  permissions: SitePermission[]
}

// ── Articles et tags ─────────────────────────────────────────────────────────

export interface Tag {
  id: number
  name: string
  slug: string
  color: string
}

export interface TagInput {
  name: string
  color?: string
}

export interface ArticleAuthor {
  /** `null` : auteur anonymisé (affiché « Ancien membre »). */
  user_id: Snowflake | null
  username: string
  discord_avatar: string | null
}

export interface Article {
  id: number
  /** `null` : auteur anonymisé par la purge RGPD (affiché « Ancien membre »). */
  author_id: Snowflake | null
  title: string
  slug: string
  content: string
  cover_image_url: string | null
  published: boolean
  created_at: string
  updated_at: string
  tags: Tag[]
  /** `null` : l'auteur a quitté la base. */
  author: ArticleAuthor | null
}

export interface ArticleList {
  articles: Article[]
  total: number
  page: number
  limit: number
}

export interface ArticleCreateInput {
  title: string
  content: string
  cover_image_url?: string | null
  published: boolean
  tag_ids: number[]
}

export interface ArticleListParams {
  page?: number
  limit?: number
  tag?: string
  search?: string
}

// ── Classements : /leaderboard/* et /xp/* ────────────────────────────────────

export interface LbPage<T> {
  leaderboard: T[]
  total: number
  page: number
  limit: number
}

interface RankedUser {
  user_id: Snowflake
  username: string
  discord_avatar: string | null
}

export interface VoiceEntry extends RankedUser {
  total_seconds: number
  formatted: string
  global_rank: number
}

export interface MessagesEntry extends RankedUser {
  total_messages: number
  global_rank: number
}

export interface AchievementEntry extends RankedUser {
  achievement_count: number
  global_rank: number
}

export interface BumpEntry extends RankedUser {
  bump_count: number
  global_rank: number
}

export interface InviteEntry extends RankedUser {
  invite_count: number
  global_rank: number
}

export interface LevelEntry extends RankedUser {
  current_level: number
  total_xp: number
  global_rank: number
  grade: PublicGrade
}

export interface StreakEntry extends RankedUser {
  current_streak: number
  max_streak: number
  xp_multiplier: number
  global_rank: number
}

export interface GlobalEntry extends RankedUser {
  voice_formatted: string
  total_messages: number
  achievement_count: number
  global_score: number
  global_rank: number
}

/** `/leaderboard/xp` et `/xp/leaderboard` : lignes brutes de `user_xp`. */
export interface XpEntry extends RankedUser {
  total_xp: number
  weekly_xp: number
  current_level: number
}

export type XpPeriod = "all" | "weekly"

export interface MyRanks {
  global_rank: number
  voice_rank: number
  messages_rank: number
  achievements_rank: number
  bumps_rank: number
  invites_rank: number
  level_rank: number
  streak_rank: number
}

/** `/xp/{user_id}` : ligne `user_xp` (ou zéros) et grade. */
export interface XpData {
  user_id: Snowflake
  total_xp: number
  weekly_xp: number
  current_level: number
  grade: PublicGrade
  [key: string]: unknown
}

// ── Utilisateurs : /users/* ──────────────────────────────────────────────────

export interface Achievement {
  id: number
  name: string
  description: string
  icon: string
  points: number
  unlocked_at: string | null
}

export interface AchievementWithStatus {
  id: number
  name: string
  description: string
  icon: string
  points: number
  condition_type: string
  unlocked: boolean
  unlocked_at: string | null
}

/** Ligne du catalogue public `/achievements`. */
export interface CatalogAchievement {
  id: number
  name: string
  description: string | null
  icon: string | null
  points: number
  condition_type: string
  /** Membres actifs (`is_member`) qui l'ont débloqué. */
  unlocked_count: number
}

export interface AchievementCatalog {
  achievements: CatalogAchievement[]
  /** Membres actifs : dénominateur de la rareté. */
  members_total: number
  /** Présent (`true`) quand la base est illisible : liste vide. */
  stale?: boolean
}

/** `/users/{id}/stats` (connecté). */
export interface UserStats {
  user: {
    user_id: Snowflake
    username: string
    nickname: string | null
    discord_avatar: string | null
    last_seen: string | null
  }
  stats: {
    total_messages: number
    voice_hours: number
    voice_seconds: number
    warn_count: number
    msg_rank: number
    voice_rank: number
    xp_total: number
    current_level: number
    current_streak: number
    max_streak: number
    xp_multiplier: number
    bump_count: number
    bump_rank: number
    msg_current_streak: number
    msg_max_streak: number
  }
  achievements: Achievement[]
}

/** `/users/{id}/public`. */
export interface PublicUserStats {
  user_id: Snowflake
  username: string
  nickname: string | null
  discord_avatar: string | null
  stats: {
    total_messages: number
    voice_seconds: number
    voice_formatted: string
    total_xp: number
    current_level: number
    grade: PublicGrade
    achievement_count: number
    current_streak: number
    msg_current_streak: number
    bump_count: number
    /** Jour d'arrivée à Paris (`AAAA-MM-JJ`) ; `null` : pas encore enregistrée. */
    member_since: string | null
  }
  achievements: Achievement[]
}

// ── Activité, quêtes, notifications, réputation, commentaires ────────────────

export interface ActivityDay {
  date: string
  count: number
}

export interface DailyActivity {
  date: string
  messages: number
}

/** `already_rewarded` : quête redéployée dont la récompense a déjà été versée pour la période. */
export type QuestStatus = "active" | "completed" | "claimed" | "already_rewarded"

export type QuestDifficulty = "easy" | "medium" | "hard"
export type QuestPeriod = "daily" | "weekly"

export interface Quest {
  difficulty?: QuestDifficulty
  period?: QuestPeriod
  id: number
  title: string
  description: string | null
  quest_type: string
  target_value: number
  xp_reward: number
  icon: string | null
  current_progress: number
  status: QuestStatus
  week_start: string
  week_end: string
  is_active: boolean
  [key: string]: unknown
}

export interface Notification {
  id: number
  user_id: Snowflake
  type: string
  title: string
  body: string | null
  related_id: number | null
  is_read: boolean
  created_at: string
}

export interface EndorsementSkill {
  skill: string
  count: number
}

export interface Endorsements {
  skills: EndorsementSkill[]
  total: number
}

export interface ReputationEntry extends RankedUser {
  total_endorsements: number
}

export interface ArticleComment {
  id: number
  article_id: number
  /** `null` : auteur anonymisé par la purge RGPD (`username` vaut alors « Ancien membre »). */
  user_id: Snowflake | null
  content: string
  parent_id: number | null
  vote_count: number
  created_at: string
  username: string
  discord_avatar: string | null
}

// ── Tickets (admin) ──────────────────────────────────────────────────────────

export type TicketStatus = "open" | "closed"

export interface TicketSummary {
  id: number
  ticket_number: number
  user_id: Snowflake
  username: string
  subject: string | null
  status: TicketStatus
  created_at: string | null
  closed_at: string | null
  has_transcript: boolean
  /** Qui doit répondre (`null` : ticket fermé). */
  awaiting?: TicketAwaiting | null
  /** Le staff a écrit depuis la dernière ouverture de la discussion par le membre. */
  unread?: boolean
}

export type TicketAwaiting = "staff" | "member"

export interface TicketList {
  tickets: TicketSummary[]
  total: number
  page: number
  limit: number
}

/** Champ d'un formulaire de ticket (5 au plus par type). */
export interface TicketTypeField {
  label: string
  required: boolean
  long: boolean
  placeholder: string | null
}

/** Type de ticket proposé aux membres (panneau Discord et page `/tickets`). */
export interface PublicTicketType {
  id: number
  slug: string
  label: string
  emoji: string
  description: string
  fields: TicketTypeField[]
}

/** Type vu par l'administration, avec ses réglages. */
export interface AdminTicketType extends PublicTicketType {
  prefix: string
  position: number
  enabled: boolean
}

export interface TicketTypeInput {
  slug?: string
  label: string
  emoji: string
  description: string
  prefix: string
  position: number
  enabled: boolean
  fields: TicketTypeField[]
}

export interface TicketAttachment {
  url: string
  filename: string
  image: boolean
}

export interface TicketMessage {
  id: string
  author_id: string
  author_name: string
  avatar_url: string | null
  content: string
  from_site: boolean
  created_at: string
  attachments: TicketAttachment[]
  /** Écrit par le visiteur lui-même. */
  mine: boolean
}

export interface TicketConversation {
  ticket: {
    id: number
    ticket_number: number
    subject: string | null
    status: TicketStatus
    awaiting: TicketAwaiting | null
  }
  messages: TicketMessage[]
}

export interface OpenedTicket {
  channel_id: string
  guild_id: string
}

export interface TicketTypeWriteResult {
  id: number
  panel_refreshed: boolean
}

// ── Administration ───────────────────────────────────────────────────────────

export interface AdminStats {
  members: number
  total_messages: number
  total_warns: number
  total_articles: number
}

export interface CommandToggle {
  command_name: string
  enabled: boolean
}

/** Corps des actions de modération ; `user_id` est un identifiant Discord (chaîne). */
export interface ModerationAction {
  user_id: Snowflake
  reason?: string
  /** Minutes, pour `timeout` (60 par défaut côté API). */
  duration?: number
}

export interface Warn {
  id: number
  user_id: Snowflake
  reason: string
  /** Timestamp Unix, en secondes. */
  create_time: number
  /** `null` : modérateur anonymisé par la purge RGPD. */
  moderator_id: Snowflake | null
  moderator_username: string | null
}

export interface AdminWarn extends Warn {
  username: string
  discord_avatar: string | null
}

/** Ligne du journal unique (`GET /admin/audit`). Dates en UTC (ISO 8601 avec décalage). */
export interface AuditEvent {
  id: number
  occurred_at: string
  kind: string
  action: string
  source: string
  actor_id: Snowflake | null
  actor_name: string | null
  target_id: Snowflake | null
  target_name: string | null
  channel_id: Snowflake | null
  channel_name: string | null
  success: boolean
  /** Jamais null : `{}` si vide. */
  details: Record<string, unknown>
}

export interface AuditPage {
  events: AuditEvent[]
  total: number
  page: number
  pages: number
}

/** Actions présentes par type, et salons connus du journal (`GET /admin/audit/facets`). */
export interface AuditFacets {
  kinds: Record<string, string[]>
  channels: { id: Snowflake; name: string }[]
}

/** Filtres du journal ; champs absents ou vides = pas de filtre. `from`/`to` : `YYYY-MM-DD`. */
export interface AuditFilters {
  kind?: string[]
  action?: string[]
  source?: string[]
  channelId?: Snowflake
  actor?: string
  target?: string
  from?: string
  to?: string
  failedOnly?: boolean
  q?: string
}

/** Ligne du journal du site (`GET /admin/journal/actions`) ; `request_id` seulement pour un administrateur. */
export interface SiteAction extends AuditEvent {
  request_id?: string | null
}

export interface SiteActionsPage {
  events: SiteAction[]
  total: number
  page: number
  pages: number
}

/** Actions présentes et auteurs connus (`GET /admin/journal/actions/facets`). */
export interface SiteActionFacets {
  actions: string[]
  actors: { id: string; name: string }[]
}

/** Filtres de l'onglet Actions ; champs absents ou vides = pas de filtre. */
export interface SiteActionFilters {
  /** Absent : actions faites depuis le site ; `discord` : commandes, boutons, menus et formulaires du bot. */
  origin?: "discord"
  q?: string
  actor?: string
  action?: string[]
  from?: string
  to?: string
  failedOnly?: boolean
}

/** Requête HTTP enregistrée (`GET /admin/journal/requests`, administrateurs). */
export interface SiteRequest {
  id: string
  occurred_at: string
  method: string
  path: string
  route: string | null
  query: string | null
  status: number
  duration_ms: number
  user_id: string | null
  user_name: string | null
  ip: string | null
  user_agent: string | null
  body: Record<string, unknown> | unknown[] | null
}

export interface SiteRequestsPage {
  requests: SiteRequest[]
  total: number
  page: number
  pages: number
}

/** Filtres de l'onglet Requêtes. `status` : `2xx` à `5xx`. */
export interface SiteRequestFilters {
  q?: string
  user?: string
  method?: string
  route?: string
  status?: string
  /** Échecs seulement : statut 400 et plus (`failed=true`). */
  failed?: boolean
  from?: string
  to?: string
  requestId?: string
}

export interface UserSearchResult {
  user_id: Snowflake
  username: string
  discord_avatar: string | null
}

export interface QuestTemplate {
  difficulty?: QuestDifficulty
  period?: QuestPeriod
  id: number
  title: string
  description: string | null
  quest_type: string
  target_value: number
  xp_reward: number
  icon: string
  is_enabled: boolean
  [key: string]: unknown
}

export interface QuestTemplateInput {
  difficulty?: QuestDifficulty
  period?: QuestPeriod
  title: string
  description?: string | null
  quest_type: string
  target_value: number
  xp_reward?: number
  icon?: string
  is_enabled?: boolean
}

export interface GameInput {
  name: string
  color: string
  image?: string | null
  tagline?: string | null
  discord_role_id?: Snowflake | null
  forum_channel_id?: Snowflake | null
  position?: number
  active?: boolean
  emoji?: string
  command_name?: string
}

export interface StaffProfileInput {
  motto: string | null
  games: string[]
}

export interface GradeInput {
  name: string
  color: string
  level_min: number
}

export interface PageInput {
  title: string
  body_md: string
}

export interface SettingItem {
  key: string
  label: string
  kind: string
  value: string
  can_create: boolean
  /** Rôle qui donne des droits : modifiable par le propriétaire et les admins seulement. */
  admin_only: boolean
  resolved: { id: string; name: string | null; exists: boolean | null } | null
}

export interface SettingGroup {
  name: string
  items: SettingItem[]
}

export interface SettingsResponse {
  groups: SettingGroup[]
}

export interface Ok {
  ok: boolean
}

// ── Administration : lectures propres aux sous-pages ─────────────────────────

/** `GET /admin/commands` : état de chaque commande slash et sa description Discord. */
export interface CommandsResponse {
  commands: Record<string, boolean>
  descriptions?: Record<string, string>
}

export type DiscordChannelType = "text" | "forum" | "voice" | "category"

/** `GET /admin/discord/channels` (salons et catégories du serveur, dans l'ordre Discord). */
export interface DiscordChannel {
  id: Snowflake
  name: string
  type: DiscordChannelType
  /** Catégorie parente ; `null` à la racine ou pour une catégorie. */
  category: string | null
}

/** `GET /admin/discord/roles` (sans @everyone, du plus haut au plus bas). */
export interface DiscordRole {
  id: Snowflake
  name: string
  /** Couleur Discord en entier (0 : pas de couleur). */
  color: number
}

// ── Accès au site par rôle : /admin/access ───────────────────────────────────

export interface AccessRole {
  id: Snowflake
  name: string
  color: number
  /** Position Discord (plus haut = plus grand). */
  position: number
  /** Rôle géré par une intégration (bot) : non attribuable à la main. */
  managed: boolean
  permissions: string[]
  /** Propriétaire, ou rôle strictement sous le rôle le plus haut de l'acteur. */
  editable: boolean
}

/** `GET /admin/access` : rôles par position décroissante, sans @everyone. */
export interface AccessOverview {
  catalog: Array<{ key: string; label: string }>
  roles: AccessRole[]
  actor: { top_position: number; is_owner: boolean; permissions: string[] }
}

/** `PUT /admin/access/{role_id}` : droits enregistrés, dédoublonnés et triés. */
export interface AccessUpdateResult {
  id: Snowflake
  permissions: string[]
}

/** `PUT /admin/access/batch` : un rapport par rôle (un refus ne bloque pas les autres). */
export interface AccessBatchItem {
  id: Snowflake
  name: string | null
  status: "changed" | "unchanged" | "refused" | "not_found" | "failed"
  permissions: string[]
  added: string[]
  removed: string[]
  error: string | null
}

export interface AccessBatchResult {
  results: AccessBatchItem[]
}

/** Rôle de `GET /admin/permissions/discord` (même forme dans la réponse du PUT). */
export interface DiscordPermissionRole {
  id: Snowflake
  name: string
  position: number
  managed: boolean
  /** @everyone. */
  is_default: boolean
  /** Drapeaux du catalogue (`PERMISSION_FAMILIES`) accordés au rôle. */
  permissions: string[]
  editable: boolean
  /** Raison rédigée par l'API quand le rôle n'est pas modifiable. */
  refusal: string | null
  /** Drapeaux que l'acteur peut basculer seul sur ce rôle (`[]` si non modifiable). */
  editable_flags: string[]
}

/** `GET /admin/permissions/discord` : rôles du plus haut au plus bas, @everyone compris. */
export interface DiscordPermissionsOverview {
  families: Array<{ family: string; permissions: Array<{ key: string; label: string }> }>
  roles: DiscordPermissionRole[]
  actor: { is_owner: boolean; top_position: number; permissions: string[]; is_admin: boolean }
}

/** `PUT /admin/permissions/discord/{role_id}`. */
export interface DiscordPermissionsUpdateResult {
  changed: boolean
  role: DiscordPermissionRole
}

/** Commande Hermes et sa liste blanche de rôles. */
export interface CommandPermission {
  name: string
  description: string
  /** Réservée aux admins (`@administration_only`) : liste vide = administrateurs seulement. */
  admin_only: boolean
  /** Protégée aussi par une permission Discord native. */
  native_protected: boolean
  /** Liste blanche ; rôle supprimé de Discord : `name: null, deleted: true`. */
  roles: Array<{ id: Snowflake; name: string | null; deleted: boolean }>
  editable: boolean
}

/** `GET /admin/permissions/commands`. */
export interface CommandPermissionsOverview {
  commands: CommandPermission[]
  roles: Array<{ id: Snowflake; name: string; color: number; position: number; assignable: boolean }>
  actor: { is_owner: boolean; top_position: number; is_admin: boolean }
}

/** `PUT /admin/permissions/commands/{name}` ; `reload_failed` : enregistré, bot pas encore à jour. */
export interface CommandPermissionsUpdateResult {
  command: string
  role_ids: Snowflake[]
  changed: boolean
  reload_failed: boolean
}

/** `PUT /admin/settings/{key}` ; `value` vide : réglage effacé, le défaut s'applique. */
export interface StreamAlertInput {
  platform: "twitch" | "youtube"
  channel: string
  discord_channel_id: Snowflake
  role_id: Snowflake | null
  /** `null` ou vide : message par défaut. */
  message: string | null
}

/** `PATCH /admin/stream-alerts/{id}` : corps complet, la fiche est réécrite telle quelle. */
export interface StreamAlertUpdate {
  discord_channel_id: Snowflake
  role_id: Snowflake | null
  message: string | null
  enabled: boolean
}

export interface StreamAlert {
  id: number
  platform: "twitch" | "youtube"
  name: string
  channel_id: Snowflake
  role_id: Snowflake | null
  /** `null` : message par défaut. */
  message: string | null
  /** `false` : en pause, rien n'est annoncé. */
  /** Logo Twitch ; absent pour YouTube ou si Twitch ne répond pas. */
  avatar?: string | null
  enabled: boolean
}

/** `GET /admin/stream-alerts` (`streamers.manage`) : aucun secret ; `client_id` pour les administrateurs seulement. */
export interface StreamAlerts {
  alerts: StreamAlert[]
  twitch: { configured: boolean; client_id: string | null; updated_at: string | null }
  youtube: { configured: boolean; updated_at: string | null }
}

/** « Vérifier » : `unused` quand Hermes n'utilise pas le réglage. */
export interface CheckResult {
  status: "ok" | "problems" | "unused"
  problems: string[]
  notes: string[]
}

/** Le salon d'essai est-il prêt à recevoir ? */
export interface TestStatus {
  ready: boolean
  reason: string | null
  channel: string | null
}

/** Une phrase essayée contre l'automod : rien n'est gardé. */
export interface PhraseVerdict {
  deleted: boolean
  detail: string | null
  notes: string[]
}

export interface SettingPutResult {
  key: string
  value: string
  bot_reloaded: boolean
}

/** `POST /admin/settings/{key}/create-channel` : le salon réglé (créé s'il manquait). */
export interface CreatedChannel {
  id: Snowflake
  name: string
}

/** `GET /admin/games` : tous les jeux, désactivés compris, avec leurs champs éditables. */
export interface AdminGame {
  key: string
  name: string
  color: string
  image: string | null
  tagline: string | null
  discord_role_id: Snowflake | null
  forum_channel_id: Snowflake | null
  position: number
  /** Affiché sur le site public. */
  active: boolean
  emoji: string | null
  command_name: string | null
  lfg_cooldown: number
  /** Rôle, forum et commande créés ou rattachés par le bot. */
  provisioned: boolean
  /** Désactivé côté Discord : commande retirée, forum archivé. */
  archived: boolean
  /** État Discord d'après le bot ; `null` : bot muet ou jeu pas encore relu. */
  status: GameDiscordStatus | null
}

export type GameDiscordStatus = {
  role: "ok" | "missing"
  forum: "ok" | "missing"
  command: "ok" | "missing" | "none"
}

/** `GET /admin/games`. */
export interface AdminGamesResponse {
  bot_reachable: boolean
  games: AdminGame[]
}

/** `POST /admin/games/{key}/provision` : `created` vide = rôle et forum réutilisés. */
/** Surcharge de permissions d'un forum (noms discord.py) : `GET /admin/games/resync-permissions`. */
export interface ForumOverwrite {
  allow: string[]
  deny: string[]
}

/** Aperçu en lecture seule de la réécriture d'un forum de jeu : surcharges retirées, modifiées, ajoutées. */
export interface ForumResyncPreview {
  key: string
  game: string
  forum_id: Snowflake
  forum: string
  changes: Array<{
    target: string
    kind: "role" | "member"
    change: "removed" | "modified" | "added"
    before: ForumOverwrite | null
    after: ForumOverwrite | null
  }>
}

/** Forum resté en échec lors d'une réécriture partielle. */
export interface ForumResyncFailure {
  key: string
  forum: string
  error: string
}

export interface GameProvisionResult {
  role_id: Snowflake
  forum_id: Snowflake
  command: string | null
  created: Array<"role" | "forum">
  status: GameDiscordStatus | null
}

/** `GET /admin/gallery` : élément de galerie avec son état de modération. */
export interface AdminGalleryItem extends GalleryItem {
  hidden: boolean
}

/** `GET /admin/quests/active` : quête de la semaine et sa participation. */
export interface ActiveQuest {
  id: number
  title: string
  description: string | null
  quest_type: string
  target_value: number
  xp_reward: number
  icon: string
  week_start: string
  week_end: string
  participant_count: number
  completed_count: number
}

export interface QuestDeployResult {
  deployed: number
  week_start: string
  week_end: string
}

/** `GET /admin/analytics`. */
export interface AnalyticsData {
  actions_14d: Array<{ date: string; label: string; warn: number; kick: number; ban: number; timeout: number }>
  level_distribution: Array<{ level_range: string; count: number }>
  quest_completion: Array<{ title: string; participants: number; completed: number; rate: number }>
  top_xp_weekly: Array<{ username: string; weekly_xp: number }>
  summary: { active_members: number; total_messages: number; warns_30d: number; quests_done_7d: number }
}

// ── Rôles et règles automatiques : /admin/roles, /admin/role-rules, /admin/jobs ─

/** Rôle du serveur vu par la gestion des rôles (`GET /admin/roles`). */
export interface ManagedRole {
  id: Snowflake
  name: string
  color: number
  position: number
  /** Géré par une intégration : jamais modifiable ni attribuable. */
  managed: boolean
  /** Porteurs du rôle (bots compris). */
  members: number
  /** Strictement sous le rôle le plus haut du bot. */
  below_bot: boolean
  /** Non géré par une intégration, sous le bot, sous l'acteur (ou acteur propriétaire). */
  editable: boolean
}

/** Rôle porté par un membre (`GET /admin/members/{id}/roles`), du plus haut au plus bas. */
export interface MemberRole {
  id: Snowflake
  name: string
  color: number
  position: number
  managed: boolean
  /** L'acteur peut le retirer (`members.roles`, sous lui et sous le bot, non géré par une intégration). */
  editable: boolean
}

export interface RolesOverview {
  roles: ManagedRole[]
  actor: { top_position: number; is_owner: boolean; permissions: string[] }
}

export interface RoleInput {
  name: string
  color: number
}

/** Lot : exactement une source, `confirm_count` = nombre affiché. */
export type BulkRolesInput = { action: "add" | "remove"; confirm_count: number } & (
  | { user_ids: Snowflake[] }
  | { from_role_id: Snowflake }
)

/** État d'un travail du bot ; `added`… présents pour l'application d'une règle. */
export interface RoleJob {
  state: "running" | "done" | "interrupted" | "failed"
  done: number
  total: number
  errors: number
  added?: number
  removed?: number
  skipped?: number
  missing_role?: boolean
}

export type RoleRuleCondition =
  | "voice_hours"
  | "messages"
  | "level"
  | "grade"
  | "achievement"
  | "streak_days"
  | "bumps"
  | "invites"
  | "seniority_years"

export interface RoleRule {
  id: number
  condition_type: RoleRuleCondition
  condition_value: string
  role_id: Snowflake | null
  /** Ancien rôle mémorisé au dernier changement de rôle (seul retirable par « apply »). */
  previous_role_id: Snowflake | null
  create_role_name: string | null
  create_role_color: number | null
  remove_when_lost: boolean
  exclusive_group: string | null
  active: boolean
  /** Faux : mode aperçu (seule l'évaluation à l'évènement agit). */
  reconcile: boolean
  role_name: string | null
  /** Le rôle cible n'existe plus sur le serveur. */
  missing_role: boolean
  achievement_name?: string | null
}

export interface RoleRuleInput {
  condition_type: RoleRuleCondition
  condition_value: string
  role_id?: Snowflake | null
  create_role_name?: string | null
  create_role_color?: number | null
  remove_when_lost?: boolean
  exclusive_group?: string | null
  active?: boolean
}

export interface RoleRuleWriteResult {
  rule: RoleRule
  /** Faux : Hermes n'a pas rechargé ses règles (effet à son redémarrage). */
  reloaded: boolean
}

export interface RoleRuleUpdateResult extends RoleRuleWriteResult {
  /** Renseigné quand le rôle de la règle a changé. */
  previous_role: { id: Snowflake; name: string; members: number } | null
}

export interface RoleRulePreview {
  gain: Array<{ id: Snowflake; name: string }>
  lose: Array<{ id: Snowflake; name: string }>
  missing_role: boolean
}

export interface RoleRuleApplyInput {
  confirm: true
  remove_previous_role_id?: Snowflake
  confirm_previous_members?: number
}

// ── Salons et modèles d'accès : /admin/channels (étape 5) ───────────────────

export type ChannelKind = "text" | "voice" | "forum" | "announcement" | "category"
export type ChannelTemplateName = "public" | "role_required" | "announcements" | "staff"

/** Salon de l'arbre (ordre Discord : salons sans catégorie, puis chaque catégorie suivie des siens). */
export interface ManagedChannel {
  id: Snowflake
  name: string
  type: ChannelKind
  position: number
  parent_id: Snowflake | null
  /** Nombre de surcharges de permissions du salon. */
  overwrites: number
  /** Dernier modèle appliqué depuis le site (`null` : aucun). */
  template: { template: ChannelTemplateName; roles: Snowflake[]; applied_by: string | null; applied_at: string | null } | null
  /** L'acteur voit le salon dans Discord (propriétaire : toujours). */
  visible_to_actor: boolean
}

export interface ChannelRole {
  id: Snowflake
  name: string
  color: number
  position: number
  managed: boolean
  /** Utilisable comme rôle d'un modèle : strictement sous l'acteur (ou acteur propriétaire). */
  assignable: boolean
}

export interface ChannelsOverview {
  channels: ManagedChannel[]
  /** Modèles proposés (« staff » : admins seulement). */
  templates: ChannelTemplateName[]
  roles: ChannelRole[]
  actor: { top_position: number; is_owner: boolean; permissions: string[]; is_admin: boolean }
  /** Admin : salons « Staff » appliqués avec d'autres rôles que les `staff_roles` actuels. */
  staff_resync: { pending: number; channel_ids: Snowflake[]; staff_roles_set: boolean } | null
}

export interface ChannelInput {
  name: string
  type: ChannelKind
  parent_id?: Snowflake
}

/** `parent_id: null` : sortir de la catégorie ; absent : inchangé. */
export interface ChannelUpdateInput {
  name?: string
  parent_id?: Snowflake | null
  position?: number
}

export type OverwriteBits = { allow: string[]; deny: string[] }

export interface OverwriteChange {
  target_id: Snowflake
  target_type: "role" | "member"
  target_name: string
  action: "add" | "update" | "remove"
  before: OverwriteBits | null
  after: OverwriteBits | null
}

export interface TemplatePreviewResult {
  channels: Array<{ id: Snowflake; name: string; type: ChannelKind; changes: OverwriteChange[] }>
  /** Nombre de salons concernés (catégorie + salons si synchronisée). */
  count: number
  token: string
}

export interface TemplateInput {
  template: ChannelTemplateName
  roles: Snowflake[]
  sync_children: boolean
}

export interface TemplateApplyResult {
  applied: number
  failed: Array<{ id: Snowflake; name: string; error: string }>
  /** Salons modifiés sur Discord dont la mémorisation a échoué (resynchronisation Staff impossible). */
  memo_failed: Snowflake[]
}

// ── Automod ──────────────────────────────────────────────────────────────────

export interface AutomodConfig {
  enabled: boolean
  words_enabled: boolean
  spam_enabled: boolean
  mentions_enabled: boolean
  invites_enabled: boolean
  raid_enabled: boolean
  blocked_words: string[]
  max_mentions: number
  spam_threshold: number
  spam_window_seconds: number
  strike_threshold: number
  strike_window_days: number
  mute_role_id: Snowflake | null
  invite_whitelist: string[]
  exempt_channel_ids: Snowflake[]
  exempt_role_ids: Snowflake[]
  log_channel_id: Snowflake | null
  raid_threshold: number
  raid_window_seconds: number
  raid_account_age_days: number
  reminder_hours: number
  audit_excluded_category_ids: Snowflake[]
}

export type AutomodConfigUpdate = Partial<AutomodConfig>

export interface AutomodCase {
  id: number
  user_id: Snowflake
  username: string
  ticket_channel_id: Snowflake | null
  status: "open" | "lifted" | "kicked" | "closed"
  opened_at: string | null
  decided_at: string | null
  decided_by: string | null
  decision: string | null
}

export interface ModerationReport {
  week_start: string
  week_end: string
  infractions: Record<string, number>
  top_members: { user_id: Snowflake; name: string; count: number }[]
  cases: Record<string, number>
  sanctions: Record<string, number>
  appeals: Record<string, number>
  checks: Record<string, number>
}

export interface ModerationAppeal {
  id: number
  user_id: Snowflake
  username: string
  ticket_channel_id: Snowflake | null
  status: "open" | "accepted" | "rejected"
  reason: string
  opened_at: string | null
  decided_at: string | null
  decided_by: string | null
}

export interface MemberCheck {
  id: number
  user_id: Snowflake
  username: string
  reasons: string[]
  status: "pending" | "approved" | "kicked" | "left"
  created_at: string | null
  decided_at: string | null
  decided_by: string | null
}

export interface AutomodLog {
  id: number
  user_id: Snowflake
  username: string
  action: string
  reason: string | null
  channel_id: Snowflake | null
  created_at: string | null
}

export interface AutomodLogList {
  logs: AutomodLog[]
  total: number
  page: number
  limit: number
}

export interface AutomodGap {
  channel_id: Snowflake
  name: string
  missing: string[]
  overridden_by: Snowflake[]
}

// ── Boutique WafiPiece ──
export type ShopKind = "role" | "title" | "streak_shield" | "xp_boost" | "voice_room"

export interface VoiceRental {
  id: number
  status: "pending" | "active" | "ended"
  expires_at: string
  abandoned: boolean
}

export interface VoiceRoomAdminData {
  category_id: string | null
  max_active: number
  rentals: Array<VoiceRental & { user_id: string; name: string | null; end_reason: string | null }>
  bans: Array<{ user_id: string; name: string | null }>
}

/** Salon de publication des publicités ; `null` : publicités fermées. */
export interface AdChannels {
  channel_id: string | null
}

export interface VoiceRoomMessage {
  message_id: string
  author_id: string
  author_name: string
  original_content: string
  content: string
  attachments: Array<{ name: string; url: string }>
  created_at: string
  edited_at: string | null
  deleted_at: string | null
}

export interface ShopItem {
  id: number
  kind: ShopKind
  name: string
  description: string
  price: number
  duration_days: number | null
}

export interface ShopOverview {
  balance: number
  /** Portefeuille infini (GroFlex) : affiché « -1 », achats gratuits. */
  infinite?: boolean
  daily_cap: number
  items: ShopItem[]
  purchases: Array<{
    id: number
    item_id: number | null
    name: string
    price: number
    status: "active" | "expired" | "used" | "refunded"
    expires_at: string | null
  }>
  history: Array<{ id: number; delta: number; reason: string; created_at: string }>
}

export interface ShopItemInput {
  kind: ShopKind
  name: string
  description: string
  price: number
  role_id: string | null
  duration_days: number | null
  enabled: boolean
}

export interface AdminShopItem extends ShopItemInput {
  id: number
}

/** Tombola ou pari ouvert, dans un salon que le membre voit. */
export interface ShopEvent {
  id: number
  kind: "raffle" | "bet"
  title: string
  options: string[]
  /** Article mis en jeu ; `null` : le pot de pièces. */
  prize: string | null
  pot: number
  ticket_price: number
  max_per_user: number
  closes_at: string
  /** Billets vendus (tombola, une case) ou mises par choix (pari). */
  totals: number[]
  mine: { choice: number; qty: number } | null
  creator: boolean
}

export type EventAnswer = "yes" | "maybe" | "no"

/** `GET /community-events` : un événement (les dates sont en ISO, affichées en heure de Paris). */
export interface CommunityEvent {
  id: number
  title: string
  description: string
  game_key: string | null
  game_name: string | null
  starts_at: string
  ends_at: string
  capacity: number | null
  organizer_name: string | null
  status: "scheduled" | "done" | "cancelled"
  yes_count: number
  maybe_count: number
  my_answer: "yes" | "maybe" | null
  voice_url: string | null
  /** Je suis l'organisateur (faux sans connexion). */
  is_mine: boolean
}

export interface CommunityEventDetail extends CommunityEvent {
  /** Vide sans connexion. */
  signups: Array<{ answer: "yes" | "maybe"; name: string }>
  can_manage: boolean
  /** Staff ou organisateur : peut modifier et annuler. */
  can_edit: boolean
  report: {
    attended_count: number
    attendees: string[]
    yes_total: number
    yes_attended: number
    peak: number
    duration_seconds: number
  } | null
}

export interface CommunityEventList {
  upcoming: CommunityEvent[]
  past: CommunityEvent[]
}

export interface CommunityEventConfig {
  announce_channel_id: string | null
  category_id: string | null
  max_minutes: number
  /** Les membres peuvent proposer des événements ; le staff n'est soumis à aucune limite. */
  member_creation: boolean
  member_weekly_max: number
  member_day_max: number
  day_max: number
}

/** Transcription du fil d'une annonce (gardée 90 jours après la suppression du fil). */
export interface CommunityEventTranscript {
  title: string
  available: boolean
  at: string | null
  thread_open: boolean
  entries: Array<{ at: string; author_id: string; author: string; bot: boolean; content: string; attachments: string[] }>
}

/** Ce que voit un membre qui propose un événement. */
export interface CommunityEventOptions {
  max_minutes: number
  can_create: boolean
  games: Array<{ key: string; name: string }>
}

/** `starts_at` : « AAAA-MM-JJTHH:MM » en heure de Paris. */
export interface CommunityEventInput {
  title: string
  description: string
  game_key: string | null
  starts_at: string
  minutes: number
  capacity: number | null
}

export type TwitchChannel = { login: string; name: string; avatar: string | null; live: boolean }

export type SimulationKind = "purchase" | "quest" | "command" | "ticket" | "event" | "automod" | "ad" | "suggestion"

/** Réponse de « Simuler » : ce qui se passerait pour un membre ; `ok: null` : à savoir, sans jugement. */
export interface Simulation {
  allowed: boolean
  lines: { ok: boolean | null; text: string }[]
}
