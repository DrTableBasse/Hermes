import type { CommunityEvent } from "@/lib/api/types"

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
