import type { Metadata } from "next"
import Link from "next/link"
import { PushSettings } from "@/components/account/push-settings"
import { SectionHeading } from "@/components/ui/section-heading"
import { getGames } from "@/lib/api/server"

export const metadata: Metadata = {
  title: "Notifications · SaucisseLand",
  robots: { index: false, follow: false },
}

export default async function NotificationsPage() {
  const games = await getGames()
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto grid max-w-[880px] grid-cols-[minmax(0,1fr)] gap-8 px-6">
        <SectionHeading
          as="h1"
          title="Notifications"
          sub="Choisis ce que tu reçois sur cet appareil. Rien ne part sans ton accord, et aucun ping n’est envoyé sur Discord."
        />
        <PushSettings games={games && !games.stale ? games.games : []} />
        <p className="m-0 text-sm text-muted">
          <Link href="/profil" className="text-msg underline">
            Retour au profil
          </Link>
        </p>
      </div>
    </main>
  )
}
