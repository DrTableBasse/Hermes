import type { Metadata } from "next"
import Link from "next/link"
import { notFound } from "next/navigation"
import { OrganizerActions } from "@/components/events/member-events"
import { SignupButtons } from "@/components/events/signup-buttons"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { SectionHeading } from "@/components/ui/section-heading"
import { getCommunityEvent } from "@/lib/api/server"
import { eventDate, eventMinutes, placesText, signupOpen } from "@/lib/community-events"
import { formatVoice } from "@/lib/format"
import { sessionToken } from "@/lib/session"

export const metadata: Metadata = { title: "Événement · SaucisseLand" }

export default async function EventPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  if (!/^[1-9]\d{0,8}$/.test(id)) notFound()
  const token = (await sessionToken()) ?? undefined
  const event = await getCommunityEvent(Number(id), token)
  const names = (answer: "yes" | "maybe") => event?.signups.filter(s => s.answer === answer).map(s => s.name) ?? []

  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto grid max-w-[800px] grid-cols-[minmax(0,1fr)] gap-6 px-6 break-words">
        <p className="m-0 text-sm">
          <Link href="/evenements" className="font-semibold text-cyan hover:underline">← Tous les événements</Link>
        </p>
        {!event ? (
          <Panel className="text-muted" role="status">Événement introuvable ou indisponible.</Panel>
        ) : (
          <>
            <SectionHeading
              as="h1"
              title={event.title}
              sub={`${eventDate(event.starts_at)} (heure de Paris) · ${formatVoice(eventMinutes(event) * 60)}`}
            />
            <Panel className="grid gap-4">
              {event.status === "cancelled" && <p className="m-0 font-semibold text-orange">Cet événement est annulé.</p>}
              {event.description && <p className="m-0 whitespace-pre-wrap">{event.description}</p>}
              <p className="m-0 text-sm text-muted">
                {event.game_name ? `${event.game_name} · ` : ""}Organisé par {event.organizer_name ?? "le serveur"}
              </p>
              <p className="m-0">{placesText(event)}</p>
              {signupOpen(event) && <SignupButtons id={event.id} title={event.title} answer={event.my_answer} signedIn={Boolean(token)} />}
              {event.voice_url && token && (
                <div><Button href={event.voice_url} variant="discord">Rejoindre le salon vocal</Button></div>
              )}
              {event.can_manage ? (
                <p className="m-0 text-sm">
                  <Link href="/admin/evenements" className="text-cyan underline">Modifier ou annuler</Link>
                </p>
              ) : (
                event.can_edit && event.status === "scheduled" && <OrganizerActions event={event} />
              )}
            </Panel>

            {event.report && (
              <Panel className="grid gap-2">
                <h2 className="m-0 text-xl font-semibold">Compte rendu</h2>
                <p className="m-0">{event.report.attended_count} {event.report.attended_count < 2 ? "venu" : "venus"} (10 min au moins)</p>
                {event.report.attendees.length > 0 && <p className="m-0 text-sm text-muted">{event.report.attendees.join(", ")}</p>}
                <p className="m-0">Inscrits « Je viens » venus : {event.report.yes_attended} sur {event.report.yes_total}</p>
                <p className="m-0">Pic : {event.report.peak} en même temps</p>
                <p className="m-0">Durée réelle : {formatVoice(event.report.duration_seconds)}</p>
              </Panel>
            )}

            {event.signups.length > 0 && (
              <Panel className="grid gap-2">
                <h2 className="m-0 text-xl font-semibold">Inscrits</h2>
                {names("yes").length > 0 && <p className="m-0"><b>Je viens :</b> {names("yes").join(", ")}</p>}
                {names("maybe").length > 0 && <p className="m-0"><b>Peut-être :</b> {names("maybe").join(", ")}</p>}
              </Panel>
            )}
          </>
        )}
      </div>
    </main>
  )
}
