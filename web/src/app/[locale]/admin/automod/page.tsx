import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { AutomodPanel } from "@/components/admin/automod-panel"
import { ModerationSuitePanel } from "@/components/admin/moderation-suite-panel"
import { SimulationPanel } from "@/components/admin/simulation"
import { AdminTabs, TabPane } from "@/components/admin/tabs"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import { getAutomodCases, getAutomodConfig, getAutomodLogs, getDiscordChannels, getDiscordRoles, getMemberChecks, getModerationAppeals, getModerationReport } from "@/lib/api/server"

/** Automod : réglages, cas ouverts, audit du rôle de mute et journal (`/automod/*`, droit `moderation.view`). */
export default async function AdminAutomodPage() {
  const gate = await adminGate("moderation.view")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const [config, cases, logs, roles, channels, report, appeals, checks] = await Promise.all([
    getAutomodConfig(gate.token),
    getAutomodCases(gate.token),
    getAutomodLogs(gate.token),
    getDiscordRoles(gate.token),
    getDiscordChannels(gate.token),
    getModerationReport(gate.token),
    getModerationAppeals(gate.token),
    getMemberChecks(gate.token),
  ])

  const toDecide = (cases?.cases.length ?? 0) + (appeals?.appeals.length ?? 0) + (checks?.checks.length ?? 0)

  return (
    <div className="grid gap-6">
      <SectionHeading
        as="h1"
        title="Automod"
        sub="Suppression automatique des infractions ; au seuil, mute et ticket pour que le staff décide. Les cas à trancher, le journal et le rapport ont leur onglet."
      />
      <AdminTabs
        tabs={[
          { id: "reglages", label: "Réglages" },
          { id: "cas", label: "Cas ouverts", count: toDecide },
          { id: "journal", label: "Journal" },
          { id: "rapport", label: "Rapport de la semaine" },
          { id: "simuler", label: "Simuler" },
        ]}
      >
      {config ? (
        <AutomodPanel
          config={config}
          cases={cases?.cases ?? []}
          logs={logs?.logs ?? []}
          roles={Array.isArray(roles) ? roles : []}
          channels={Array.isArray(channels) ? channels : []}
          canEdit={gate.permissions.includes("settings.manage")}
          canAct={gate.permissions.includes("moderation.act")}
        />
      ) : (
        <AdminNote tone="error">Les réglages de l’automod sont injoignables pour l’instant. {CRASH_MESSAGE}</AdminNote>
      )}
      <ModerationSuitePanel
        report={report}
        appeals={appeals?.appeals ?? []}
        checks={checks?.checks ?? []}
        canAct={gate.permissions.includes("moderation.act")}
      />
      <TabPane id="simuler">
        <SimulationPanel kind="automod" />
      </TabPane>
      </AdminTabs>
    </div>
  )
}
