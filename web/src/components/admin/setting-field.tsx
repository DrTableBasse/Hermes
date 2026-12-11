"use client"

import { useId, useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Chip } from "@/components/ui/chip"
import { api } from "@/lib/api/client"
import type { DiscordChannel, DiscordRole, SettingItem } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { CheckButton } from "./check-button"
import { adminErrorText, FIELD, type Feedback } from "./form"
import { TEST_CHANNEL_CHANGED, TestButton } from "./test-button"
import { ForumsResync } from "./forums-resync"
import { isIdKind, isKeySetting, ROLE_LIST_KEYS, splitIds } from "./key-settings"
import { RoleChecklist } from "./role-checklist"

type Props = {
  item: SettingItem
  /** `null` : liste indisponible (bot muet) ; le champ devient une saisie d'identifiant. */
  channels: DiscordChannel[] | null
  roles: DiscordRole[] | null
  onChannelCreated: (channel: DiscordChannel) => void
  /** Réglage réservé aux admins (web-api répondrait 403) : valeur affichée, aucune saisie. */
  readOnly?: boolean
}

type Choice = { id: string; name: string; group: string | null }

function choicesFor(kind: string, channels: DiscordChannel[] | null, roles: DiscordRole[] | null): Choice[] | null {
  if (kind === "role") return roles && roles.map(r => ({ id: r.id, name: `@${r.name}`, group: null }))
  if (kind === "category") {
    return channels && channels.filter(c => c.type === "category").map(c => ({ id: c.id, name: c.name, group: null }))
  }
  return (
    channels &&
    channels
      .filter(c => c.type === "text" || c.type === "forum")
      .map(c => ({ id: c.id, name: `#${c.name}`, group: c.category }))
  )
}

/** Messages qu'on peut essayer depuis la ligne d'un réglage : cible, libellé du bouton, ce qui est essayé. */
const TESTS: Record<string, [string, string, string][]> = {
  welcome_channel: [
    ["welcome", "Essai : arrivée", "Message de bienvenue"],
    ["goodbye", "Essai : départ", "Message d’au revoir"],
  ],
  birthday_channel: [["birthday", "Envoyer un essai", "Annonce d’anniversaire"]],
  achievements_channel: [["tenure", "Envoyer un essai", "Palier d’ancienneté"]],
  suggestion_channel: [["suggestion", "Envoyer un essai", "Suggestion"]],
  mod_report_channel: [["mod_report", "Envoyer un essai", "Rapport de modération"]],
  bot_start_channel: [["startup", "Envoyer un essai", "Message de démarrage"]],
  confession_channel: [["confession", "Envoyer un essai", "Confession"]],
  anime_news_channel: [["anime", "Envoyer un essai", "Actualité anime"]],
  reaction_role_channel: [["reaction_roles", "Envoyer un essai", "Rôles par réaction"]],
  bump_channel: [["bump_reminder", "Envoyer un essai", "Rappel de bump"]],
  bump_log_channel: [["bump_log", "Envoyer un essai", "Journal du bump"]],
  log_channel: [["general_log", "Envoyer un essai", "Journal général"]],
  admin_log_channel: [["admin_log", "Envoyer un essai", "Journal d’administration"]],
  voice_log_channel: [["voice_log", "Envoyer un essai", "Journal vocal"]],
  message_log_channel: [["message_log", "Envoyer un essai", "Journal des messages"]],
  alert_channel: [["health_alert", "Envoyer un essai", "Alerte de santé"]],
}

/** Contrôle côté navigateur, aligné sur `settings_registry.validate` ; l'API reste juge (422). */
export function validateSetting(item: Pick<SettingItem, "key" | "kind">, raw: string): string | null {
  const value = raw.trim()
  if (value === "") return null
  if (isIdKind(item.kind)) return /^\d+$/.test(value) ? null : "Identifiant Discord numérique attendu."
  if (item.kind === "int") return /^\d+$/.test(value) ? null : "Nombre entier positif attendu."
  if (item.kind === "bool") return /^(true|false)$/i.test(value) ? null : "Oui ou non attendu."
  if (item.kind === "url") {
    try {
      const url = new URL(value)
      return url.protocol === "http:" || url.protocol === "https:" ? null : "Adresse http(s) attendue."
    } catch {
      return "Adresse http(s) attendue (https://…)."
    }
  }
  if (ROLE_LIST_KEYS.has(item.key)) {
    return /^\d+(\s*,\s*\d+)*$/.test(value) ? null : "Identifiants de rôles séparés par des virgules."
  }
  return null
}

const sameIds = (a: string, b: string) => {
  const x = new Set(splitIds(a))
  const y = new Set(splitIds(b))
  return x.size === y.size && [...x].every(id => y.has(id))
}

/** Rôles d'une liste par leur nom ; un identifiant absent de Discord est signalé. */
function roleListText(value: string, roles: DiscordRole[]): string {
  return splitIds(value)
    .map(id => {
      const role = roles.find(r => r.id === id)
      return role ? `@${role.name}` : `introuvable (${id})`
    })
    .join(", ")
}

function groupBy(choices: Choice[]): Array<[string | null, Choice[]]> {
  const groups = new Map<string | null, Choice[]>()
  for (const c of choices) groups.set(c.group, [...(groups.get(c.group) ?? []), c])
  return [...groups]
}

/** Un réglage : sélecteur Discord ou saisie validée, enregistrement et retour près du champ. */
export function SettingField({ item, channels, roles, onChannelCreated, readOnly = false }: Props) {
  const ids = useId()
  const [saved, setSaved] = useState(item.value)
  const [draft, setDraft] = useState(item.value)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  const choices = isIdKind(item.kind) ? choicesFor(item.kind, channels, roles) : null
  // Liste de rôles : cases à cocher quand la liste Discord est là, saisie d'identifiants sinon.
  const roleList = ROLE_LIST_KEYS.has(item.key)
  const checklist = roleList && roles !== null
  const current = choices?.find(c => c.id === saved)
  // Introuvable : l'API l'a dit pour la valeur chargée, ou la liste fraîche ne la contient pas.
  const missing =
    isIdKind(item.kind) && /^\d+$/.test(saved) && (choices ? !current : item.resolved?.exists === false)
  const unchanged = roleList ? sameIds(draft, saved) : draft.trim() === saved
  // Valeur chargée jamais signalée (un défaut par nom, « Modération », n'est pas une saisie fautive).
  const error = unchanged ? null : validateSetting(item, draft)
  const helpId = `${ids}-help`
  const labelId = `${ids}-label`
  const fieldId = `setting-${item.key}-input`
  const checkable = isIdKind(item.kind) || item.kind === "url" || roleList

  async function save(value: string) {
    setBusy(true)
    setFeedback(null)
    try {
      const res = await api.admin.putSetting(item.key, value)
      setSaved(res.value)
      window.dispatchEvent(new Event(TEST_CHANNEL_CHANGED))
      setDraft(res.value)
      const reload = res.bot_reloaded ? "" : " Hermes le prendra en compte sous 5 minutes."
      setFeedback({ kind: "ok", text: (res.value === "" ? "Enregistré : la valeur par défaut s’applique." : "Enregistré.") + reload })
    } catch (e) {
      setFeedback({ kind: "error", text: adminErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  async function createChannel() {
    setBusy(true)
    setFeedback(null)
    try {
      const ch = await api.admin.createSettingChannel(item.key)
      onChannelCreated({ id: ch.id, name: ch.name, type: item.kind === "category" ? "category" : "text", category: null })
      setSaved(ch.id)
      window.dispatchEvent(new Event(TEST_CHANNEL_CHANGED))
      setDraft(ch.id)
      setFeedback({ kind: "ok", text: `Enregistré : ${item.kind === "category" ? ch.name : `#${ch.name}`} est prêt.` })
    } catch (e) {
      setFeedback({ kind: "error", text: adminErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!busy && !error && !unchanged) void save(draft.trim())
  }

  const currentText =
    saved === ""
      ? "non réglé"
      : checklist
        ? roleListText(saved, roles)
        : missing
        ? `introuvable sur Discord (identifiant ${saved})`
        : current
          ? current.name
          : isIdKind(item.kind) && !/^\d+$/.test(saved)
            ? `« ${saved} » (nom par défaut, aucun choix enregistré)`
            : (item.resolved?.name ?? saved)

  return (
    <form id={`setting-${item.key}`} onSubmit={onSubmit} noValidate className="grid scroll-mt-24 gap-2 border-b border-line/60 py-4 last:border-b-0 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:gap-x-8">
      <div className="grid content-start gap-1">
      <div className="flex flex-wrap items-center gap-2">
        {readOnly || checklist ? (
          <span id={labelId} className="font-semibold">
            {item.label}
          </span>
        ) : (
          <label htmlFor={fieldId} className="font-semibold">
            {item.label}
          </label>
        )}
        {isKeySetting(item.key) && <Chip color="var(--color-gold)">Important</Chip>}
        {missing && <Chip color="var(--color-orange)">Introuvable</Chip>}
      </div>
      <p className="m-0 text-sm text-muted">
        Actuel : <span className={missing ? "text-orange" : "text-msg"}>{currentText}</span>
      </p>
      </div>
      <div className="grid content-start gap-2">
      {readOnly ? (
        <p className="m-0 text-sm text-muted">
          Réservé aux administrateurs : ce rôle donne des droits (site ou commandes du bot).
        </p>
      ) : (
      <>
      <div className="flex flex-wrap items-start gap-2">
        {checklist ? (
          <RoleChecklist
            id={fieldId}
            labelledBy={labelId}
            describedBy={helpId}
            value={draft}
            roles={roles}
            onChange={value => {
              setDraft(value)
              setFeedback(null)
            }}
          />
        ) : choices ? (
          <select
            id={fieldId}
            value={draft}
            onChange={e => {
              setDraft(e.target.value)
              setFeedback(null)
            }}
            aria-describedby={helpId}
            className={cn(FIELD, "max-w-md flex-1")}
          >
            <option value="">— Non réglé —</option>
            {!choices.some(c => c.id === draft) && draft !== "" && (
              <option value={draft}>{/^\d+$/.test(draft) ? `Introuvable (${draft})` : `« ${draft} » (nom par défaut)`}</option>
            )}
            {groupBy(choices).map(([group, list]) =>
              group ? (
                <optgroup key={group} label={group}>
                  {list.map(c => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </optgroup>
              ) : (
                list.map(c => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))
              ),
            )}
          </select>
        ) : item.kind === "bool" ? (
          <select id={fieldId} value={draft} onChange={e => setDraft(e.target.value)} aria-describedby={helpId} className={cn(FIELD, "max-w-xs")}>
            <option value="">— Par défaut —</option>
            <option value="true">Oui</option>
            <option value="false">Non</option>
          </select>
        ) : (
          <input
            id={fieldId}
            type={item.kind === "url" ? "url" : "text"}
            inputMode={item.kind === "int" || isIdKind(item.kind) ? "numeric" : undefined}
            value={draft}
            onChange={e => {
              setDraft(e.target.value)
              setFeedback(null)
            }}
            aria-invalid={error !== null}
            aria-describedby={helpId}
            placeholder={isIdKind(item.kind) ? "Identifiant Discord" : item.kind === "url" ? "https://…" : undefined}
            className={cn(FIELD, "max-w-md flex-1")}
          />
        )}
        <Button type="submit" size="sm" disabled={busy || unchanged || error !== null}>
          {busy ? "…" : "Enregistrer"}
        </Button>
        {saved !== "" && (
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void save("")}>
            Effacer
          </Button>
        )}
        {item.can_create && (saved === "" || missing) && (
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void createChannel()}>
            {item.kind === "category" ? "Créer la catégorie" : "Créer le salon"}
          </Button>
        )}
      </div>
      <div id={helpId} className="text-sm">
        {error ? (
          <p className="m-0 text-orange">{error}</p>
        ) : feedback?.kind === "error" ? (
          <p role="alert" className="m-0 text-orange">
            {feedback.text}
          </p>
        ) : feedback?.kind === "ok" ? (
          <p role="status" className="m-0 text-green">
            {feedback.text}
          </p>
        ) : (isIdKind(item.kind) && !choices) || (roleList && !checklist) ? (
          <p className="m-0 text-muted">Liste Discord indisponible (bot muet) : saisis l’identifiant.</p>
        ) : null}
      </div>
      {checkable && <CheckButton key={saved} target={`setting:${item.key}`} name={item.label} disabled={!unchanged} />}
      {TESTS[item.key]?.map(([target, label, name], i) => <TestButton key={target} target={target} label={label} name={name} quiet={i > 0} />)}
      {item.key === "staff_roles" && <ForumsResync blocked={!unchanged} />}
      </>
      )}
      </div>
    </form>
  )
}
