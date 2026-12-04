import type { Metadata } from "next"
import { ShopView } from "@/components/shop/shop-view"
import { Panel } from "@/components/ui/panel"
import { SectionHeading } from "@/components/ui/section-heading"
import { getShop, getVoiceRental } from "@/lib/api/server"
import { sessionToken } from "@/lib/session"

export const metadata: Metadata = { title: "Boutique · SaucisseLand" }

export default async function ShopPage() {
  const token = await sessionToken()
  const data = token ? await getShop(token) : null
  const rental = token ? await getVoiceRental(token) : null
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[1100px] px-6">
        <SectionHeading as="h1" title="Boutique" sub="Dépense tes WafiPièces. Elles ne s’achètent pas et ne valent rien hors d’ici." />
        {data ? (
          <ShopView data={data} rental={rental} />
        ) : (
          <Panel className="mt-8 text-center text-muted" role="status">
            {token ? "Boutique indisponible pour l’instant." : "Connecte-toi avec Discord pour voir la boutique."}
          </Panel>
        )}
      </div>
    </main>
  )
}
