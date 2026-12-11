"use client"

import Link from "next/link"
import { useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { StreamAlerts as Data } from "@/lib/api/types"
import { CheckButton } from "./check-button"
import { ConfirmButton } from "./confirm-button"
import { botActionErrorText, FIELD, LABEL, type Feedback } from "./form"
import { FlatSection } from "./setting-row"

const since = (date: string | null) =>
  date ? ` le ${new Date(date).toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" })}` : ""

/**
 * Clés Twitch et YouTube : rendu pour les seuls administrateurs (web-api refuse les autres). Un secret part vers le
 * bot et ne revient jamais à l'écran. Les fiches des streamers se règlent sur /admin/streamers.
 */
export function StreamKeys({ initial }: { initial: Data }) {
  const [data, setData] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  const [clientId, setClientId] = useState(initial.twitch.client_id ?? "")
  const [secret, setSecret] = useState("")
  const [youtubeKey, setYoutubeKey] = useState("")

  /** Après chaque action réussie, l'état est relu : l'écran ne suppose rien. */
  async function run(action: () => Promise<unknown>, done: string, after?: () => void) {
    if (busy) return
    setBusy(true)
    setFeedback(null)
    try {
      await action()
      after?.()
      setFeedback({ kind: "ok", text: done })
    } catch (e) {
      setFeedback({ kind: "error", text: botActionErrorText(e) })
      setBusy(false)
      return
    }
    try {
      setData(await api.admin.streamAlerts())
    } catch {
      // L'action a réussi : ne pas la faire passer pour un échec.
      setFeedback({ kind: "ok", text: `${done} Recharge la page pour voir l’état à jour.` })
    } finally {
      setBusy(false)
    }
  }

  const submit = (action: () => void) => (e: FormEvent) => {
    e.preventDefault()
    action()
  }

  return (
    <FlatSection aria-labelledby="stream-keys-title" className="grid content-start gap-5">
      <div className="grid gap-1">
        <h2 id="stream-keys-title" className="m-0 font-display text-xl font-semibold">
          Clés Twitch et YouTube
        </h2>
        <p className="m-0 text-sm text-muted">
          Réservé aux administrateurs. Les streamers et leurs annonces se règlent sur la{" "}
          <Link href="/admin/streamers" className="text-msg underline">
            page Streamers
          </Link>
          .
        </p>
      </div>

      <p role="status" className={`m-0 text-sm ${feedback?.kind === "error" ? "text-orange" : "text-msg"}`}>
        {feedback?.text}
      </p>

      <form
        aria-label="Clés Twitch"
        className="grid gap-3"
        onSubmit={submit(() => {
          if (!clientId.trim() || !secret.trim()) return
          void run(
            () => api.admin.putTwitchKeys(clientId.trim(), secret.trim()),
            "Clés acceptées par Twitch et enregistrées.",
            () => setSecret(""),
          )
        })}
      >
        <h3 className="m-0 font-semibold">Clés Twitch</h3>
        <p className="m-0 text-sm text-muted">
          Application créée sur dev.twitch.tv.{" "}
          {data.twitch.configured ? `Configuré${since(data.twitch.updated_at)}.` : "Non configuré : pas d’alerte Twitch."}
        </p>
        <label className="grid gap-1">
          <span className={LABEL}>ID client</span>
          <input className={FIELD} value={clientId} onChange={e => setClientId(e.target.value)} autoComplete="off" spellCheck={false} />
        </label>
        <label className="grid gap-1">
          <span className={LABEL}>Secret</span>
          <input
            className={FIELD}
            type="password"
            value={secret}
            onChange={e => setSecret(e.target.value)}
            autoComplete="new-password"
            placeholder={data.twitch.configured ? "Enregistré (jamais réaffiché)" : ""}
          />
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={busy || !clientId.trim() || !secret.trim()}>
            Enregistrer les clés Twitch
          </Button>
          {data.twitch.configured && (
            <ConfirmButton
              question="Effacer les clés Twitch ?"
              confirmLabel="Effacer"
              disabled={busy}
              onConfirm={() => run(() => api.admin.clearTwitchKeys(), "Clés Twitch effacées.", () => setClientId(""))}
            >
              Effacer
            </ConfirmButton>
          )}
        </div>
        {data.twitch.configured && (
          <CheckButton
            key={data.twitch.updated_at}
            target="keys:twitch"
            name="Clés Twitch enregistrées"
            disabled={secret.trim() !== "" || clientId.trim() !== (data.twitch.client_id ?? "")}
          />
        )}
      </form>

      <form
        aria-label="Clé YouTube"
        className="grid gap-3 border-t border-line pt-4"
        onSubmit={submit(() => {
          if (!youtubeKey.trim()) return
          void run(
            () => api.admin.putYoutubeKey(youtubeKey.trim()),
            "Clé acceptée par YouTube et enregistrée.",
            () => setYoutubeKey(""),
          )
        })}
      >
        <h3 className="m-0 font-semibold">Clé YouTube (facultative)</h3>
        <p className="m-0 text-sm text-muted">
          Sert seulement à accepter un @pseudo. {data.youtube.configured ? `Configurée${since(data.youtube.updated_at)}.` : "Non configurée."}
        </p>
        <label className="grid gap-1">
          <span className={LABEL}>Clé d’API</span>
          <input
            className={FIELD}
            type="password"
            value={youtubeKey}
            onChange={e => setYoutubeKey(e.target.value)}
            autoComplete="new-password"
            placeholder={data.youtube.configured ? "Enregistrée (jamais réaffichée)" : ""}
          />
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={busy || !youtubeKey.trim()}>
            Enregistrer la clé YouTube
          </Button>
          {data.youtube.configured && (
            <ConfirmButton
              question="Effacer la clé YouTube ?"
              confirmLabel="Effacer"
              disabled={busy}
              onConfirm={() => run(() => api.admin.clearYoutubeKey(), "Clé YouTube effacée.")}
            >
              Effacer
            </ConfirmButton>
          )}
        </div>
        {data.youtube.configured && (
          <CheckButton key={data.youtube.updated_at} target="keys:youtube" name="Clé YouTube enregistrée" disabled={youtubeKey.trim() !== ""} />
        )}
      </form>
    </FlatSection>
  )
}
