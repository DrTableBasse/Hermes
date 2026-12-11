"use client"

import { useEffect, useState } from "react"
import { SimulationPanel } from "@/components/admin/simulation"
import { api } from "@/lib/api/client"

/** Simulation d'achat : la liste des articles est relue à l'ouverture de la page. */
export function PurchaseSimulation() {
  const [items, setItems] = useState<{ value: string; label: string }[] | null>(null)

  useEffect(() => {
    let alive = true
    api.shop.adminItems().then(
      r => alive && setItems(r.items.map(i => ({ value: String(i.id), label: i.name }))),
      () => alive && setItems([]),
    )
    return () => {
      alive = false
    }
  }, [])

  if (!items) return <p className="m-0 text-sm text-muted">Lecture des articles…</p>
  if (items.length === 0) return <p className="m-0 text-sm text-muted">Aucun article à simuler.</p>
  return <SimulationPanel kind="purchase" label="Article" targets={items} />
}
