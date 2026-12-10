import type { Metadata } from "next"
import Link from "next/link"
import { NewTicketForm } from "@/components/tickets/new-ticket-form"
import { RankPagination } from "@/components/members/rank-pagination"
import { Chip } from "@/components/ui/chip"
import { SectionHeading } from "@/components/ui/section-heading"
import { getMyTickets, getSessionUser, getTicketTypes, getTickets } from "@/lib/api/server"
import { seg } from "@/lib/api/query"
import type { TicketStatus } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { formatDate, formatNumber } from "@/lib/format"
import { firstParam, parsePage } from "@/lib/members"
import { sessionToken } from "@/lib/session"
import { CRASH_MESSAGE } from "@/lib/crash-message"

export const metadata: Metadata = {
  title: "Tickets · SaucisseLand",
}

const LIMIT = 20
const FILTERS = [
  { key: "all", label: "Tous" },
  { key: "open", label: "Ouverts" },
  { key: "closed", label: "Fermés" },
] as const
type Filter = (typeof FILTERS)[number]["key"]

const STATUS: Record<TicketStatus, { label: string; color: string }> = {
  open: { label: "Ouvert", color: "var(--color-green)" },
  closed: { label: "Fermé", color: "var(--color-muted)" },
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-10 mb-0 rounded-2xl border border-line bg-[rgb(19_22_42/0.6)] px-6 py-5 text-muted" role="status">
      {children}
    </p>
  )
}

type Scope = "mine" | "all"

const href = (scope: Scope, status: Filter, page: number) =>
  `/tickets?${scope === "all" ? "scope=all&" : ""}status=${status}&page=${page}`

const TH = "px-4 py-3 font-semibold"

/**
 * Historique des tickets du membre connecté (`/tickets/mine`). Un administrateur peut en plus afficher
 * l'historique global (`?scope=all`, `GET /tickets`), en attendant sa place dans l'espace admin.
 */
export default async function TicketsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const sp = await searchParams
  const status: Filter = FILTERS.find(f => f.key === firstParam(sp.status))?.key ?? "all"
  const page = parsePage(firstParam(sp.page))

  const token = await sessionToken()
  const me = token ? await getSessionUser(token) : null
  // Le périmètre global n'existe que pour un administrateur : pour les autres, `scope=all` est ignoré.
  const scope: Scope = me?.is_admin && firstParam(sp.scope) === "all" ? "all" : "mine"
  const data =
    token && me
      ? scope === "all"
        ? await getTickets(token, status, page, LIMIT)
        : await getMyTickets(token, status, page, LIMIT)
      : null

  // Ouvrir un ticket : seulement pour ses propres tickets (pas dans la vue globale d'administration).
  const types = token && me && scope === "mine" ? await getTicketTypes(token) : undefined

  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[1100px] px-6">
        <SectionHeading
          as="h1"
          title={scope === "all" ? "Tous les tickets" : "Mes tickets"}
          sub={data ? `${formatNumber(data.total)} ticket${data.total > 1 ? "s" : ""}` : undefined}
        />
        {me && scope === "mine" && (
          <section aria-labelledby="open-ticket" className="mt-8 rounded-[20px] border border-line bg-[rgb(19_22_42/0.92)] p-6">
            <h2 id="open-ticket" className="m-0 mb-4 text-lg font-semibold">
              Ouvrir un ticket
            </h2>
            {types ? (
              <NewTicketForm types={types.types} />
            ) : (
              <p className="m-0 text-sm text-muted" role="status">
                Les types de tickets sont injoignables pour l’instant. {CRASH_MESSAGE}
              </p>
            )}
          </section>
        )}
        {!me ? (
          <Note>Ton espace est injoignable pour l’instant. {CRASH_MESSAGE}</Note>
        ) : !data ? (
          <Note>L’historique est injoignable pour l’instant. {CRASH_MESSAGE}</Note>
        ) : (
          <>
            {me.is_admin && (
              <p className="mt-6 mb-0 text-sm">
                <Link
                  href={href(scope === "all" ? "mine" : "all", "all", 1)}
                  prefetch={false}
                  className="font-semibold text-cyan hover:underline"
                >
                  {scope === "all" ? "Voir mes tickets" : "Voir tous les tickets (administration)"}
                </Link>
              </p>
            )}
            <nav aria-label="Filtrer par statut" className="mt-8 flex gap-2">
              {FILTERS.map(f => (
                <Link
                  key={f.key}
                  href={href(scope, f.key, 1)}
                  prefetch={false}
                  aria-current={status === f.key ? "page" : undefined}
                  className={cn(
                    "rounded-full border px-4 py-1.5 text-sm font-semibold",
                    status === f.key
                      ? "border-violet bg-violet/10 text-violet"
                      : "border-line text-muted hover:border-violet/40 hover:text-fg",
                  )}
                >
                  {f.label}
                </Link>
              ))}
            </nav>
            {data.tickets.length === 0 ? (
              <Note>{scope === "all" ? "Aucun ticket trouvé." : "Tu n’as ouvert aucun ticket."}</Note>
            ) : (
              <div className="mt-6 overflow-x-auto rounded-[20px] border border-line bg-[rgb(19_22_42/0.92)]">
                <table className="w-full text-left text-sm">
                  <caption className="sr-only">Tickets</caption>
                  <thead className="text-muted">
                    <tr className="border-b border-line">
                      <th scope="col" className={TH}>N°</th>
                      {scope === "all" && <th scope="col" className={TH}>Membre</th>}
                      <th scope="col" className={TH}>Sujet</th>
                      <th scope="col" className={TH}>Statut</th>
                      <th scope="col" className={TH}>Ouvert le</th>
                      <th scope="col" className={TH}>Fermé le</th>
                      <th scope="col" className={TH}>Transcription</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.tickets.map(t => (
                      <tr key={t.id} className="border-b border-line/60 last:border-b-0">
                        <td className="px-4 py-3 font-mono">
                          <Link href={`/tickets/${t.id}`} prefetch={false} className="text-cyan hover:underline">
                            #{String(t.ticket_number).padStart(4, "0")}
                          </Link>
                        </td>
                        {scope === "all" && <td className="px-4 py-3 font-medium">{t.username}</td>}
                        <td className="max-w-[260px] truncate px-4 py-3 text-muted">{t.subject || "—"}</td>
                        <td className="px-4 py-3">
                          <Chip color={STATUS[t.status]?.color}>{STATUS[t.status]?.label ?? t.status}</Chip>
                          {t.status === "open" && (t.unread || t.awaiting) && (
                            <span className="ml-2">
                              {t.unread ? (
                                <Chip color="var(--color-cyan)">Nouvelle réponse</Chip>
                              ) : t.awaiting === "member" ? (
                                <Chip color="var(--color-orange)">À toi de répondre</Chip>
                              ) : (
                                <Chip color="var(--color-muted)">En attente du staff</Chip>
                              )}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-muted">{t.created_at ? formatDate(t.created_at) : "—"}</td>
                        <td className="px-4 py-3 text-muted">{t.closed_at ? formatDate(t.closed_at) : "—"}</td>
                        <td className="px-4 py-3">
                          {t.has_transcript ? (
                            // Document HTML complet servi par web-api : ouvert tel quel dans un nouvel onglet.
                            <a
                              href={`/api/proxy/tickets/${seg(t.id)}/transcript`}
                              target="_blank"
                              rel="noopener noreferrer"
                              aria-label={`Transcription du ticket ${t.ticket_number} (nouvel onglet)`}
                              className="font-semibold text-cyan hover:underline"
                            >
                              Voir
                            </a>
                          ) : (
                            <span className="text-muted">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <RankPagination
              page={data.page}
              totalPages={Math.ceil(data.total / data.limit)}
              hrefFor={p => href(scope, status, p)}
            />
          </>
        )}
      </div>
    </main>
  )
}
