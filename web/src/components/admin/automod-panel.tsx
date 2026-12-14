"use client"

import { useState } from "react"
import { api } from "@/lib/api/client"
import type { AutomodCase, AutomodConfig, AutomodGap, AutomodLog, DiscordChannel, DiscordRole } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { formatDate } from "@/lib/format"
import { ConfirmButton } from "./confirm-button"
import { CheckButton } from "./check-button"
import { PhraseTest } from "./phrase-test"
import { FIELD, LABEL, adminErrorText } from "./form"
import { SettingRow } from "./setting-row"
import { TabPane, decided } from "./tabs"

type Props = {
  config: AutomodConfig
  cases: AutomodCase[]
  logs: AutomodLog[]
  /** Droit `settings.manage` : réglages, correction du rôle de mute. */
  canEdit: boolean
  /** Droit `moderation.act` : lever le mute, exclure. */
  canAct: boolean
  roles?: DiscordRole[]
  channels?: DiscordChannel[]
}

const SWITCHES = [
  { key: "enabled", label: "Automod" },
  { key: "words_enabled", label: "Filtre de mots" },
  { key: "spam_enabled", label: "Spam" },
  { key: "mentions_enabled", label: "Mentions" },
  { key: "invites_enabled", label: "Invitations" },
  { key: "raid_enabled", label: "Raid" },
] as const

const THRESHOLDS = [
  { key: "strike_threshold", label: "Infractions avant mute", min: 1, max: 50 },
  { key: "strike_window_days", label: "Fenêtre (jours)", min: 1, max: 90 },
  { key: "spam_threshold", label: "Messages en rafale", min: 2, max: 50 },
  { key: "spam_window_seconds", label: "Fenêtre de rafale (secondes)", min: 1, max: 30 },
  { key: "max_mentions", label: "Mentions maximum", min: 1, max: 50 },
  { key: "raid_threshold", label: "Comptes neufs avant alerte raid", min: 2, max: 100 },
  { key: "raid_window_seconds", label: "Fenêtre du raid (secondes)", min: 10, max: 3600 },
  { key: "raid_account_age_days", label: "Âge maximal d’un compte neuf (jours)", min: 1, max: 90 },
  { key: "reminder_hours", label: "Rappel de ticket (heures)", min: 1, max: 168 },
] as const

type ThresholdKey = (typeof THRESHOLDS)[number]["key"]

const CARD = "border-t border-line pt-5"
const TH = "px-4 py-3 font-semibold"

function parseWords(text: string): string[] {
  const seen = new Set<string>()
  const words: string[] = []
  for (const line of text.split("\n")) {
    const word = line.trim()
    if (word && !seen.has(word.toLowerCase())) {
      seen.add(word.toLowerCase())
      words.push(word)
    }
  }
  return words
}

/** Réglages, cas ouverts, audit du rôle de mute et journal de l'automod (`/automod/*`). */
export function AutomodPanel({ config, cases: initialCases, logs, canEdit, canAct, roles = [], channels = [] }: Props) {
  const [cfg, setCfg] = useState(config)
  const [cases, setCases] = useState(initialCases)
  const [draft, setDraft] = useState<Record<ThresholdKey, string>>(
    () => Object.fromEntries(THRESHOLDS.map(t => [t.key, String(config[t.key])])) as Record<ThresholdKey, string>,
  )
  const [words, setWords] = useState(config.blocked_words.join("\n"))
  const [muteRole, setMuteRole] = useState(config.mute_role_id ?? "")
  const [logChannel, setLogChannel] = useState(config.log_channel_id ?? "")
  const [exemptRoles, setExemptRoles] = useState(config.exempt_role_ids)
  const [exemptChannels, setExemptChannels] = useState(config.exempt_channel_ids)
  const [excludedCategories, setExcludedCategories] = useState(config.audit_excluded_category_ids)
  const [invites, setInvites] = useState(config.invite_whitelist.join("\n"))
  const [gaps, setGaps] = useState<AutomodGap[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await action()
    } catch (e) {
      setError(adminErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  const save = (update: Partial<AutomodConfig>, message?: string) =>
    run(async () => {
      await api.admin.putAutomodConfig(update)
      setCfg(c => ({ ...c, ...update }))
      if (message) setNotice(message)
    })

  const changed = THRESHOLDS.filter(t => Number(draft[t.key]) !== cfg[t.key])

  const saveThresholds = () =>
    save(Object.fromEntries(changed.map(t => [t.key, Number(draft[t.key])])), "Seuils enregistrés.")

  const toggle = (list: string[], set: (v: string[]) => void, id: string) =>
    set(list.includes(id) ? list.filter(x => x !== id) : [...list, id])
  const textChannels = channels.filter(c => c.type === "text")
  const categories = channels.filter(c => c.type === "category")

  const decide = (c: AutomodCase, kind: "lift" | "kick") =>
    run(async () => {
      const { ok } = await (kind === "lift" ? api.admin.liftAutomodCase(c.id) : api.admin.kickAutomodCase(c.id))
      if (!ok) {
        setError("Décision non appliquée : le cas est déjà tranché, ou Hermes n’a pas pu agir sur ce membre.")
        return
      }
      setCases(list => list.filter(x => x.id !== c.id))
      decided()
    })

  const audit = () =>
    run(async () => {
      setGaps((await api.admin.automodAudit()).gaps)
    })

  const fix = () =>
    run(async () => {
      const { fixed } = await api.admin.fixAutomodAudit()
      setGaps((await api.admin.automodAudit()).gaps)
      setNotice(`${fixed.length} salon(s) corrigé(s).`)
    })

  return (
    <div className="grid gap-6">
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="m-0 text-sm text-green">
          {notice}
        </p>
      )}

      <TabPane id="reglages">
        <section aria-labelledby="automod-detections">
          <h2 id="automod-detections" className="m-0 mb-3 text-lg font-semibold">
            Détections
          </h2>
          <div className="max-w-2xl">
            {SWITCHES.map(({ key, label }) => (
              <SettingRow key={key} label={label}>
                <button
                  type="button"
                  role="switch"
                  aria-checked={cfg[key]}
                  aria-label={label}
                  disabled={!canEdit || busy}
                  onClick={() => void save({ [key]: !cfg[key] })}
                  className={cn(
                    "relative inline-flex h-6 w-11 flex-none items-center rounded-full transition-colors disabled:opacity-60",
                    cfg[key] ? "bg-green/80" : "bg-white/14",
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn("inline-block size-4 rounded-full bg-white transition-transform", cfg[key] ? "translate-x-6" : "translate-x-1")}
                  />
                </button>
              </SettingRow>
            ))}
          </div>
        </section>

        <section aria-labelledby="automod-seuils" className={CARD}>
          <h2 id="automod-seuils" className="m-0 mb-3 text-lg font-semibold">
            Seuils
          </h2>
          <div className="max-w-2xl">
            {THRESHOLDS.map(t => (
              <SettingRow key={t.key} label={t.label} htmlFor={`automod-${t.key}`}>
                <input
                  id={`automod-${t.key}`}
                  type="number"
                  min={t.min}
                  max={t.max}
                  value={draft[t.key]}
                  disabled={!canEdit}
                  onChange={e => setDraft(d => ({ ...d, [t.key]: e.target.value }))}
                  className={cn(FIELD, "w-28")}
                />
              </SettingRow>
            ))}
          </div>
          {canEdit && (
            <button
              type="button"
              disabled={busy || changed.length === 0}
              onClick={() => void saveThresholds()}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer les seuils
            </button>
          )}
        </section>

        <section aria-labelledby="automod-mots" className={CARD}>
          <h2 id="automod-mots" className="m-0 mb-3 text-lg font-semibold">
            Mots bloqués
          </h2>
          <label htmlFor="automod-words" className={LABEL}>
            Mots bloqués (un par ligne)
          </label>
          <textarea
            id="automod-words"
            rows={6}
            value={words}
            disabled={!canEdit}
            onChange={e => setWords(e.target.value)}
            className={cn(FIELD, "mt-1.5 font-mono")}
          />
          {canEdit && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save({ blocked_words: parseWords(words) }, "Mots enregistrés.")}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer les mots
            </button>
          )}
        </section>

        <section aria-labelledby="automod-essai" className={CARD}>
          <h2 id="automod-essai" className="m-0 mb-3 text-lg font-semibold">
            Essayer une phrase
          </h2>
          <PhraseTest
            key={JSON.stringify(cfg)}
            unsaved={
              changed.length > 0 ||
              parseWords(words).join("\n") !== cfg.blocked_words.join("\n") ||
              parseWords(invites).join("\n") !== cfg.invite_whitelist.join("\n")
            }
          />
        </section>

        <section aria-labelledby="automod-role" className={CARD}>
          <h2 id="automod-role" className="m-0 mb-3 text-lg font-semibold">
            Rôle de mute et journal
          </h2>
          <div className="max-w-2xl">
            <SettingRow
              label="Rôle attribué aux mutés"
              htmlFor="automod-mute-role"
              below={canEdit && <CheckButton key={cfg.mute_role_id} target="automod:mute" name="Rôle attribué aux mutés" disabled={muteRole !== (cfg.mute_role_id ?? "")} />}
            >
              <select id="automod-mute-role" value={muteRole} disabled={!canEdit} onChange={e => setMuteRole(e.target.value)} className={cn(FIELD, "w-64")}>
                {!roles.some(x => x.id === muteRole) && <option value={muteRole}>{`Rôle actuel (${muteRole})`}</option>}
                {roles.map(x => (
                  <option key={x.id} value={x.id}>{x.name}</option>
                ))}
              </select>
            </SettingRow>
            <SettingRow
              label="Salon du journal"
              htmlFor="automod-log-channel"
              below={canEdit && <CheckButton key={cfg.log_channel_id} target="automod:log" name="Salon du journal" disabled={logChannel !== (cfg.log_channel_id ?? "")} />}
            >
              <select id="automod-log-channel" value={logChannel} disabled={!canEdit} onChange={e => setLogChannel(e.target.value)} className={cn(FIELD, "w-64")}>
                <option value="">Aucun</option>
                {textChannels.map(x => (
                  <option key={x.id} value={x.id}>{`#${x.name}`}</option>
                ))}
              </select>
            </SettingRow>
          </div>
          {canEdit && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save({ mute_role_id: muteRole, log_channel_id: logChannel || null }, "Rôle et journal enregistrés.")}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer le rôle et le journal
            </button>
          )}
        </section>

        <section aria-labelledby="automod-exemptions" className={CARD}>
          <h2 id="automod-exemptions" className="m-0 mb-3 text-lg font-semibold">
            Exemptions
          </h2>
          <p className="m-0 mb-3 text-sm text-muted">Les rôles et salons cochés ne sont jamais contrôlés par l’automod.</p>
          <div className="grid gap-4 sm:grid-cols-2">
          <fieldset className="m-0 grid max-h-60 gap-1.5 overflow-y-auto border-0 p-0">
            <legend className={LABEL}>Rôles exemptés</legend>
            {roles.map(x => (
              <label key={x.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" disabled={!canEdit} checked={exemptRoles.includes(x.id)} onChange={() => toggle(exemptRoles, setExemptRoles, x.id)} />
                {x.name}
              </label>
            ))}
          </fieldset>
          <fieldset className="m-0 grid max-h-60 gap-1.5 overflow-y-auto border-0 p-0">
            <legend className={LABEL}>Salons exemptés</legend>
            {textChannels.map(x => (
              <label key={x.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" disabled={!canEdit} checked={exemptChannels.includes(x.id)} onChange={() => toggle(exemptChannels, setExemptChannels, x.id)} />
                {`#${x.name}`}
              </label>
            ))}
          </fieldset>
          </div>
          {canEdit && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save({ exempt_role_ids: exemptRoles, exempt_channel_ids: exemptChannels }, "Exemptions enregistrées.")}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer les exemptions
            </button>
          )}
        </section>

        <section aria-labelledby="automod-invitations" className={CARD}>
          <h2 id="automod-invitations" className="m-0 mb-3 text-lg font-semibold">
            Invitations autorisées
          </h2>
          <label htmlFor="automod-invites" className={LABEL}>Invitations autorisées (un code par ligne)</label>
          <textarea
            id="automod-invites"
            rows={3}
            value={invites}
            disabled={!canEdit}
            onChange={e => setInvites(e.target.value)}
            className={cn(FIELD, "mt-1.5 font-mono")}
          />
          {canEdit && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save({ invite_whitelist: parseWords(invites) }, "Invitations enregistrées.")}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer les invitations
            </button>
          )}
        </section>

        <section aria-labelledby="automod-categories" className={CARD}>
          <h2 id="automod-categories" className="m-0 mb-3 text-lg font-semibold">
            Catégories exclues de l’audit
          </h2>
          <p className="m-0 mb-3 text-sm text-muted">L’audit et la correction du rôle de mute ne touchent jamais ces catégories.</p>
          <fieldset className="m-0 grid max-h-60 gap-1.5 overflow-y-auto border-0 p-0">
            <legend className="sr-only">Catégories</legend>
            {categories.map(x => (
              <label key={x.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" disabled={!canEdit} checked={excludedCategories.includes(x.id)} onChange={() => toggle(excludedCategories, setExcludedCategories, x.id)} />
                {x.name}
              </label>
            ))}
          </fieldset>
          {canEdit && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save({ audit_excluded_category_ids: excludedCategories }, "Catégories enregistrées.")}
              className="mt-4 rounded-full bg-violet px-5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Enregistrer les catégories exclues
            </button>
          )}
        </section>

        <section aria-labelledby="automod-audit" className={CARD}>
          <h2 id="automod-audit" className="m-0 mb-1 text-lg font-semibold">
            Rôle de mute
          </h2>
          <p className="m-0 mb-3 text-sm text-muted">
            Vérifie que le rôle empêche d’écrire et de parler dans chaque salon. Un salon où un autre rôle autorise
            l’écriture reste signalé : le filet de l’automod y supprime les messages d’un membre muté.
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void audit()}
            className="rounded-full border border-line px-5 py-2 text-sm font-semibold hover:border-violet/40 disabled:opacity-50"
          >
            Auditer le rôle de mute
          </button>
          {gaps && (
            <div className="mt-4 grid gap-3">
              {gaps.length === 0 ? (
                <p className="m-0 text-sm text-green">Aucun salon à signaler.</p>
              ) : (
                <ul className="m-0 grid list-none gap-1.5 p-0 text-sm">
                  {gaps.map(g => (
                    <li key={g.channel_id}>
                      {g.name} — manque : {g.missing.join(", ") || "rien"}
                      {g.overridden_by.length > 0 && ` — autorisé par ${g.overridden_by.length} rôle(s)`}
                    </li>
                  ))}
                </ul>
              )}
              {canEdit && gaps.some(g => g.missing.length > 0) && (
                <div>
                  <ConfirmButton
                    question="Refuser l’écriture et la voix au rôle de mute dans ces salons ?"
                    confirmLabel="Corriger"
                    onConfirm={fix}
                    disabled={busy}
                  >
                    Corriger les salons
                  </ConfirmButton>
                </div>
              )}
            </div>
          )}
        </section>
      </TabPane>

      <TabPane id="cas">
        <section aria-labelledby="automod-cas">
          <h2 id="automod-cas" className="m-0 mb-3 text-lg font-semibold">
            Cas ouverts
          </h2>
          {cases.length === 0 ? (
            <p className="m-0 text-sm text-muted">Aucun cas ouvert.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Cas automod en attente de décision</caption>
                <thead className="text-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className={TH}>Membre</th>
                    <th scope="col" className={TH}>Ouvert le</th>
                    {canAct && <th scope="col" className={TH}>Décision</th>}
                  </tr>
                </thead>
                <tbody>
                  {cases.map(c => (
                    <tr key={c.id} className="border-b border-line/60 last:border-b-0">
                      <td className="px-4 py-3 font-medium">{c.username}</td>
                      <td className="px-4 py-3 text-muted">{c.opened_at ? formatDate(c.opened_at) : "—"}</td>
                      {canAct && (
                        <td className="flex gap-2 px-4 py-3">
                          <ConfirmButton
                            danger={false}
                            question={`Lever le mute de ${c.username} ?`}
                            onConfirm={() => decide(c, "lift")}
                            disabled={busy}
                          >
                            Lever le mute
                          </ConfirmButton>
                          <ConfirmButton
                            question={`Exclure ${c.username} du serveur ?`}
                            onConfirm={() => decide(c, "kick")}
                            disabled={busy}
                          >
                            Exclure
                          </ConfirmButton>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </TabPane>

      <TabPane id="journal">
        <section aria-labelledby="automod-journal">
          <h2 id="automod-journal" className="m-0 mb-3 text-lg font-semibold">
            Journal récent
          </h2>
          {logs.length === 0 ? (
            <p className="m-0 text-sm text-muted">Aucune infraction enregistrée.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Dernières infractions détectées</caption>
                <thead className="text-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className={TH}>Membre</th>
                    <th scope="col" className={TH}>Motif</th>
                    <th scope="col" className={TH}>Date</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.map(l => (
                    <tr key={l.id} className="border-b border-line/60 last:border-b-0">
                      <td className="px-4 py-3 font-medium">{l.username}</td>
                      <td className="px-4 py-3 text-muted">{l.reason}</td>
                      <td className="px-4 py-3 text-muted">{l.created_at ? formatDate(l.created_at) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </TabPane>
    </div>
  )
}
