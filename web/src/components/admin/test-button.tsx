"use client"

import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { TestStatus } from "@/lib/api/types"
import { botActionErrorText, type Feedback } from "./form"

/** À émettre quand le salon d'essai ou les rôles du staff changent : les boutons relisent son état. */
export const TEST_CHANNEL_CHANGED = "hermes:salon-essai"

let pending: Promise<TestStatus> | null = null

// Posé avant les écouteurs des boutons : après un changement, la lecture déjà partie ne vaut plus rien.
if (typeof window !== "undefined") window.addEventListener(TEST_CHANNEL_CHANGED, () => (pending = null))

/** Un seul appel pour tous les boutons montés ensemble. */
function loadStatus(): Promise<TestStatus> {
  if (pending) return pending
  const call: Promise<TestStatus> = Promise.resolve()
    .then(() => api.admin.testStatus())
    .finally(() => {
      if (pending === call) pending = null
    })
  return (pending = call)
}

type Props = {
  target: string
  /** Ce qui est essayé (« Message de bienvenue »), pour les lecteurs d'écran. */
  name: string
  label?: string
  /** Modification pas encore enregistrée : l'essai montre ce qui est enregistré. */
  disabled?: boolean
  /** Second bouton d'une même ligne : la raison du blocage est déjà écrite par le premier. */
  quiet?: boolean
}

/** « Envoyer un essai » : le message réel, avec des valeurs d'exemple, dans le salon d'essai du staff, sans mention. */
export function TestButton({ target, name, label = "Envoyer un essai", disabled = false, quiet = false }: Props) {
  // `undefined` : en cours de lecture ; `null` : illisible (le bot refusera lui-même s'il le faut).
  const [status, setStatus] = useState<TestStatus | null | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  useEffect(() => {
    let alive = true
    let last = 0
    const read = () => {
      const turn = ++last
      return loadStatus().then(
        s => alive && turn === last && setStatus(s ?? null),
        () => alive && turn === last && setStatus(null),
      )
    }
    void read()
    window.addEventListener(TEST_CHANNEL_CHANGED, read)
    return () => {
      alive = false
      window.removeEventListener(TEST_CHANNEL_CHANGED, read)
    }
  }, [])

  const blocked = status === undefined || status?.ready === false

  async function send() {
    setBusy(true)
    setFeedback(null)
    try {
      setFeedback({ kind: "ok", text: (await api.admin.sendTest(target)).message })
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-1 text-sm">
      <div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-description={name}
          disabled={busy || disabled || blocked}
          title={disabled ? "Enregistre d’abord : l’essai montre ce qui est enregistré." : undefined}
          onClick={() => void send()}
        >
          {busy ? "Envoi…" : label}
        </Button>
      </div>
      {!quiet && status?.ready === false && <p className="m-0 text-muted">{status.reason}</p>}
      {feedback && (
        <p role={feedback.kind === "ok" ? "status" : "alert"} className={feedback.kind === "ok" ? "m-0 text-green" : "m-0 text-orange"}>
          {feedback.text}
        </p>
      )}
    </div>
  )
}
