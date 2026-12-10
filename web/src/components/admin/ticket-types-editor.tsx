"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import type { AdminTicketType, TicketTypeField, TicketTypeInput } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { ConfirmButton } from "./confirm-button"
import { FIELD, LABEL, adminErrorText } from "./form"

const MAX_FIELDS = 5
const SLUG_RE = /^[a-z0-9-]{1,30}$/
const PREFIX_RE = /^[a-z0-9-]{1,20}$/
const CARD = "rounded-[20px] border border-line bg-[rgb(19_22_42/0.92)] p-5"

type Draft = { id: number | null; slug: string; input: TicketTypeInput }

const emptyField = (): TicketTypeField => ({ label: "", required: false, long: false, placeholder: null })

const toDraft = (t: AdminTicketType): Draft => ({
  id: t.id,
  slug: t.slug,
  input: {
    label: t.label, emoji: t.emoji, description: t.description, prefix: t.prefix,
    position: t.position, enabled: t.enabled, fields: t.fields.map(f => ({ ...f })),
  },
})

const newDraft = (position: number): Draft => ({
  id: null,
  slug: "",
  input: { label: "", emoji: "📝", description: "", prefix: "", position, enabled: true, fields: [emptyField()] },
})

function validate(d: Draft): string | null {
  if (d.id === null && !SLUG_RE.test(d.slug)) return "Identifiant invalide : lettres minuscules, chiffres et tirets (30 au plus)."
  if (!d.input.label.trim()) return "Le nom du type est obligatoire."
  if (d.input.fields.length === 0) return "Un type doit avoir au moins un champ."
  if (d.input.fields.some(f => !f.label.trim())) return "Chaque champ doit avoir un nom."
  return null
}

function TypeForm({ draft, onChange, onSave, onDelete, busy }: {
  draft: Draft
  onChange: (d: Draft) => void
  onSave: () => void
  onDelete?: () => void
  busy: boolean
}) {
  const isNew = draft.id === null
  const name = isNew ? "Nouveau type" : `Type ${draft.input.label || draft.slug}`
  const set = (patch: Partial<TicketTypeInput>) => onChange({ ...draft, input: { ...draft.input, ...patch } })
  const setField = (i: number, patch: Partial<TicketTypeField>) =>
    set({ fields: draft.input.fields.map((f, j) => (j === i ? { ...f, ...patch } : f)) })
  const key = draft.id ?? "new"

  return (
    <div role="group" aria-label={name} className={cn(CARD, "grid gap-4")}>
      <div className="grid gap-3 sm:grid-cols-2">
        {isNew && (
          <div>
            <label htmlFor={`t-${key}-slug`} className={LABEL}>Identifiant</label>
            <input id={`t-${key}-slug`} value={draft.slug} maxLength={30} className={cn(FIELD, "mt-1.5 font-mono")}
              onChange={e => onChange({ ...draft, slug: e.target.value, input: { ...draft.input, prefix: draft.input.prefix || e.target.value.slice(0, 20) } })} />
          </div>
        )}
        <div>
          <label htmlFor={`t-${key}-label`} className={LABEL}>Nom</label>
          <input id={`t-${key}-label`} value={draft.input.label} maxLength={45} className={cn(FIELD, "mt-1.5")}
            onChange={e => set({ label: e.target.value })} />
        </div>
        <div>
          <label htmlFor={`t-${key}-emoji`} className={LABEL}>Emoji</label>
          <input id={`t-${key}-emoji`} value={draft.input.emoji} maxLength={16} className={cn(FIELD, "mt-1.5")}
            onChange={e => set({ emoji: e.target.value })} />
        </div>
        <div>
          <label htmlFor={`t-${key}-desc`} className={LABEL}>Description (100 caractères)</label>
          <input id={`t-${key}-desc`} value={draft.input.description} maxLength={100} className={cn(FIELD, "mt-1.5")}
            onChange={e => set({ description: e.target.value })} />
        </div>
        <div>
          <label htmlFor={`t-${key}-prefix`} className={LABEL}>Préfixe du salon</label>
          <input id={`t-${key}-prefix`} value={draft.input.prefix} maxLength={20} className={cn(FIELD, "mt-1.5 font-mono")}
            onChange={e => set({ prefix: e.target.value })} />
        </div>
        <div>
          <label htmlFor={`t-${key}-pos`} className={LABEL}>Position</label>
          <input id={`t-${key}-pos`} type="number" min={0} max={1000} value={draft.input.position} className={cn(FIELD, "mt-1.5")}
            onChange={e => set({ position: Number(e.target.value) || 0 })} />
        </div>
      </div>
      <label className="flex items-center gap-2 text-sm font-semibold">
        <input type="checkbox" checked={draft.input.enabled} onChange={e => set({ enabled: e.target.checked })} />
        Actif
      </label>

      <fieldset className="m-0 grid gap-3 border-0 p-0">
        <legend className={LABEL}>Champs du formulaire ({draft.input.fields.length}/{MAX_FIELDS})</legend>
        {draft.input.fields.map((f, i) => (
          <div key={i} className="grid gap-2 rounded-xl border border-line p-3 sm:grid-cols-[1fr_1fr_auto]">
            <input aria-label="Nom du champ" value={f.label} maxLength={45} placeholder="Nom du champ" className={FIELD}
              onChange={e => setField(i, { label: e.target.value })} />
            <input aria-label="Indication" value={f.placeholder ?? ""} maxLength={100} placeholder="Indication (facultatif)" className={FIELD}
              onChange={e => setField(i, { placeholder: e.target.value || null })} />
            <Button type="button" variant="ghost" size="sm" onClick={() => set({ fields: draft.input.fields.filter((_, j) => j !== i) })}>
              Retirer le champ
            </Button>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={f.required} onChange={e => setField(i, { required: e.target.checked })} />
              Obligatoire
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={f.long} onChange={e => setField(i, { long: e.target.checked })} />
              Texte long
            </label>
          </div>
        ))}
        {draft.input.fields.length < MAX_FIELDS && (
          <div>
            <Button type="button" variant="ghost" size="sm" onClick={() => set({ fields: [...draft.input.fields, emptyField()] })}>
              Ajouter un champ
            </Button>
          </div>
        )}
      </fieldset>

      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" disabled={busy} onClick={onSave}>
          {isNew ? "Créer" : "Enregistrer"}
        </Button>
        {onDelete && (
          <ConfirmButton question="Supprimer ce type définitivement ?" disabled={busy} onConfirm={onDelete}>
            Supprimer
          </ConfirmButton>
        )}
      </div>
    </div>
  )
}

/** Éditeur des types de tickets (`/tickets/admin/types`) : le panneau Discord et le site les reprennent tels quels. */
export function TicketTypesEditor({ types: initial }: { types: AdminTicketType[] | null }) {
  const [drafts, setDrafts] = useState<Draft[]>((initial ?? []).map(toDraft))
  const [creating, setCreating] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (initial === null) {
    return <p className="m-0 text-sm text-muted">Les types de tickets sont injoignables pour l’instant. {CRASH_MESSAGE}</p>
  }

  const panelText = (ok: boolean) =>
    ok ? "Enregistré : le panneau Discord est à jour." : "Enregistré, mais le panneau Discord n’a pas pu être mis à jour : utilise « Mettre à jour le panneau »."

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    setInfo(null)
    try {
      await action()
    } catch (e) {
      setError(adminErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  const reload = async () => setDrafts((await api.admin.ticketTypes()).types.map(toDraft))

  const save = (d: Draft) => {
    const problem = validate(d)
    if (problem) return setError(problem)
    if (!PREFIX_RE.test(d.input.prefix)) return setError("Préfixe invalide : lettres minuscules, chiffres et tirets (20 au plus).")
    return run(async () => {
      const result =
        d.id === null
          ? await api.admin.createTicketType({ ...d.input, slug: d.slug })
          : await api.admin.updateTicketType(d.id, d.input)
      if (d.id === null) setCreating(null)
      await reload()
      setInfo(panelText(result.panel_refreshed))
    })
  }

  const remove = (d: Draft) =>
    run(async () => {
      const result = await api.admin.deleteTicketType(d.id as number)
      setDrafts(list => list.filter(x => x.id !== d.id))
      setInfo(result.panel_refreshed ? "Type supprimé : le panneau Discord est à jour." : "Type supprimé, mais le panneau Discord n’a pas pu être mis à jour.")
    })

  const refresh = () =>
    run(async () => {
      const { panel_refreshed } = await api.admin.refreshTicketPanel()
      setInfo(panel_refreshed ? "Le panneau Discord est à jour." : "Le panneau n’a pas pu être mis à jour (salon ou droits manquants).")
    })

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" disabled={busy || creating !== null} onClick={() => setCreating(newDraft(drafts.length + 1))}>
          Nouveau type
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={refresh}>
          Mettre à jour le panneau Discord
        </Button>
      </div>
      {error && <p role="alert" className="m-0 text-sm text-orange">{error}</p>}
      {info && <p role="status" className="m-0 text-sm text-green">{info}</p>}
      {creating && (
        <TypeForm draft={creating} busy={busy} onChange={setCreating} onSave={() => save(creating)} />
      )}
      {drafts.map(d => (
        <TypeForm
          key={d.id}
          draft={d}
          busy={busy}
          onChange={next => setDrafts(list => list.map(x => (x.id === d.id ? next : x)))}
          onSave={() => save(d)}
          onDelete={() => remove(d)}
        />
      ))}
    </div>
  )
}
