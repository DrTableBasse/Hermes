import { AdminDenied } from "@/components/admin/admin-denied"
import { SimulationPanel } from "@/components/admin/simulation"
import { AdminTabs, TabPane } from "@/components/admin/tabs"
import { AdChannelsAdmin } from "@/components/shop/ad-channels-admin"
import { ShopAdmin } from "@/components/shop/shop-admin"
import { VoiceRoomAdmin } from "@/components/shop/voice-room-admin"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getDiscordRoles } from "@/lib/api/server"

/** Catalogue et pièces (`settings.manage`) ; salons loués, dont les journaux (`moderation.view`). */
export default async function AdminShopPage() {
  const gate = await adminGate(["settings.manage", "moderation.view"])
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  // Sans droit de lire les rôles (ou API muette) : seuls titres et protège-séries restent créables.
  const manage = gate.permissions.includes("settings.manage")
  const found = manage ? await getDiscordRoles(gate.token) : null
  const roles = Array.isArray(found) ? found : []
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <SectionHeading as="h1" title="Boutique" />
      <AdminTabs
        tabs={[
          ...(manage
            ? [
                { id: "articles", label: "Articles" },
                { id: "pieces", label: "Pièces" },
                { id: "publicites", label: "Publicités" },
                { id: "simuler", label: "Simuler" },
              ]
            : []),
          { id: "vocaux", label: "Salons vocaux" },
        ]}
      >
        {manage && <ShopAdmin roles={roles.map(r => ({ id: String(r.id), name: r.name }))} />}
        {manage && (
          <TabPane id="publicites">
            <AdChannelsAdmin />
          </TabPane>
        )}
        {manage && (
          <TabPane id="simuler">
            <SimulationPanel kind="purchase" title="Simuler un achat" />
            <SimulationPanel kind="ad" title="Simuler une publicité" />
          </TabPane>
        )}
        <TabPane id="vocaux">
          <VoiceRoomAdmin canManage={manage} canRead={gate.permissions.includes("moderation.view")} />
        </TabPane>
      </AdminTabs>
    </div>
  )
}
