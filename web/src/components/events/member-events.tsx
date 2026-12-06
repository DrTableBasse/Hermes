"use client"

import { useRouter } from "next/navigation"
import { useEffect, useRef, useState } from "react"
import { ConfirmButton } from "@/components/admin/confirm-button"
import { FIELD, LABEL, botActionErrorText, type Feedback } from "@/components/admin/form"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { CommunityEvent, CommunityEventOptions } from "@/lib/api/types"
import { EMPTY_EVENT_FORM, type EventForm, changedFields, formOf, inputOf } from "@/lib/community-events"

const RULES =
  "Au plus 4 h. Pas de lien ni d’invitation dans le titre et la description. Les limites par semaine et par jour sont vérifiées à l’envoi."

type FormProps = {
  options: CommunityEventOptions
  initial: EventForm
  submitLabel: string
  busy: boolean
  onSubmit: (form: EventForm) => void
  onAbort: () => void
}

function Fields({ options, initial, submitLabel, busy, onSubmit, onAbort }: FormProps) {
  const [form, setForm] = useState<EventForm>(initial)
  const set = (key: keyof EventForm) => (e: { target: { value: string } }) => setForm(f => ({ ...f, [key]: e.target.value }))
  // Le formulaire apparaît à l'ouverture : le clavier arrive directement sur le titre.
  const titleRef = useRef<HTMLInputElement>(null)
  useEffect(() => titleRef.current?.focus(), [])
  return (
    <form
      className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2"
      onSubmit={e => {
        e.preventDefault()
        onSubmit(form)
      }}
    >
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
        <input className={FIELD} type="number" min={15} max={options.max_minutes} required value={form.minutes} onChange={set("minutes")} />
      </label>
      <label className={LABEL}>
        Jeu (facultatif)
        <select className={FIELD} value={form.game} onChange={set("game")}>
          <option value="">Aucun</option>
          {options.games.map(g => (
            <option key={g.key} value={g.key}>{g.name}</option>
          ))}
        </select>
      </label>
      <label className={LABEL}>
        Places (vide : sans limite)
        <input className={FIELD} type="number" min={1} max={99} value={form.capacity} onChange={set("capacity")} />
      </label>
      <p className="m-0 text-sm text-muted sm:col-span-2">{RULES}</p>
      <div className="flex flex-wrap gap-2 sm:col-span-2">
        <Button type="submit" disabled={busy}>{submitLabel}</Button>
        <Button variant="ghost" onClick={onAbort}>Fermer</Button>
      </div>
    </form>
  )
}

function Message({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  return (
    <p role={feedback.kind === "error" ? "alert" : "status"} className={feedback.kind === "error" ? "m-0 text-orange" : "m-0 text-green"}>
      {feedback.text}
    </p>
  )
}

/** « Proposer un événement » : tout membre connecté ; limites et filtre appliqués par le bot. */
export function ProposeEvent() {
  const router = useRouter()
  const [options, setOptions] = useState<CommunityEventOptions | null>(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function show() {
    setFeedback(null)
    try {
      setOptions(await api.communityEvents.options())
      setOpen(true)
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    }
  }

  async function submit(form: EventForm) {
    setBusy(true)
    setFeedback(null)
    try {
      await api.communityEvents.create(inputOf(form))
      setOpen(false)
      setFeedback({ kind: "ok", text: "Événement publié." })
      router.refresh()
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4">
      {!open && <div><Button onClick={show}>Proposer un événement</Button></div>}
      <Message feedback={feedback} />
      {open && options && !options.can_create && (
        <p className="m-0 text-muted">La création d’événements par les membres est fermée pour l’instant.</p>
      )}
      {open && options?.can_create && (
        <Panel>
          <h2 className="mt-0 mb-4 text-lg font-semibold">Nouvel événement</h2>
          <Fields options={options} initial={EMPTY_EVENT_FORM} submitLabel="Publier l’événement" busy={busy} onSubmit={submit} onAbort={() => setOpen(false)} />
        </Panel>
      )}
    </div>
  )
}

/** Modifier ou annuler son propre événement (le staff passe par /admin/evenements). */
export function OrganizerActions({ event }: { event: CommunityEvent }) {
  const router = useRouter()
  const [options, setOptions] = useState<CommunityEventOptions | null>(null)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function edit() {
    setFeedback(null)
    try {
      setOptions(await api.communityEvents.options())
      setEditing(true)
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    }
  }

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true)
    setFeedback(null)
    try {
      await action()
      setEditing(false)
      setFeedback({ kind: "ok", text: done })
      router.refresh()
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-3">
      {!editing && (
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={edit}>Modifier</Button>
          <ConfirmButton
            question="Annuler cet événement et prévenir les inscrits ?"
            onConfirm={async () => { await run(() => api.communityEvents.cancel(event.id), "Événement annulé.") }}
          >
            Annuler l’événement
          </ConfirmButton>
        </div>
      )}
      <Message feedback={feedback} />
      {editing && options && (
        <Fields
          options={{ ...options, max_minutes: 240 }}
          initial={formOf(event)}
          submitLabel="Enregistrer les changements"
          busy={busy}
          onSubmit={form => void run(() => api.communityEvents.update(event.id, changedFields(inputOf(formOf(event)), inputOf(form))), "Événement modifié.")}
          onAbort={() => setEditing(false)}
        />
      )}
    </div>
  )
}
