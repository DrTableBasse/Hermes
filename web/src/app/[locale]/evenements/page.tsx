import type { Metadata } from "next"
import Link from "next/link"
import { ProposeEvent } from "@/components/events/member-events"
import { SignupButtons } from "@/components/events/signup-buttons"
import { Panel } from "@/components/ui/panel"
import { SectionHeading } from "@/components/ui/section-heading"
import { getCommunityEvents } from "@/lib/api/server"
import type { CommunityEvent } from "@/lib/api/types"
import { eventDate, eventMinutes, placesText, signupOpen } from "@/lib/community-events"
import { formatVoice } from "@/lib/format"
import { sessionToken } from "@/lib/session"

export const metadata: Metadata = { title: "Événements · SaucisseLand" }

function Card({ event, signedIn }: { event: CommunityEvent; signedIn: boolean }) {
  return (
    <Panel as="li" className="grid min-w-0 gap-3 break-words">
      <h3 className="m-0 text-xl font-semibold">
        <Link href={`/evenements/${event.id}`} className="hover:underline">{event.title}</Link>
      </h3>
      <p className="m-0 text-sm text-muted">
        {eventDate(event.starts_at)} (heure de Paris) · {formatVoice(eventMinutes(event) * 60)}
        {event.game_name ? ` · ${event.game_name}` : ""}
        {event.status === "cancelled" ? " · annulé" : ""}
      </p>
      <p className="m-0 text-sm">{placesText(event)}</p>
      {signupOpen(event) && <SignupButtons id={event.id} title={event.title} answer={event.my_answer} signedIn={signedIn} />}
    </Panel>
  )
}

export default async function EventsPage() {
  const token = (await sessionToken()) ?? undefined
  const data = await getCommunityEvents(token)
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto grid max-w-[900px] grid-cols-[minmax(0,1fr)] gap-8 px-6">
        <SectionHeading as="h1" title="Événements" sub="Les soirées du serveur, organisées par le staff et par les membres. Inscris-toi pour être prévenu." />
        {token && <ProposeEvent />}
        {!data ? (
          <Panel className="text-center text-muted" role="status">Événements indisponibles pour l’instant.</Panel>
        ) : (
          <>
            <section aria-labelledby="upcoming">
              <h2 id="upcoming" className="text-2xl font-semibold">À venir</h2>
              {data.upcoming.length === 0 && <p className="text-muted">Rien de prévu pour l’instant.</p>}
              <ul className="m-0 grid list-none gap-4 p-0">
                {data.upcoming.map(e => <Card key={e.id} event={e} signedIn={Boolean(token)} />)}
              </ul>
            </section>
            {data.past.length > 0 && (
              <section aria-labelledby="past">
                <h2 id="past" className="text-2xl font-semibold">Passés</h2>
                <ul className="m-0 grid list-none gap-4 p-0">
                  {data.past.map(e => <Card key={e.id} event={e} signedIn={Boolean(token)} />)}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </main>
  )
}
