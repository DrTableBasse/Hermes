"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import { botActionErrorText, type Feedback } from "./form"
import { FlatSection } from "./setting-row"

/** Administrateurs : une alerte d'essai par le webhook, dans le salon des vraies alertes, sans ping. */
export function AlertTest() {
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function send() {
    setBusy(true)
    setFeedback(null)
    try {
      setFeedback({ kind: "ok", text: (await api.admin.testAlert()).message })
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <FlatSection aria-labelledby="alert-test">
      <h2 id="alert-test" className="m-0 mb-1 text-lg font-semibold">
        Alertes techniques
      </h2>
      <p className="m-0 mb-3 text-sm text-muted">
        Vérifie que les alertes de panne arrivent bien : un message d’essai part par le webhook, sans ping.
      </p>
      <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void send()}>
        {busy ? "Envoi…" : "Envoyer une alerte d’essai"}
      </Button>
      {feedback && (
        <p role={feedback.kind === "ok" ? "status" : "alert"} className={feedback.kind === "ok" ? "mb-0 mt-2 text-sm text-green" : "mb-0 mt-2 text-sm text-orange"}>
          {feedback.text}
        </p>
      )}
    </FlatSection>
  )
}
