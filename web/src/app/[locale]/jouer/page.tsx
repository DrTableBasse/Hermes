import type { Metadata } from "next"
import { LfgBoardView } from "@/components/lfg/lfg-board"
import { SectionHeading } from "@/components/ui/section-heading"
import { getGames, getLfgBoard } from "@/lib/api/server"

export const metadata: Metadata = {
  title: "Qui joue ce soir ? · SaucisseLand",
  description: "Annonce une partie ou rejoins celle d’un autre Général : aucun ping Discord, tout se passe ici.",
}

export default async function JouerPage() {
  const [board, games] = await Promise.all([getLfgBoard(), getGames()])
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[1440px] px-6 min-[1100px]:px-20">
        <SectionHeading
          as="h1"
          title="Qui joue ce soir ?"
          sub="Annonce une partie ou rejoins celle d’un autre Général. Aucun ping sur Discord : tout se passe ici."
        />
        <div className="mt-12">
          <LfgBoardView initial={board} games={games?.games ?? []} />
        </div>
      </div>
    </main>
  )
}
