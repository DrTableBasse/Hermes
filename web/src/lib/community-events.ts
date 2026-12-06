import type { CommunityEvent, CommunityEventInput } from "@/lib/api/types"

const long = new Intl.DateTimeFormat("fr-FR", {
  weekday: "long",
  day: "numeric",
  month: "long",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Paris",
})

/** « samedi 12 décembre à 21:00 », heure de Paris. */
export const eventDate = (iso: string) => long.format(new Date(iso))

const parts = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/Paris",
})

/** Valeur d'un champ `datetime-local`, en heure de Paris quel que soit le fuseau du navigateur. */
export function parisInput(iso: string): string {
  const p = Object.fromEntries(parts.formatToParts(new Date(iso)).map(x => [x.type, x.value]))
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`
}

export const eventMinutes = (e: Pick<CommunityEvent, "starts_at" | "ends_at">) =>
  Math.round((Date.parse(e.ends_at) - Date.parse(e.starts_at)) / 60_000)

/** Les inscriptions ferment au début. */
export const signupOpen = (e: Pick<CommunityEvent, "status" | "starts_at">, now = Date.now()) =>
  e.status === "scheduled" && Date.parse(e.starts_at) > now

export function placesText(e: Pick<CommunityEvent, "yes_count" | "maybe_count" | "capacity">): string {
  const places = e.capacity ? ` / ${e.capacity}` : ""
  return `Je viens : ${e.yes_count}${places} · Peut-être : ${e.maybe_count}`
}

export type EventForm = {
  title: string
  description: string
  game: string
  start: string
  minutes: string
  capacity: string
}
export const EMPTY_EVENT_FORM: EventForm = { title: "", description: "", game: "", start: "", minutes: "120", capacity: "" }

export const formOf = (e: CommunityEvent): EventForm => ({
  title: e.title,
  description: e.description,
  game: e.game_key ?? "",
  start: parisInput(e.starts_at),
  minutes: String(eventMinutes(e)),
  capacity: e.capacity ? String(e.capacity) : "",
})

export const inputOf = (f: EventForm): CommunityEventInput => ({
  title: f.title.trim(),
  description: f.description.trim(),
  game_key: f.game || null,
  starts_at: f.start,
  minutes: Number(f.minutes),
  capacity: f.capacity ? Number(f.capacity) : null,
})

/** Seuls les champs modifiés partent : un début inchangé n'est pas revérifié. */
export function changedFields(before: CommunityEventInput, after: CommunityEventInput): Partial<CommunityEventInput> {
  return Object.fromEntries(
    Object.entries(after).filter(([key, value]) => before[key as keyof CommunityEventInput] !== value),
  )
}
