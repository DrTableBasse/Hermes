import { AdminDenied } from "@/components/admin/admin-denied"
import { ShopAdmin } from "@/components/shop/shop-admin"
import { VoiceRoomAdmin } from "@/components/shop/voice-room-admin"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getDiscordRoles } from "@/lib/api/server"

/** Catalogue de la boutique et pièces des membres (droit `settings.manage`). */
export default async function AdminShopPage() {
  const gate = await adminGate("settings.manage")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  // Sans droit de lire les rôles (ou API muette) : seuls titres et protège-séries restent créables.
  const found = await getDiscordRoles(gate.token)
  const roles = Array.isArray(found) ? found : []
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <SectionHeading as="h1" title="Boutique" />
      <ShopAdmin roles={roles.map(r => ({ id: String(r.id), name: r.name }))} />
      <VoiceRoomAdmin />
    </div>
  )
}
