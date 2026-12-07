import { AdminDenied } from "@/components/admin/admin-denied"
import { SiteJournal } from "@/components/admin/site-journal"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"

/** Journal du site : ce qui a été fait depuis le site (droit `journal.view`) ; requêtes réservées aux administrateurs. */
export default async function SiteJournalPage() {
  const gate = await adminGate("journal.view")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <SectionHeading
        as="h1"
        title="Journal du site"
        sub="Qui a fait quoi depuis le site, avec les valeurs avant et après. Les requêtes brutes sont réservées aux administrateurs."
      />
      <SiteJournal isAdmin={gate.isAdmin} />
    </div>
  )
}
