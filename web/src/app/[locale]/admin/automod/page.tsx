import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { AutomodPanel } from "@/components/admin/automod-panel"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getAutomodCases, getAutomodConfig, getAutomodLogs, getDiscordChannels, getDiscordRoles } from "@/lib/api/server"

/** Automod : réglages, cas ouverts, audit du rôle de mute et journal (`/automod/*`, droit `moderation.view`). */
export default async function AdminAutomodPage() {
  const gate = await adminGate("moderation.view")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const [config, cases, logs, roles, channels] = await Promise.all([
    getAutomodConfig(gate.token),
    getAutomodCases(gate.token),
    getAutomodLogs(gate.token),
    getDiscordRoles(gate.token),
    getDiscordChannels(gate.token),
  ])

  return (
    <div className="grid gap-6">
      <SectionHeading
        as="h1"
        title="Automod"
        sub="Suppression automatique des infractions ; au seuil, mute et ticket pour que le staff décide."
      />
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
        <AdminNote tone="error">Les réglages de l’automod sont injoignables pour l’instant.</AdminNote>
      )}
    </div>
  )
}
