/**
 * Accès à web-api depuis le navigateur. Tout passe par `/api/proxy` : Next.js relaie
 * vers web-api (réseau Docker interne) en transmettant le cookie de session.
 */
import type {
  AdChannels, AdminShopItem,
  ShopEvent,
  VoiceRoomAdminData,
  VoiceRoomMessage,
  ShopItemInput,
  TicketConversation,
  AdminTicketType,
  OpenedTicket,
  TicketTypeInput,
  TicketTypeWriteResult,
  AutomodCase,
  AutomodConfigUpdate,
  ModerationReport,
  AutomodGap,
  AccessBatchResult,
  AccessUpdateResult,
  CommandPermissionsUpdateResult,
  DiscordPermissionsUpdateResult,
  ChannelInput,
  ChannelsOverview,
  ChannelUpdateInput,
  TemplateApplyResult,
  TemplateInput,
  TemplatePreviewResult,
  BulkRolesInput,
  ManagedRole,
  MemberRole,
  RoleInput,
  RoleJob,
  RoleRuleApplyInput,
  RoleRuleInput,
  RoleRulePreview,
  RoleRuleUpdateResult,
  RoleRuleWriteResult,
  RolesOverview,
  ActiveQuest,
  AuditFacets,
  AuditFilters,
  AuditPage,
  SiteActionFacets,
  SiteActionFilters,
  SiteActionsPage,
  SiteRequestFilters,
  SiteRequestsPage,
  CreatedChannel,
  QuestDeployResult,
  PhraseVerdict, TestStatus, CheckResult, SettingPutResult,
  Simulation, SimulationKind,
  StreamAlertInput,
  StreamAlerts, TwitchChannel,
  StreamAlertUpdate,
  AdminStats,
  AdminWarn,
  ActivityDay,
  Article,
  ArticleComment,
  ArticleCreateInput,
  ArticleList,
  CommandToggle,
  DailyActivity,
  Endorsements,
  ForumResyncFailure,
  ForumResyncPreview,
  GameDiscordStatus,
  GameInput,
  GameProvisionResult,
  LfgBoard,
  LfgInput,
  LfgPost,
  PushConfig,
  PushPreferences,
  PushSubscriptionInput,
  Birthday,
  CommunityEventConfig,
  CommunityEventOptions,
  CommunityEventInput,
  CommunityEventList,
  CommunityEventTranscript,
  EventAnswer,
  GradeInput,
  ModerationAction,
  Notification,
  Ok,
  PageInput,
  Quest,
  QuestTemplate,
  QuestTemplateInput,
  ReputationEntry,
  SessionUser,
  SettingsResponse,
  Snowflake,
  StaffProfileInput,
  Tag,
  TagInput,
  TicketList,
  UserSearchResult,
  Warn,
  XpData,
  XpEntry,
  XpPeriod,
  LbPage,
  VoiceEntry,
  MessagesEntry,
  PublicUserStats,
  UserStats,
} from "./types"

import { actionsQuery, auditQuery, requestsQuery } from "../audit"
import { query, seg } from "./query"
import { CRASH_MESSAGE } from "../crash-message"

const API = process.env.NEXT_PUBLIC_API_URL ?? "/api/proxy"

export { CRASH_MESSAGE }

/** Erreur HTTP de web-api : `status` pour réagir (401, 403, 429…), `message` pour l'afficher. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message)
    this.name = "ApiError"
  }
}

async function failure(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null
  const detail = typeof body?.detail === "string" ? body.detail : null
  if (res.status >= 500) {
    const before = detail ? `${detail.replace(/[.\s]+$/, "")}. ` : ""
    return new ApiError(res.status, `${before}${CRASH_MESSAGE}`)
  }
  return new ApiError(res.status, detail ?? (res.statusText || "Erreur API"))
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    credentials: "include",
    ...init,
    headers: { "Content-Type": "application/json", ...init.headers },
  })
  if (!res.ok) throw await failure(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Export CSV des actions du site avec les mêmes filtres. */
export function journalActionsCsvUrl(filters: SiteActionFilters): string {
  const qs = actionsQuery(filters)
  return `${API}/admin/journal/actions.csv${qs ? `?${qs}` : ""}`
}

/** Export CSV des requêtes (administrateurs). */
export function journalRequestsCsvUrl(filters: SiteRequestFilters): string {
  const qs = requestsQuery(filters)
  return `${API}/admin/journal/requests.csv${qs ? `?${qs}` : ""}`
}

const send = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
})

/** Export CSV du journal avec les mêmes filtres (lien GET : le proxy relaie le cookie). */
export function auditCsvUrl(filters: AuditFilters): string {
  const qs = auditQuery(filters)
  return `${API}/admin/audit.csv${qs ? `?${qs}` : ""}`
}

export const api = {
  auth: {
    me: () => request<SessionUser>("/auth/me"),
  },
  push: {
    config: () => request<PushConfig>("/push/config"),
    preferences: () => request<PushPreferences>("/push/preferences"),
    putPreferences: (p: Pick<PushPreferences, "lfg" | "lfg_games" | "bell" | "alerts">) =>
      request<Ok>("/push/preferences", send("PUT", p)),
    subscribe: (s: PushSubscriptionInput) => request<Ok>("/push/subscriptions", send("POST", s)),
    unsubscribe: (endpoint: string) => request<Ok>("/push/subscriptions", send("DELETE", { endpoint })),
  },
  birthday: {
    me: () => request<{ birthday: Birthday | null }>("/birthday/me"),
    put: (day: number, month: number) =>
      request<{ status: "ok" | "unchanged" }>("/birthday/me", send("PUT", { day, month })),
    remove: () => request<Ok>("/birthday/me", send("DELETE")),
  },
  communityEvents: {
    list: () => request<CommunityEventList>("/community-events"),
    signup: (id: number, answer: EventAnswer) =>
      request<Ok>(`/community-events/${seg(id)}/signup`, send("PUT", { answer })),
    admin: () =>
      request<{ config: CommunityEventConfig; games: Array<{ key: string; name: string }> }>("/community-events/admin"),
    options: () => request<CommunityEventOptions>("/community-events/options"),
    setConfig: (config: CommunityEventConfig) => request<Ok>("/community-events/admin/config", send("PUT", config)),
    create: (data: CommunityEventInput) => request<{ id: number }>("/community-events", send("POST", data)),
    update: (id: number, data: Partial<CommunityEventInput>) =>
      request<{ id: number }>(`/community-events/${seg(id)}`, send("PATCH", data)),
    cancel: (id: number) => request<{ id: number }>(`/community-events/${seg(id)}/cancel`, send("POST")),
    createAnnounceChannel: () =>
      request<{ id: string; name: string }>("/community-events/admin/announce-channel", send("POST")),
    transcript: (id: number) => request<CommunityEventTranscript>(`/community-events/${seg(id)}/transcript`),
  },
  lfg: {
    board: () => request<LfgBoard>("/lfg"),
    create: (data: LfgInput) => request<LfgPost>("/lfg", send("POST", data)),
    cancel: (id: number) => request<Ok>(`/lfg/${seg(id)}`, send("DELETE")),
    join: (id: number) => request<Ok>(`/lfg/${seg(id)}/join`, send("POST")),
    leave: (id: number) => request<Ok>(`/lfg/${seg(id)}/join`, send("DELETE")),
  },
  users: {
    stats: (id: Snowflake) => request<UserStats>(`/users/${seg(id)}/stats`),
    publicStats: (id: Snowflake) => request<PublicUserStats>(`/users/${seg(id)}/public`),
  },
  leaderboard: {
    messages: (limit = 10, page = 1) =>
      request<LbPage<MessagesEntry>>(`/leaderboard/messages${query({ page, limit })}`),
    voice: (limit = 10, page = 1) =>
      request<LbPage<VoiceEntry>>(`/leaderboard/voice${query({ page, limit })}`),
  },
  articles: {
    list: (page = 1, limit = 12, tag?: string) =>
      request<ArticleList>(`/articles${query({ page, limit, tag })}`),
    get: (slug: string) => request<Article>(`/articles/${seg(slug)}`),
    create: (data: ArticleCreateInput) => request<Article>("/articles", send("POST", data)),
    update: (id: number, data: Partial<ArticleCreateInput>) =>
      request<Article>(`/articles/${seg(id)}`, send("PUT", data)),
    delete: (id: number) => request<void>(`/articles/${seg(id)}`, send("DELETE")),
  },
  tags: {
    list: () => request<{ tags: Tag[] }>("/tags"),
    create: (data: TagInput) => request<Tag>("/tags", send("POST", data)),
    update: (id: number, data: Partial<TagInput>) => request<Tag>(`/tags/${seg(id)}`, send("PUT", data)),
    delete: (id: number) => request<void>(`/tags/${seg(id)}`, send("DELETE")),
  },
  media: {
    upload: async (file: File) => {
      const form = new FormData()
      form.append("file", file)
      const res = await fetch(`${API}/media/upload`, { method: "POST", credentials: "include", body: form })
      if (!res.ok) throw await failure(res)
      return (await res.json()) as { url: string; filename: string }
    },
  },
  voiceRooms: {
    renew: () => request<{ balance: number; expires_at: string }>("/voice-rooms/renew", send("POST")),
    abandon: () => request<{ ok: boolean }>("/voice-rooms/abandon", send("POST")),
    admin: () => request<VoiceRoomAdminData>("/voice-rooms/admin"),
    messages: (id: number, before?: string) =>
      request<{ messages: VoiceRoomMessage[]; more: boolean }>(
        `/voice-rooms/admin/${seg(id)}/messages${before ? `?before=${seg(before)}` : ""}`),
    setConfig: (category_id: string | null, max_active: number) =>
      request<{ ok: boolean }>("/voice-rooms/admin/config", send("PUT", { category_id, max_active })),
    end: (id: number) => request<{ ok: boolean }>(`/voice-rooms/admin/${seg(id)}/end`, send("POST")),
    ban: (userId: string) => request<{ ok: boolean }>(`/voice-rooms/admin/bans/${seg(userId)}`, send("PUT")),
    unban: (userId: string) => request<{ ok: boolean }>(`/voice-rooms/admin/bans/${seg(userId)}`, send("DELETE")),
  },
  shop: {
    buy: (itemId: number) => request<{ balance: number }>("/shop/buy", send("POST", { item_id: itemId })),
    events: () => request<{ events: ShopEvent[] }>("/shop/events"),
    stake: (eventId: number, choice: number, qty: number) =>
      request<{ balance: number }>(`/shop/events/${seg(eventId)}/stake`, send("POST", { choice, qty })),
    adChannels: () => request<AdChannels>("/shop/admin/ads"),
    setAdChannels: (data: AdChannels) => request<{ ok: boolean }>("/shop/admin/ads", send("PUT", data)),
    adminItems: () => request<{ items: AdminShopItem[] }>("/shop/admin/items"),
    createItem: (data: ShopItemInput) => request<{ id: number }>("/shop/admin/items", send("POST", data)),
    updateItem: (id: number, data: ShopItemInput) =>
      request<{ id: number }>(`/shop/admin/items/${seg(id)}`, send("PUT", data)),
    deleteItem: (id: number) => request<{ id: number }>(`/shop/admin/items/${seg(id)}`, send("DELETE")),
    pieces: (userId: string, amount: number, reason: string) =>
      request<{ applied: number; balance: number }>("/shop/admin/pieces", send("POST", { user_id: userId, amount, reason })),
  },
  admin: {
    ticketTypes: () => request<{ types: AdminTicketType[] }>("/tickets/admin/types"),
    createTicketType: (data: TicketTypeInput) =>
      request<TicketTypeWriteResult>("/tickets/admin/types", send("POST", data)),
    updateTicketType: (id: number, data: TicketTypeInput) =>
      request<TicketTypeWriteResult>(`/tickets/admin/types/${seg(id)}`, send("PUT", data)),
    deleteTicketType: (id: number) =>
      request<TicketTypeWriteResult>(`/tickets/admin/types/${seg(id)}`, send("DELETE")),
    refreshTicketPanel: () => request<{ panel_refreshed: boolean }>("/tickets/admin/panel/refresh", send("POST")),
    stats: () => request<AdminStats>("/admin/stats"),
    commands: () => request<{ commands: Record<string, boolean> }>("/admin/commands"),
    toggleCommand: (data: CommandToggle) => request<unknown>("/admin/commands/toggle", send("POST", data)),
    putAutomodConfig: (data: AutomodConfigUpdate) =>
      request<{ ok: boolean; reloaded: boolean }>("/automod/config", send("PUT", data)),
    automodCases: () => request<{ cases: AutomodCase[] }>("/automod/cases"),
    liftAutomodCase: (id: number) => request<{ ok: boolean }>(`/automod/cases/${seg(id)}/lift`, send("POST")),
    kickAutomodCase: (id: number) => request<{ ok: boolean }>(`/automod/cases/${seg(id)}/kick`, send("POST")),
    moderationReport: () => request<ModerationReport>("/modsuite/report"),
    decideAppeal: (id: number, action: "accept" | "reject") =>
      request<{ ok: boolean }>(`/modsuite/appeals/${seg(id)}/${action}`, send("POST")),
    decideMemberCheck: (id: number, action: "approve" | "kick") =>
      request<{ ok: boolean; outcome?: string }>(`/modsuite/checks/${seg(id)}/${action}`, send("POST")),
    automodAudit: () => request<{ gaps: AutomodGap[] }>("/automod/audit"),
    fixAutomodAudit: () => request<{ fixed: string[] }>("/automod/audit/fix", send("POST")),
    kick: (data: ModerationAction) => request<unknown>("/admin/kick", send("POST", data)),
    ban: (data: ModerationAction) => request<unknown>("/admin/ban", send("POST", data)),
    timeout: (data: ModerationAction) => request<unknown>("/admin/timeout", send("POST", data)),
    warn: (data: ModerationAction) => request<unknown>("/admin/warns", send("POST", data)),
    allWarns: () => request<{ warns: AdminWarn[] }>("/admin/warns"),
    getWarns: (userId: Snowflake) => request<{ warns: Warn[] }>(`/admin/warns/${seg(userId)}`),
    deleteWarn: (warnId: number) => request<{ success: boolean }>(`/admin/warns/${seg(warnId)}`, send("DELETE")),
    audit: (filters: AuditFilters, page = 1) => request<AuditPage>(`/admin/audit?${auditQuery(filters, page)}`),
    auditFacets: () => request<AuditFacets>("/admin/audit/facets"),
    journalActions: (filters: SiteActionFilters, page = 1) =>
      request<SiteActionsPage>(`/admin/journal/actions?${actionsQuery(filters, page)}`),
    journalFacets: (origin?: "discord") =>
      request<SiteActionFacets>(`/admin/journal/actions/facets${origin ? `?origine=${origin}` : ""}`),
    journalRequests: (filters: SiteRequestFilters, page = 1) =>
      request<SiteRequestsPage>(`/admin/journal/requests?${requestsQuery(filters, page)}`),
    putAccess: (roleId: Snowflake, permissions: string[]) =>
      request<AccessUpdateResult>(`/admin/access/${seg(roleId)}`, send("PUT", { permissions })),
    putAccessBatch: (roleIds: Snowflake[], permissions: string[], mode: "add" | "replace") =>
      request<AccessBatchResult>("/admin/access/batch", send("PUT", { role_ids: roleIds, permissions, mode })),
    putRolePermissions: (roleId: Snowflake, permissions: string[], confirmAdministrator: boolean) =>
      request<DiscordPermissionsUpdateResult>(
        `/admin/permissions/discord/${seg(roleId)}`,
        send("PUT", { permissions, confirm_administrator: confirmAdministrator }),
      ),
    putCommandPermissions: (name: string, roleIds: Snowflake[]) =>
      request<CommandPermissionsUpdateResult>(`/admin/permissions/commands/${seg(name)}`, send("PUT", { role_ids: roleIds })),
    roles: () => request<RolesOverview>("/admin/roles"),
    createRole: (data: RoleInput) => request<ManagedRole>("/admin/roles", send("POST", data)),
    updateRole: (roleId: Snowflake, data: Partial<RoleInput>) =>
      request<ManagedRole>(`/admin/roles/${seg(roleId)}`, send("PATCH", data)),
    deleteRole: (roleId: Snowflake, confirmMembers: number) =>
      request<Ok>(`/admin/roles/${seg(roleId)}`, send("DELETE", { confirm_members: confirmMembers })),
    memberRoles: (userId: Snowflake) => request<{ roles: MemberRole[] }>(`/admin/members/${seg(userId)}/roles`),
    addMemberRole: (userId: Snowflake, roleId: Snowflake) =>
      request<Ok>(`/admin/members/${seg(userId)}/roles/${seg(roleId)}`, send("POST")),
    removeMemberRole: (userId: Snowflake, roleId: Snowflake) =>
      request<Ok>(`/admin/members/${seg(userId)}/roles/${seg(roleId)}`, send("DELETE")),
    bulkRoles: (roleId: Snowflake, data: BulkRolesInput) =>
      request<{ job_id: string }>(`/admin/roles/${seg(roleId)}/bulk`, send("POST", data)),
    job: (jobId: string) => request<RoleJob>(`/admin/jobs/${seg(jobId)}`),
    createRoleRule: (data: RoleRuleInput) => request<RoleRuleWriteResult>("/admin/role-rules", send("POST", data)),
    updateRoleRule: (id: number, data: Partial<RoleRuleInput> & { reconcile?: boolean; preview_seen?: boolean }) =>
      request<RoleRuleUpdateResult>(`/admin/role-rules/${seg(id)}`, send("PATCH", data)),
    deleteRoleRule: (id: number) =>
      request<{ ok: boolean; reloaded: boolean }>(`/admin/role-rules/${seg(id)}`, send("DELETE")),
    previewRoleRule: (id: number) => request<RoleRulePreview>(`/admin/role-rules/${seg(id)}/preview`),
    applyRoleRule: (id: number, data: RoleRuleApplyInput) =>
      request<{ job_id: string; remove_job_id: string | null; remove_error?: string | null }>(`/admin/role-rules/${seg(id)}/apply`, send("POST", data)),
    searchUsers: (q: string) => request<{ users: UserSearchResult[] }>(`/admin/users/search${query({ q })}`),
    settings: () => request<SettingsResponse>("/admin/settings"),
    putSetting: (key: string, value: string) =>
      request<SettingPutResult>(`/admin/settings/${seg(key)}`, send("PUT", { value })),
    check: (target: string) => request<CheckResult>(`/admin/checks/${seg(target)}`),
    testStatus: () => request<TestStatus>("/admin/tests/status"),
    sendTest: (target: string) => request<{ message: string }>(`/admin/tests/${seg(target)}`, send("POST")),
    testAlert: () => request<{ message: string }>("/admin/tests/alert", send("POST")),
    simulate: (kind: SimulationKind, member_id: string, target: string) =>
      request<Simulation>(`/admin/simulations/${seg(kind)}`, send("POST", { member_id, target })),
    testPhrase: (content: string) => request<PhraseVerdict>("/automod/test-phrase", send("POST", { content })),
    createSettingChannel: (key: string) =>
      request<CreatedChannel>(`/admin/settings/${seg(key)}/create-channel`, send("POST")),
    streamAlerts: () => request<StreamAlerts>("/admin/stream-alerts"),
    searchTwitch: (q: string) =>
      request<{ results: TwitchChannel[] }>(`/admin/stream-alerts/twitch-search${query({ q })}`),
    addStreamAlert: (data: StreamAlertInput) =>
      request<{ id: number; name: string }>("/admin/stream-alerts", send("POST", data)),
    updateStreamAlert: (id: number, data: StreamAlertUpdate) =>
      request<{ ok: boolean }>(`/admin/stream-alerts/${seg(id)}`, send("PATCH", data)),
    removeStreamAlert: (id: number) => request<{ ok: boolean }>(`/admin/stream-alerts/${seg(id)}`, send("DELETE")),
    putTwitchKeys: (client_id: string, client_secret: string) =>
      request<{ ok: boolean }>("/admin/integrations/twitch", send("PUT", { client_id, client_secret })),
    clearTwitchKeys: () => request<{ ok: boolean }>("/admin/integrations/twitch", send("DELETE")),
    putYoutubeKey: (api_key: string) =>
      request<{ ok: boolean }>("/admin/integrations/youtube", send("PUT", { api_key })),
    clearYoutubeKey: () => request<{ ok: boolean }>("/admin/integrations/youtube", send("DELETE")),
    activeQuests: () => request<{ quests: ActiveQuest[] }>("/admin/quests/active"),
    deployQuests: (count: number) => request<QuestDeployResult>("/admin/quests/deploy", send("POST", { count })),
    questTemplates: () => request<{ templates: QuestTemplate[] }>("/admin/quest-templates"),
    createQuestTemplate: (data: QuestTemplateInput) =>
      request<QuestTemplate>("/admin/quest-templates", send("POST", data)),
    updateQuestTemplate: (id: number, data: QuestTemplateInput) =>
      request<QuestTemplate>(`/admin/quest-templates/${seg(id)}`, send("PUT", data)),
    deleteQuestTemplate: (id: number) => request<void>(`/admin/quest-templates/${seg(id)}`, send("DELETE")),
    createGame: (data: GameInput & { key: string }) =>
      request<{ ok: boolean; key: string; bot_reloaded: boolean }>("/admin/games", send("POST", data)),
    updateGame: (key: string, data: Partial<GameInput>) =>
      request<{ ok: boolean; bot_reloaded: boolean }>(`/admin/games/${seg(key)}`, send("PUT", data)),
    /** Archive côté Discord (commande retirée, forum masqué au rôle) et retire du site. */
    deactivateGame: (key: string) =>
      request<{ ok: boolean; status: GameDiscordStatus | null }>(`/admin/games/${seg(key)}`, send("DELETE")),
    reactivateGame: (key: string) =>
      request<{ ok: boolean; status: GameDiscordStatus | null }>(`/admin/games/${seg(key)}/reactivate`, send("POST")),
    provisionGame: (key: string) => request<GameProvisionResult>(`/admin/games/${seg(key)}/provision`, send("POST")),
    gameForumsPreview: () => request<{ forums: number; details: ForumResyncPreview[] }>("/admin/games/resync-permissions"),
    resyncGameForums: (confirmForums: number) =>
      request<{ ok: boolean; forums: number; failed: ForumResyncFailure[] }>(
        "/admin/games/resync-permissions",
        send("POST", { confirm_forums: confirmForums }),
      ),
    updateGrade: (slug: string, data: GradeInput) => request<Ok>(`/admin/grades/${seg(slug)}`, send("PUT", data)),
    updatePage: (slug: string, data: PageInput) =>
      request<Ok>(`/admin/pages/${seg(slug)}`, send("PUT", data)),
    updateStaffProfile: (userId: Snowflake, data: StaffProfileInput) =>
      request<Ok>(`/admin/staff/${seg(userId)}`, send("PUT", data)),
    channels: () => request<ChannelsOverview>("/admin/channels"),
    createChannel: (data: ChannelInput) =>
      request<{ id: Snowflake; name: string; type: string; parent_id: Snowflake | null }>("/admin/channels", send("POST", data)),
    updateChannel: (id: Snowflake, data: ChannelUpdateInput) =>
      request<{ id: Snowflake; name: string; position: number; parent_id: Snowflake | null }>(
        `/admin/channels/${seg(id)}`,
        send("PATCH", data),
      ),
    /** `confirmName` : nom du salon retapé (comparé exactement, après espaces retirés). */
    deleteChannel: (id: Snowflake, confirmName: string) =>
      request<Ok>(`/admin/channels/${seg(id)}`, send("DELETE", { confirm_name: confirmName })),
    previewChannelTemplate: (id: Snowflake, data: TemplateInput) =>
      request<TemplatePreviewResult>(`/admin/channels/${seg(id)}/template/preview`, send("POST", data)),
    /** Jusqu'à ~40 s côté web-api (écriture salon par salon) ; 409 si l'aperçu n'est plus à jour. */
    applyChannelTemplate: (id: Snowflake, data: TemplateInput & { token: string }) =>
      request<TemplateApplyResult>(`/admin/channels/${seg(id)}/template/apply`, send("POST", data)),
    previewStaffResync: () => request<TemplatePreviewResult>("/admin/channels/staff-resync/preview", send("POST")),
    applyStaffResync: (token: string) =>
      request<TemplateApplyResult>("/admin/channels/staff-resync/apply", send("POST", { token })),
    setGalleryHidden: (id: number, hidden: boolean) =>
      request<{ id: number; hidden: boolean }>(`/admin/gallery/${seg(id)}`, send("PATCH", { hidden })),
    deleteGalleryItem: (id: number) => request<void>(`/admin/gallery/${seg(id)}`, send("DELETE")),
  },
  staff: {
    updateMyProfile: (data: StaffProfileInput) => request<Ok>("/staff/me", send("PUT", data)),
  },
  tickets: {
    open: (typeId: number, answers: string[]) =>
      request<OpenedTicket>("/tickets/open", send("POST", { type_id: typeId, answers })),
    list: (status: "all" | "open" | "closed" = "all", page = 1, limit = 20) =>
      request<TicketList>(`/tickets${query({ status, page, limit })}`),
    messages: (id: number, after?: string) =>
      request<TicketConversation>(`/tickets/${seg(id)}/messages${query({ after })}`),
    close: (id: number) => request<{ ok: boolean }>(`/tickets/${seg(id)}/close`, send("POST")),
    send: (id: number, content: string) =>
      request<{ id: string }>(`/tickets/${seg(id)}/messages`, send("POST", { content })),
    sendImage: async (id: number, file: File, content: string) => {
      const form = new FormData()
      form.append("file", file)
      form.append("content", content)
      const res = await fetch(`${API}/tickets/${seg(id)}/messages/image`, { method: "POST", credentials: "include", body: form })
      if (!res.ok) throw await failure(res)
      return (await res.json()) as { id: string }
    },
  },
  xp: {
    leaderboard: (period: XpPeriod = "all", limit?: number) =>
      request<{ leaderboard: XpEntry[] }>(`/xp/leaderboard${query({ period, limit })}`),
    get: (userId: Snowflake) => request<XpData>(`/xp/${seg(userId)}`),
  },
  notifications: {
    list: () => request<{ notifications: Notification[] }>("/notifications"),
    markRead: (id: number) => request<{ success: boolean }>(`/notifications/${seg(id)}/read`, send("POST")),
    markAllRead: () => request<{ success: boolean }>("/notifications/read-all", send("POST")),
  },
  endorsements: {
    get: (userId: Snowflake) => request<Endorsements>(`/endorsements/${seg(userId)}`),
    endorse: (data: { target_user_id: Snowflake; skill: string }) =>
      request<{ success: boolean }>("/endorsements", send("POST", data)),
    leaderboard: (limit?: number) =>
      request<{ leaderboard: ReputationEntry[] }>(`/endorsements${query({ limit })}`),
  },
  activity: {
    heatmap: (userId: Snowflake, days?: number) =>
      request<{ heatmap: ActivityDay[] }>(`/activity/${seg(userId)}/heatmap${query({ days })}`),
    daily: (userId: Snowflake, days?: number) =>
      request<{ daily: DailyActivity[] }>(`/activity/${seg(userId)}/daily${query({ days })}`),
  },
  quests: {
    list: () => request<{ quests: Quest[] }>("/quests"),
  },
  comments: {
    list: (articleId: number) => request<{ comments: ArticleComment[] }>(`/comments/article/${seg(articleId)}`),
    create: (data: { article_id: number; content: string; parent_id?: number }) =>
      request<ArticleComment>("/comments", send("POST", data)),
    delete: (id: number) => request<void>(`/comments/${seg(id)}`, send("DELETE")),
    vote: (id: number) => request<{ voted: boolean }>(`/comments/${seg(id)}/vote`, send("POST")),
  },
}
