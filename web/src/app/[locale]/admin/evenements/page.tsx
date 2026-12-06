import { AdminDenied } from "@/components/admin/admin-denied"
import { EventsAdmin } from "@/components/events/events-admin"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getDiscordChannels } from "@/lib/api/server"

/** Événements : création et suivi (`events.manage`), réglages (`settings.manage`). */
export default async function EventsAdminPage() {
  const gate = await adminGate(["events.manage", "settings.manage"])
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const configure = gate.permissions.includes("settings.manage")
  const found = configure ? await getDiscordChannels(gate.token) : null
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <SectionHeading as="h1" title="Événements" />
      <EventsAdmin
        canCreate={gate.permissions.includes("events.manage")}
        canConfigure={configure}
        channels={Array.isArray(found) ? found : []}
      />
    </div>
  )
}
