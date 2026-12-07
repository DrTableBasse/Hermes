import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { StreamersAdmin } from "@/components/admin/streamers-admin"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getDiscordChannels, getDiscordRoles, getStreamAlerts } from "@/lib/api/server"

/** Streamers Twitch et YouTube : fiches d'annonce (salon, rôle, message, pause), droit `streamers.manage`. */
export default async function StreamersAdminPage() {
  const gate = await adminGate("streamers.manage")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  const [streams, channelList, roleList] = await Promise.all([
    getStreamAlerts(gate.token),
    getDiscordChannels(gate.token),
    getDiscordRoles(gate.token),
  ])
  const channels = Array.isArray(channelList) ? channelList : null
  const roles = Array.isArray(roleList) ? roleList : null

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <SectionHeading
        as="h1"
        title="Streamers"
        sub="Une fiche par streamer : salon, rôle mentionné et message de l’annonce, avec l’aperçu du live en dessous."
      />
      {!streams ? (
        <AdminNote tone="error">Streamers illisibles pour l’instant : Hermes ne répond pas. Réessaie dans un moment.</AdminNote>
      ) : (
        <>
          {(!channels || !roles) && (
            <AdminNote tone="error">
              Hermes ne répond pas : les listes de salons et de rôles sont indisponibles. Les identifiants restent
              modifiables à la main.
            </AdminNote>
          )}
          <StreamersAdmin initial={streams} channels={channels} roles={roles} />
        </>
      )}
    </div>
  )
}
