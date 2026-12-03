import type { Metadata } from "next"
import Link from "next/link"
import { notFound } from "next/navigation"
import { TicketConversation } from "@/components/tickets/ticket-conversation"
import { sessionToken } from "@/lib/session"

export const metadata: Metadata = {
  title: "Ticket · SaucisseLand",
}

/** Discussion d'un ticket : le propriétaire ou le staff (`tickets.manage`) ; web-api tranche les droits. */
export default async function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  if (!/^[1-9]\d{0,9}$/.test(id)) notFound()
  const token = await sessionToken()

  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[800px] px-6">
        <p className="mt-0 mb-6 text-sm">
          <Link href="/tickets" className="font-semibold text-cyan hover:underline">
            ← Mes tickets
          </Link>
        </p>
        {token ? (
          <TicketConversation ticketId={Number(id)} />
        ) : (
          <p className="m-0 rounded-2xl border border-line bg-[rgb(19_22_42/0.6)] px-6 py-5 text-muted" role="status">
            Connecte-toi avec Discord pour voir ce ticket.
          </p>
        )}
      </div>
    </main>
  )
}
