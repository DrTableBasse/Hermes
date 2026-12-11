"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { ConfirmButton } from "@/components/admin/confirm-button"
import { FIELD, LABEL } from "@/components/admin/form"
import { UserSearchInput } from "@/components/admin/user-search-input"
import { FlatSection } from "@/components/admin/setting-row"
import { TabPane } from "@/components/admin/tabs"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { AdminShopItem, ShopItemInput, ShopKind, UserSearchResult } from "@/lib/api/types"

const KINDS: Record<ShopKind, string> = { title: "Titre de profil", role: "Rôle Discord", streak_shield: "Protège-série", xp_boost: "Boost d’XP ×2", voice_room: "Salon vocal (par semaine)" }
const EMPTY: ShopItemInput = {
  kind: "title", name: "", description: "", price: 100, role_id: null, duration_days: null, enabled: true,
}

const text = (e: unknown) => (e instanceof Error ? e.message : "Action impossible.")

/** Catalogue de la boutique et mouvements de pièces par le staff. */
export function ShopAdmin({ roles }: { roles: Array<{ id: string; name: string }> }) {
  const [items, setItems] = useState<AdminShopItem[]>([])
  const [form, setForm] = useState<ShopItemInput>(EMPTY)
  const [editing, setEditing] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [member, setMember] = useState<UserSearchResult | null>(null)
  const [amount, setAmount] = useState("")
  const [reason, setReason] = useState("")
  const [done, setDone] = useState<string | null>(null)
  const alert = useRef<HTMLParagraphElement>(null)

  // Le message est en haut de page, les boutons parfois bien plus bas.
  useEffect(() => {
    if (error) alert.current?.scrollIntoView?.({ block: "center" })
  }, [error])

  const load = useCallback(async () => {
    try {
      setItems((await api.shop.adminItems()).items)
    } catch (e) {
      setError(text(e))
    }
  }, [])
  useEffect(() => {
    void (async () => load())()
  }, [load])

  const set = (patch: Partial<ShopItemInput>) => setForm(f => ({ ...f, ...patch }))

  async function save(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    const data = { ...form, role_id: form.kind === "role" ? form.role_id : null }
    try {
      if (editing === null) await api.shop.createItem(data)
      else await api.shop.updateItem(editing, data)
      setForm(EMPTY)
      setEditing(null)
      await load()
    } catch (err) {
      setError(text(err))
    }
  }

  async function remove(id: number) {
    setError(null)
    try {
      await api.shop.deleteItem(id)
      await load()
    } catch (err) {
      setError(text(err))
    }
  }

  async function move(e: React.FormEvent) {
    e.preventDefault()
    if (!member) return
    setError(null)
    setDone(null)
    try {
      const r = await api.shop.pieces(String(member.user_id), Number(amount), reason.trim())
      setDone(r.applied ? `Fait. Solde de ${member.username} : ${r.balance}.` : `Impossible : solde de ${r.balance}.`)
      if (r.applied) {
        setAmount("")
        setReason("")
      }
    } catch (err) {
      setError(text(err))
    }
  }

  return (
    <>
      {error && <p ref={alert} role="alert" className="m-0 text-orange">{error}</p>}

      <TabPane id="articles">
      <FlatSection>
        <h2 className="m-0 mb-4 text-lg font-semibold">{editing === null ? "Nouvel article" : "Modifier l’article"}</h2>
        <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
          <label className={LABEL}>
            Sorte
            <select className={FIELD} value={form.kind} onChange={e => set({ kind: e.target.value as ShopKind })}>
              {Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className={LABEL}>
            Nom
            <input className={FIELD} required maxLength={60} value={form.name} onChange={e => set({ name: e.target.value })} />
          </label>
          <label className={LABEL}>
            Prix
            <input className={FIELD} type="number" required min={1} value={form.price || ""} onChange={e => set({ price: Number(e.target.value) })} />
          </label>
          {form.kind !== "streak_shield" && form.kind !== "voice_room" && (
            <label className={LABEL}>
              {form.kind === "xp_boost" ? "Durée en jours" : "Durée en jours (vide : définitif)"}
              <input className={FIELD} type="number" min={1} required={form.kind === "xp_boost"} value={form.duration_days ?? ""}
                onChange={e => set({ duration_days: e.target.value ? Number(e.target.value) : null })} />
            </label>
          )}
          {form.kind === "role" && (
            <label className={LABEL}>
              Rôle
              <select className={FIELD} required value={form.role_id ?? ""} onChange={e => set({ role_id: e.target.value || null })}>
                <option value="">Choisir…</option>
                {roles.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </label>
          )}
          <label className={`${LABEL} sm:col-span-2`}>
            Description
            <input className={FIELD} maxLength={200} value={form.description} onChange={e => set({ description: e.target.value })} />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.enabled} onChange={e => set({ enabled: e.target.checked })} />
            En vente
          </label>
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <Button type="submit">{editing === null ? "Ajouter l’article" : "Enregistrer"}</Button>
            {editing !== null && (
              <Button type="button" variant="ghost" onClick={() => { setEditing(null); setForm(EMPTY) }}>Annuler</Button>
            )}
          </div>
        </form>
      </FlatSection>

      <FlatSection>
        <h2 className="m-0 mb-3 text-lg font-semibold">Articles</h2>
        {items.length === 0 ? (
          <p className="m-0 text-sm text-muted">Aucun article.</p>
        ) : (
          <ul className="m-0 grid list-none gap-3 p-0">
            {items.map(({ id, ...item }) => (
              <li key={id} className="flex flex-wrap items-center justify-between gap-3">
                <span className="min-w-0 break-words">
                  <b>{item.name}</b>{" "}
                  <span className="text-sm text-muted">
                    {KINDS[item.kind]} · {item.price} pièces{item.duration_days ? ` · ${item.duration_days} j` : ""}
                    {item.enabled ? "" : " · retiré de la vente"}
                  </span>
                </span>
                <span className="flex gap-2">
                  <Button variant="ghost" size="sm" onClick={() => { setEditing(id); setForm(item) }}>Modifier</Button>
                  <ConfirmButton question={`Supprimer « ${item.name} » ?`} onConfirm={() => remove(id)}>
                    Supprimer
                  </ConfirmButton>
                </span>
              </li>
            ))}
          </ul>
        )}
      </FlatSection>
      </TabPane>

      <TabPane id="pieces">
      <FlatSection>
        <h2 className="m-0 mb-4 text-lg font-semibold">Pièces d’un membre</h2>
        <form onSubmit={move} className="grid gap-4">
          <UserSearchInput selected={member} onSelect={setMember} onClear={() => setMember(null)} />
          <label className={LABEL}>
            Montant (négatif pour retirer)
            <input className={FIELD} type="number" required value={amount} onChange={e => setAmount(e.target.value)} />
          </label>
          <label className={LABEL}>
            Motif
            <input className={FIELD} required maxLength={200} value={reason} onChange={e => setReason(e.target.value)} />
          </label>
          <div>
            <Button type="submit" disabled={!member || !Number(amount) || !reason.trim()}>Appliquer</Button>
          </div>
          {done && <p role="status" className="m-0 text-sm">{done}</p>}
        </form>
      </FlatSection>
      </TabPane>
    </>
  )
}
