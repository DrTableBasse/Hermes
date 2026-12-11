"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { CheckResult } from "@/lib/api/types"
import { adminErrorText } from "./form"

type Props = {
  target: string
  /** Ce qui est vérifié (« Salon d’accueil ») : distingue les boutons pour les lecteurs d'écran. */
  name: string
  /** Champ modifié et pas encore enregistré : la vérification porte sur la valeur enregistrée. */
  disabled?: boolean
}

/** « Vérifier » : rien n'est envoyé ni écrit ; le résultat s'affiche dessous. Donner `key` la valeur enregistrée. */
export function CheckButton({ target, name, disabled = false }: Props) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CheckResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function check() {
    setBusy(true)
    setResult(null)
    setError(null)
    try {
      setResult(await api.admin.check(target))
    } catch (e) {
      setError(adminErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid w-full gap-1 text-sm">
      <div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-description={name}
          disabled={busy || disabled}
          title={disabled ? "Enregistre d’abord : la vérification porte sur la valeur enregistrée." : undefined}
          onClick={() => void check()}
        >
          {busy ? "Vérification…" : "Vérifier"}
        </Button>
      </div>
      {error && !disabled && (
        <p role="alert" className="m-0 text-orange">
          {error}
        </p>
      )}
      {result && !disabled && (
        <div role="status" className="grid gap-1">
          {result.status === "ok" && <p className="m-0 text-green">Tout est en ordre.</p>}
          {result.problems.map(p => (
            <p key={p} className="m-0 text-orange">
              {p}
            </p>
          ))}
          {result.notes.map(n => (
            <p key={n} className="m-0 text-muted">
              {n}
            </p>
          ))}
        </div>
      )}
    </div>
  )
}
