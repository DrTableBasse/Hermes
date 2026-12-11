import Link from "next/link"
import { AdminDenied, AdminNote } from "@/components/admin/admin-denied"
import { FlatSection } from "@/components/admin/setting-row"
import { allowedFamilies } from "@/lib/admin-sections"
import { KEY_SETTINGS, settingState } from "@/components/admin/key-settings"
import { Chip } from "@/components/ui/chip"
import { Panel } from "@/components/ui/panel"
import { SectionHeading } from "@/components/ui/section-heading"
import { adminGate } from "@/lib/admin-gate"
import { getAdminSettings, getAdminStats } from "@/lib/api/server"
import { formatNumber } from "@/lib/format"

const SECTION_HINTS: Record<string, string> = {
  "/admin/reglages": "Salons, rôles, lien d’invitation : tout ce que Hermes lit au démarrage.",
  "/admin/moderation": "Avertir, exclure, bannir ; sanctions et journal des actions.",
  "/admin/automod": "Détections automatiques, seuils, mots bloqués, cas à trancher.",
  "/admin/commandes": "Activer ou couper une commande slash.",
  "/admin/quetes": "Bibliothèque de quêtes et quêtes en cours.",
  "/admin/tickets": "Historique de tous les tickets et transcriptions.",
  "/admin/galerie": "Masquer ou supprimer une image, un clip.",
  "/admin/etat-major": "Phrase et jeux des cartes du staff.",
  "/admin/jeux": "Jeux de la communauté : ordre, couleur, visuel, rôle.",
  "/admin/contenus": "Règlement, mentions légales, grades.",
  "/admin/analytique": "Sanctions, niveaux, quêtes et XP en un coup d’œil.",
  "/admin/boutique": "Articles, pièces, publicités et salons vocaux loués.",
  "/admin/evenements": "Événements à venir, comptes rendus et réglages.",
  "/admin/streamers": "Annonces des lives Twitch et des vidéos YouTube.",
  "/admin/roles": "Créer, modifier et attribuer les rôles Discord.",
  "/admin/regles": "Rôles donnés automatiquement selon une condition.",
  "/admin/salons": "Arborescence des salons et modèles d’accès.",
  "/admin/permissions": "Permissions Discord des rôles et commandes d’Hermes.",
  "/admin/acces": "Droits d’administration du site, rôle par rôle.",
  "/admin/journal": "Qui a fait quoi depuis le site et sur Discord.",
}

export default async function AdminHome() {
  const gate = await adminGate("admin.view")
  if (gate.kind !== "ok") return <AdminDenied gate={gate} />
  // Les réglages exigent `settings.manage` : sans ce droit, le bloc n'est pas affiché (ni lu).
  const showSettings = gate.permissions.includes("settings.manage")
  const [stats, settings] = await Promise.all([
    getAdminStats(gate.token),
    showSettings ? getAdminSettings(gate.token) : null,
  ])
  const items = settings?.groups.flatMap(g => g.items) ?? []

  return (
    <div className="grid gap-10">
      <SectionHeading as="h1" title="Administration" sub="Réglages du serveur et du site, modération, contenus." />

      {stats ? (
        <dl className="m-0 grid grid-cols-2 gap-4 md:grid-cols-4">
          {[
            ["Membres", stats.members],
            ["Messages", stats.total_messages],
            ["Sanctions", stats.total_warns],
            ["Articles", stats.total_articles],
          ].map(([label, value]) => (
            <Panel key={label} className="grid gap-1 p-5">
              <dt className="text-sm text-muted">{label}</dt>
              <dd className="m-0 font-display text-3xl font-semibold tabular-nums">{formatNumber(Number(value))}</dd>
            </Panel>
          ))}
        </dl>
      ) : (
        <AdminNote tone="error">Statistiques du serveur indisponibles pour l’instant.</AdminNote>
      )}

      {showSettings && (
        <FlatSection aria-labelledby="key-settings" className="grid gap-2">
          <h2 id="key-settings" className="m-0 font-display text-2xl font-semibold">
            Réglages à vérifier
          </h2>
          {!settings ? (
            <AdminNote tone="error">Réglages illisibles pour l’instant.</AdminNote>
          ) : (
            <ul className="m-0 list-none p-0">
              {KEY_SETTINGS.map(k => {
                const item = items.find(i => i.key === k.key)
                const state = settingState(item)
                return (
                  <li key={k.key} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line/60 py-3 last:border-b-0">
                    <div className="min-w-0">
                      <Link href={`/admin/reglages#setting-${k.key}`} prefetch={false} className="font-semibold text-fg hover:text-cyan">
                        {item?.label ?? k.key}
                      </Link>
                      <p className="m-0 text-sm text-muted">{k.why}</p>
                    </div>
                    <Chip color={state.ok ? "var(--color-green)" : "var(--color-orange)"}>{state.label}</Chip>
                  </li>
                )
              })}
            </ul>
          )}
        </FlatSection>
      )}

      <FlatSection aria-labelledby="sections" className="grid gap-4">
        <h2 id="sections" className="m-0 font-display text-2xl font-semibold">
          Outils
        </h2>
        {allowedFamilies(gate.permissions).map(family => {
          const tools = family.sections.filter(s => s.href !== "/admin")
          return (
            tools.length > 0 && (
              <div key={family.label}>
                <h3 className="m-0 text-sm font-semibold text-muted">{family.label}</h3>
                <ul className="m-0 list-none p-0">
                  {tools.map(s => (
                    <li key={s.href} className="border-b border-line/60 last:border-b-0">
                      <Link href={s.href} prefetch={false} className="flex flex-wrap items-baseline gap-x-4 py-2.5 hover:text-cyan">
                        <span className="w-44 shrink-0 font-semibold">{s.label}</span>
                        <span className="min-w-0 text-sm text-muted">{SECTION_HINTS[s.href]}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            )
          )
        })}
      </FlatSection>
    </div>
  )
}
