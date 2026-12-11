import Link from "next/link"
import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { TicketTypesEditor } from "@/components/admin/ticket-types-editor"
import { CheckButton } from "@/components/admin/check-button"
import { TestButton } from "@/components/admin/test-button"
import { FlatSection } from "@/components/admin/setting-row"
import { SimulationPanel } from "@/components/admin/simulation"
import { AdminTabs, TabPane } from "@/components/admin/tabs"
import { RankPagination } from "@/components/members/rank-pagination"
import { Chip } from "@/components/ui/chip"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { seg } from "@/lib/api/query"
import { getAdminTicketTypes, getTickets } from "@/lib/api/server"
import type { TicketStatus } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { formatDate, formatNumber } from "@/lib/format"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import { firstParam, parsePage } from "@/lib/members"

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

const href = (status: Filter, page: number) => `/admin/tickets?status=${status}&page=${page}`
const TH = "px-4 py-3 font-semibold"

/** Historique global des tickets (`GET /tickets`, droit `tickets.manage`) et transcriptions. */
export default async function AdminTicketsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const gate = await adminGate("tickets.manage")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const sp = await searchParams
  const status: Filter = FILTERS.find(f => f.key === firstParam(sp.status))?.key ?? "all"
  const page = parsePage(firstParam(sp.page))
  const [data, ticketTypes] = await Promise.all([
    getTickets(gate.token, status, page, LIMIT),
    getAdminTicketTypes(gate.token),
  ])

  return (
    <div className="grid gap-6">
      <SectionHeading
        as="h1"
        title="Tickets"
        sub={data ? `${formatNumber(data.total)} ticket${data.total > 1 ? "s" : ""}` : undefined}
      />
      <AdminTabs
        tabs={[
          { id: "historique", label: "Historique" },
          { id: "types", label: "Types" },
          { id: "simuler", label: "Simuler" },
        ]}
      >
      <TabPane id="historique">
      <nav aria-label="Filtrer par statut" className="flex gap-2">
        {FILTERS.map(f => (
          <Link
            key={f.key}
            href={href(f.key, 1)}
            prefetch={false}
            aria-current={status === f.key ? "page" : undefined}
            className={cn(
              "rounded-full border px-4 py-1.5 text-sm font-semibold",
              status === f.key ? "border-violet bg-violet/10 text-violet" : "border-line text-muted hover:border-violet/40 hover:text-fg",
            )}
          >
            {f.label}
          </Link>
        ))}
      </nav>
      {!data ? (
        <AdminNote tone="error">L’historique des tickets est injoignable pour l’instant. {CRASH_MESSAGE}</AdminNote>
      ) : data.tickets.length === 0 ? (
        <AdminNote>Aucun ticket trouvé.</AdminNote>
      ) : (
        <div className="overflow-x-auto rounded-[20px] border border-line bg-[rgb(19_22_42/0.92)]">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Tickets</caption>
            <thead className="text-muted">
              <tr className="border-b border-line">
                <th scope="col" className={TH}>N°</th>
                <th scope="col" className={TH}>Membre</th>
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
                  <td className="px-4 py-3 font-medium">{t.username}</td>
                  <td className="max-w-[260px] truncate px-4 py-3 text-muted">{t.subject || "—"}</td>
                  <td className="px-4 py-3">
                    <Chip color={STATUS[t.status]?.color}>{STATUS[t.status]?.label ?? t.status}</Chip>
                    {t.awaiting === "staff" && (
                      <span className="ml-2">
                        <Chip color="var(--color-orange)">À traiter</Chip>
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-muted">{t.created_at ? formatDate(t.created_at) : "—"}</td>
                  <td className="px-4 py-3 text-muted">{t.closed_at ? formatDate(t.closed_at) : "—"}</td>
                  <td className="px-4 py-3">
                    {t.has_transcript ? (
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
      {data && (
        <RankPagination
          page={data.page}
          totalPages={Math.ceil(data.total / data.limit)}
          hrefFor={p => href(status, p)}
          label="Pagination des tickets"
        />
      )}
      </TabPane>
      <TabPane id="types">
      <FlatSection aria-labelledby="ticket-types" className="grid gap-4">
        <h2 id="ticket-types" className="m-0 text-xl font-semibold">
          Types de tickets
        </h2>
        <p className="m-0 text-sm text-muted">
          Ces types alimentent la liste déroulante du panneau Discord et le formulaire du site. Un type désactivé
          disparaît des deux sans être supprimé.
        </p>
        <CheckButton target="tickets:panel" name="Salon du panneau de tickets" />
        <TestButton target="ticket_panel" name="Panneau de tickets" />
        <TicketTypesEditor types={ticketTypes ? ticketTypes.types : null} />
      </FlatSection>
      </TabPane>
      <TabPane id="simuler">
        <SimulationPanel kind="ticket" />
      </TabPane>
      </AdminTabs>
    </div>
  )
}
