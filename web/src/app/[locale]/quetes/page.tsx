import type { Metadata } from "next"
import { QuestCard } from "@/components/account/quest-card"
import { SectionHeading } from "@/components/ui/section-heading"
import { getSessionUser, getWeeklyQuests } from "@/lib/api/server"
import { sortQuests } from "@/lib/quest-reward"
import { sessionToken } from "@/lib/session"
import { CRASH_MESSAGE } from "@/lib/crash-message"

export const metadata: Metadata = {
  title: "Quêtes · SaucisseLand",
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-10 mb-0 rounded-2xl border border-line bg-[rgb(19_22_42/0.6)] px-6 py-5 text-muted" role="status">
      {children}
    </p>
  )
}

/** Quêtes du jour et de la semaine du membre connecté. `src/proxy.ts` renvoie déjà à l'accueil sans session. */
export default async function QuestsPage() {
  const token = await sessionToken()
  const me = token ? await getSessionUser(token) : null
  const quests = token && me ? await getWeeklyQuests(token) : null

  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[760px] px-6">
        <SectionHeading as="h1" title="Quêtes" sub="Celles du jour changent à minuit, celles de la semaine le lundi. XP et pièces sont ajoutées toutes seules." />
        {quests === null ? (
          <Note>Tes quêtes sont injoignables pour l’instant. {CRASH_MESSAGE}</Note>
        ) : quests.length === 0 ? (
          <Note>Aucune quête active. Repos, soldat.</Note>
        ) : (
          (["daily", "weekly"] as const).map(period => {
            const group = sortQuests(quests).filter(q => (q.period ?? "weekly") === period)
            if (group.length === 0) return null
            return (
              <section key={period} className="mt-10">
                <h2 className="m-0 mb-4 font-display text-xl font-bold">
                  {period === "daily" ? "Du jour" : "De la semaine"}
                </h2>
                <ul className="m-0 grid list-none gap-4 p-0">
                  {group.map(q => (
                    <QuestCard key={q.id} quest={q} />
                  ))}
                </ul>
              </section>
            )
          })
        )}
      </div>
    </main>
  )
}
