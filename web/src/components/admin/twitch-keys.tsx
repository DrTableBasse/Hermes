"use client"

import { useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { TwitchStatus } from "@/lib/api/types"
import { botActionErrorText, FIELD, LABEL, type Feedback } from "./form"
import { ConfirmButton } from "./confirm-button"

function describe(status: TwitchStatus): string {
  if (status.source === "env") return "Clés lues dans le fichier du serveur (.env)."
  if (status.source !== "site") return "Non configuré : les alertes Twitch sont à l’arrêt."
  const date = status.updated_at
    ? ` le ${new Date(status.updated_at).toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" })}`
    : ""
  return `Configuré${date}.`
}

/** Clés de l'application Twitch : le secret part vers le bot et ne revient jamais à l'écran. */
export function TwitchKeys({ initial }: { initial: TwitchStatus }) {
  const [status, setStatus] = useState(initial)
  const [clientId, setClientId] = useState(initial.client_id ?? "")
  const [secret, setSecret] = useState("")
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const ready = clientId.trim() !== "" && secret.trim() !== ""

  async function run(action: () => Promise<TwitchStatus>, done: string) {
    setBusy(true)
    setFeedback(null)
    try {
      setStatus(await action())
      setSecret("")
      setFeedback({ kind: "ok", text: done })
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
    } finally {
      setBusy(false)
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (busy || !ready) return
    const id = clientId.trim()
    void run(async () => {
      await api.admin.putTwitchKeys(id, secret.trim())
      return { source: "site", client_id: id, updated_at: new Date().toISOString() }
    }, "Clés acceptées par Twitch et enregistrées.")
  }

  // Après effacement, le bot peut retomber sur les clés du .env : on relit l'état au lieu de le supposer.
  const clear = () =>
    run(async () => {
      await api.admin.clearTwitchKeys()
      const next = await api.admin.twitchStatus()
      setClientId(next.client_id ?? "")
      return next
    }, "Clés effacées du site.")

  return (
    <Panel as="section" aria-labelledby="twitch-title" className="grid content-start gap-4">
      <h2 id="twitch-title" className="m-0 font-display text-xl font-semibold">
        Alertes Twitch
      </h2>
      <p className="m-0 text-sm text-muted">
        Clés de l’application créée sur dev.twitch.tv. {describe(status)}
      </p>
      <form onSubmit={onSubmit} className="grid gap-3">
        <label className="grid gap-1">
          <span className={LABEL}>ID client</span>
          <input
            className={FIELD}
            value={clientId}
            onChange={e => setClientId(e.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
        </label>
        <label className="grid gap-1">
          <span className={LABEL}>Secret</span>
          <input
            className={FIELD}
            type="password"
            value={secret}
            onChange={e => setSecret(e.target.value)}
            autoComplete="new-password"
            placeholder={status.source === "site" ? "Enregistré (jamais réaffiché)" : ""}
          />
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={busy || !ready}>
            Enregistrer
          </Button>
          {status.source === "site" && (
            <ConfirmButton question="Effacer les clés Twitch ?" confirmLabel="Effacer" onConfirm={clear} disabled={busy}>
              Effacer
            </ConfirmButton>
          )}
        </div>
        <p role="status" className={`m-0 text-sm ${feedback?.kind === "error" ? "text-orange" : "text-msg"}`}>
          {feedback?.text}
        </p>
      </form>
    </Panel>
  )
}
