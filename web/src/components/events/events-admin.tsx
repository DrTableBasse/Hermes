"use client"

import Link from "next/link"
import { useCallback, useEffect, useRef, useState } from "react"
import { CheckButton } from "@/components/admin/check-button"
import { TestButton } from "@/components/admin/test-button"
import { ConfirmButton } from "@/components/admin/confirm-button"
import { FIELD, LABEL, botActionErrorText, type Feedback } from "@/components/admin/form"
import { FlatSection, SettingRow } from "@/components/admin/setting-row"
import { SimulationPanel } from "@/components/admin/simulation"
import { AdminTabs, TabPane } from "@/components/admin/tabs"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { CommunityEvent, CommunityEventConfig, CommunityEventList, CommunityEventTranscript, DiscordChannel } from "@/lib/api/types"
import { EMPTY_EVENT_FORM, type EventForm, changedFields, eventDate, formOf, inputOf, placesText } from "@/lib/community-events"

const text = (e: unknown) => botActionErrorText(e)

type Form = EventForm
const EMPTY = EMPTY_EVENT_FORM
const changes = changedFields

type Props = { canCreate: boolean; canConfigure: boolean; channels: Pick<DiscordChannel, "id" | "name" | "type" | "category">[] }

/** Réglages (`settings.manage`), création et suivi des événements (`events.manage`). */
export function EventsAdmin({ canCreate, canConfigure, channels }: Props) {
  const [config, setConfig] = useState<CommunityEventConfig | null>(null)
  const [saved, setSaved] = useState<CommunityEventConfig | null>(null)
  const [games, setGames] = useState<Array<{ key: string; name: string }>>([])
  const [list, setList] = useState<CommunityEventList | null>(null)
  const [form, setForm] = useState<Form>(EMPTY)
  const [editing, setEditing] = useState<CommunityEvent | null>(null)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const [missing, setMissing] = useState(false)
  const [transcript, setTranscript] = useState<{ id: number; data: CommunityEventTranscript } | null>(null)
  // « Modifier » remplit le formulaire plus haut dans la page : on y amène la vue et le clavier.
  const titleRef = useRef<HTMLInputElement>(null)
  const editingId = editing?.id
  useEffect(() => {
    if (editingId === undefined) return
    titleRef.current?.scrollIntoView({ block: "center", behavior: "smooth" })
    titleRef.current?.focus({ preventScroll: true })
  }, [editingId])

  const load = useCallback(async () => {
    try {
      const [admin, events] = await Promise.all([api.communityEvents.admin(), api.communityEvents.list()])
      setConfig(admin.config)
      setSaved(admin.config)
      setMissing(!admin.config.announce_channel_id || !admin.config.category_id)
      setGames(admin.games)
      setList(events)
    } catch (e) {
      setFeedback({ kind: "error", text: text(e) })
    }
  }, [])
  useEffect(() => {
    void (async () => load())()
  }, [load])

  async function act(action: () => Promise<unknown>, done: string) {
    setBusy(true)
    setFeedback(null)
    try {
      await action()
      setFeedback({ kind: "ok", text: done })
      await load()
      return true
    } catch (e) {
      setFeedback({ kind: "error", text: text(e) })
      return false
    } finally {
      setBusy(false)
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const data = inputOf(form)
    const ok = editing
      ? await act(() => api.communityEvents.update(editing.id, changes(inputOf(formOf(editing)), data)), "Événement modifié.")
      : await act(() => api.communityEvents.create(data), "Événement publié.")
    if (ok) {
      setForm(EMPTY)
      setEditing(null)
    }
  }

  const set = (key: keyof Form) => (e: { target: { value: string } }) => setForm(f => ({ ...f, [key]: e.target.value }))
  const maximum = editing ? 240 : (config?.max_minutes ?? 240)

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      {feedback && (
        <p role={feedback.kind === "error" ? "alert" : "status"} className={feedback.kind === "error" ? "m-0 text-orange" : "m-0 text-green"}>
          {feedback.text}
        </p>
      )}
      {config && missing && (
        <p className="m-0 text-orange">
          Aucun événement ne peut être créé tant que le salon d’annonce et la catégorie ne sont pas réglés.
        </p>
      )}

      <AdminTabs
        tabs={[
          { id: "avenir", label: "À venir" },
          { id: "passes", label: "Passés" },
          ...(canConfigure ? [{ id: "reglages", label: "Réglages" }, { id: "simuler", label: "Simuler" }] : []),
        ]}
      >
      {canConfigure && config && (
        <TabPane id="reglages">
        <FlatSection>
          <h2 className="mt-0 mb-4 text-lg font-semibold">Réglages</h2>
          <form
            className="grid grid-cols-[minmax(0,1fr)] gap-4"
            onSubmit={e => {
              e.preventDefault()
              void act(() => api.communityEvents.setConfig(config), "Réglages enregistrés.")
            }}
          >
            {(
              [
                ["announce_channel_id", "Salon d’annonce", (c: Props["channels"][number]) => c.type === "text"],
                ["category_id", "Catégorie « Événements »", (c: Props["channels"][number]) => c.type === "category"],
              ] as const
            ).map(([key, label, keep]) => (
              <SettingRow
                key={key}
                label={label}
                htmlFor={`event-${key}`}
                below={
                  <div className="grid gap-1">
                    <CheckButton
                      key={saved?.[key]}
                      target={key === "category_id" ? "events:category" : "events:announce"}
                      name={label}
                      disabled={config[key] !== saved?.[key]}
                    />
                    {key !== "category_id" && <TestButton target="event" name="Annonce d’événement" />}
                  </div>
                }
              >
                <select id={`event-${key}`} className={`${FIELD} w-full sm:w-72`} value={config[key] ?? ""} onChange={e => setConfig({ ...config, [key]: e.target.value || null })}>
                  <option value="">Aucun</option>
                  {config[key] && !channels.some(c => c.id === config[key]) && <option value={config[key]}>Introuvable ({config[key]})</option>}
                  {channels.filter(keep).map(c => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </SettingRow>
            ))}
            <SettingRow label="Durée maximale (minutes)" htmlFor="event-max-minutes">
              <input id="event-max-minutes" className={`${FIELD} w-full sm:w-28`} type="number" min={15} max={240} required value={config.max_minutes} onChange={e => setConfig({ ...config, max_minutes: Number(e.target.value) })} />
            </SettingRow>
            <fieldset className="m-0 grid grid-cols-[minmax(0,1fr)] border-0 p-0">
              <legend className="mb-2 p-0 font-semibold">Événements proposés par les membres (le staff n’est soumis à aucune limite)</legend>
              <label className="flex items-center gap-2 border-b border-line/60 py-3 text-sm font-semibold">
                <input type="checkbox" checked={config.member_creation} onChange={e => setConfig({ ...config, member_creation: e.target.checked })} />
                Les membres peuvent proposer des événements
              </label>
              {(
                [
                  ["member_weekly_max", "Par membre et par semaine (lundi au dimanche)"],
                  ["member_day_max", "Par membre et par jour"],
                  ["day_max", "Au total par jour, sur le serveur"],
                ] as const
              ).map(([key, label]) => (
                <SettingRow key={key} label={label} htmlFor={`event-${key}`}>
                  <input id={`event-${key}`} className={`${FIELD} w-full sm:w-28`} type="number" min={0} max={50} required value={config[key]} onChange={e => setConfig({ ...config, [key]: Number(e.target.value) })} />
                </SettingRow>
              ))}
              <p className="m-0 mt-3 text-sm text-muted">Jour de début, heure de Paris ; les événements annulés ne comptent pas. 0 ferme la création aux membres.</p>
            </fieldset>
            <div className="flex flex-wrap items-end gap-2">
              <Button type="submit" disabled={busy}>Enregistrer les réglages</Button>
              <ConfirmButton
                question="Créer un salon d’annonces dans la catégorie des animations (lecture pour tous, réponses dans les fils, écriture pour les animateurs) et le régler comme salon d’annonce ?"
                confirmLabel="Créer le salon"
                danger={false}
                onConfirm={async () => {
                  await act(() => api.communityEvents.createAnnounceChannel(), "Salon d’annonces créé et réglé.")
                }}
              >
                Créer le salon d’annonces
              </ConfirmButton>
            </div>
          </form>
        </FlatSection>
        </TabPane>
      )}

      {canConfigure && (
        <TabPane id="simuler">
          <SimulationPanel kind="event" />
        </TabPane>
      )}
      <TabPane id="avenir">
      {canCreate && (
        <FlatSection>
          <h2 className="mt-0 mb-4 text-lg font-semibold">{editing ? `Modifier « ${editing.title} »` : "Nouvel événement"}</h2>
          <form className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2" onSubmit={submit}>
            <label className={`${LABEL} sm:col-span-2`}>
              Titre
              <input ref={titleRef} className={FIELD} required maxLength={100} value={form.title} onChange={set("title")} />
            </label>
            <label className={`${LABEL} sm:col-span-2`}>
              Description
              <textarea className={FIELD} rows={3} maxLength={1000} value={form.description} onChange={set("description")} />
            </label>
            <label className={LABEL}>
              Début (heure de Paris)
              <input className={FIELD} type="datetime-local" required value={form.start} onChange={set("start")} />
            </label>
            <label className={LABEL}>
              Durée (minutes)
              <input className={FIELD} type="number" min={15} max={maximum} required value={form.minutes} onChange={set("minutes")} />
            </label>
            <label className={LABEL}>
              Jeu (facultatif)
              <select className={FIELD} value={form.game} onChange={set("game")}>
                <option value="">Aucun</option>
                {games.map(g => (
                  <option key={g.key} value={g.key}>{g.name}</option>
                ))}
              </select>
            </label>
            <label className={LABEL}>
              Places (vide : sans limite)
              <input className={FIELD} type="number" min={1} max={99} value={form.capacity} onChange={set("capacity")} />
            </label>
            <div className="flex flex-wrap gap-2 sm:col-span-2">
              <Button type="submit" disabled={busy}>{editing ? "Enregistrer les changements" : "Créer l’événement"}</Button>
              {editing && (
                <Button variant="ghost" onClick={() => { setEditing(null); setForm(EMPTY) }}>Abandonner la modification</Button>
              )}
            </div>
          </form>
        </FlatSection>
      )}

      <FlatSection>
        <h2 className="mt-0 mb-4 text-lg font-semibold">À venir</h2>
        {list && list.upcoming.length === 0 && <p className="m-0 text-sm text-muted">Aucun événement à venir.</p>}
        <ul className="m-0 grid list-none gap-4 p-0">
          {list?.upcoming.map(e => (
            <li key={e.id} className="flex flex-wrap items-center justify-between gap-3">
              <span className="min-w-0 break-words">
                <Link href={`/evenements/${e.id}`} className="font-semibold text-cyan hover:underline">{e.title}</Link>{" "}
                <span className="text-sm text-muted">{eventDate(e.starts_at)} · {placesText(e)}</span>
              </span>
              {canCreate && (
                <span className="flex flex-wrap gap-2">
                  <Button variant="ghost" size="sm" aria-label={`Modifier ${e.title}`} onClick={() => { setEditing(e); setForm(formOf(e)) }}>
                    Modifier
                  </Button>
                  <ConfirmButton question="Annuler cet événement et prévenir les inscrits ?" onConfirm={async () => { await act(() => api.communityEvents.cancel(e.id), "Événement annulé.") }}>
                    <span className="sr-only">Annuler {e.title}</span>
                    <span aria-hidden="true">Annuler</span>
                  </ConfirmButton>
                </span>
              )}
            </li>
          ))}
        </ul>
      </FlatSection>
      </TabPane>

      <TabPane id="passes">
      <FlatSection>
        <h2 className="mt-0 mb-4 text-lg font-semibold">Passés et comptes rendus</h2>
        {list && list.past.length === 0 && <p className="m-0 text-sm text-muted">Aucun événement passé.</p>}
        <ul className="m-0 grid list-none gap-3 p-0">
          {list?.past.map(e => (
            <li key={e.id} className="min-w-0 break-words">
              <Link href={`/evenements/${e.id}`} className="font-semibold text-cyan hover:underline">{e.title}</Link>{" "}
              <span className="text-sm text-muted">{eventDate(e.starts_at)}{e.status === "cancelled" ? " · annulé" : ""}</span>
              {canCreate && (
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Transcription de ${e.title}`}
                  onClick={() => {
                    if (transcript?.id === e.id) return setTranscript(null)
                    api.communityEvents.transcript(e.id).then(
                      data => setTranscript({ id: e.id, data }),
                      err => setFeedback({ kind: "error", text: text(err) }),
                    )
                  }}
                >
                  Transcription
                </Button>
              )}
              {transcript?.id === e.id && <TranscriptView data={transcript.data} />}
            </li>
          ))}
        </ul>
      </FlatSection>
      </TabPane>
      </AdminTabs>
    </div>
  )
}

/** Fil de l'annonce tel qu'il était avant sa suppression (90 jours). */
function TranscriptView({ data }: { data: CommunityEventTranscript }) {
  if (data.thread_open) return <p className="m-0 mt-2 text-sm text-muted">Le fil existe encore : la transcription est faite à sa suppression.</p>
  if (!data.available) return <p className="m-0 mt-2 text-sm text-muted">Aucune transcription (fil absent, ou gardée moins de 90 jours et déjà effacée).</p>
  if (data.entries.length === 0) return <p className="m-0 mt-2 text-sm text-muted">Le fil était vide.</p>
  return (
    <ol aria-label={`Transcription de ${data.title}`} className="m-0 mt-2 grid list-none gap-1 rounded-[14px] border border-line p-3 text-sm">
      {data.entries.map((m, i) => (
        <li key={i} className="min-w-0 break-words">
          <span className="text-muted">{new Date(m.at).toLocaleString("fr-FR", { timeZone: "Europe/Paris", dateStyle: "short", timeStyle: "short" })}</span>{" "}
          <span className="font-semibold">{m.author}{m.bot ? " (bot)" : ""}</span> : {m.content}
          {m.attachments.length > 0 && <span className="text-muted"> [{m.attachments.join(", ")}]</span>}
        </li>
      ))}
    </ol>
  )
}
