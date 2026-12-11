import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { ActiveQuests } from "@/components/admin/active-quests"
import { QuestLibrary } from "@/components/admin/quest-library"
import { SimulationPanel } from "@/components/admin/simulation"
import { AdminTabs, TabPane } from "@/components/admin/tabs"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getActiveQuests, getQuestTemplates } from "@/lib/api/server"

export default async function AdminQuestsPage() {
  const gate = await adminGate("quests.manage")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const [templates, active] = await Promise.all([getQuestTemplates(gate.token), getActiveQuests(gate.token)])

  return (
    <div className="grid gap-8">
      <SectionHeading as="h1" title="Quêtes" sub="Chaque semaine, Hermes tire des quêtes dans la bibliothèque (deux par condition au plus)." />
      <AdminTabs
        tabs={[
          { id: "encours", label: "En cours" },
          { id: "bibliotheque", label: "Bibliothèque" },
          { id: "simuler", label: "Simuler" },
        ]}
      >
        <TabPane id="encours">
          <ActiveQuests quests={active} />
        </TabPane>
        <TabPane id="bibliotheque">
          {templates ? (
            <QuestLibrary templates={templates} />
          ) : (
            <AdminNote tone="error">Bibliothèque de quêtes illisible pour l’instant.</AdminNote>
          )}
        </TabPane>
        <TabPane id="simuler">
          {active?.length ? (
            <SimulationPanel kind="quest" label="Quête en cours" targets={active.map(a => ({ value: String(a.id), label: a.title }))} />
          ) : (
            <AdminNote>Aucune quête en cours à simuler.</AdminNote>
          )}
        </TabPane>
      </AdminTabs>
    </div>
  )
}
