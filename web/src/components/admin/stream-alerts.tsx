"use client"

import { useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { api } from "@/lib/api/client"
import type { DiscordChannel, DiscordRole, StreamAlerts as Data } from "@/lib/api/types"
import { ConfirmButton } from "./confirm-button"
import { botActionErrorText, FIELD, LABEL, type Feedback } from "./form"

const PLATFORMS = { twitch: "Twitch", youtube: "YouTube" } as const

const since = (date: string | null) =>
  date ? ` le ${new Date(date).toLocaleDateString("fr-FR", { timeZone: "Europe/Paris" })}` : ""

type Props = {
  initial: Data
  /** `null` : Hermes muet, on saisit alors les identifiants à la main. */
  channels: DiscordChannel[] | null
  roles: DiscordRole[] | null
}

/**
 * Alertes Twitch et YouTube et leurs clés : rendu pour les seuls administrateurs (web-api refuse les autres).
 * Un secret part vers le bot et ne revient jamais à l'écran.
 */
export function StreamAlerts({ initial, channels, roles }: Props) {
  const [data, setData] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  const [platform, setPlatform] = useState<"twitch" | "youtube">("twitch")
  const [channel, setChannel] = useState("")
  const [target, setTarget] = useState("")
  const [role, setRole] = useState("")

  const [clientId, setClientId] = useState(initial.twitch.client_id ?? "")
  const [secret, setSecret] = useState("")
  const [youtubeKey, setYoutubeKey] = useState("")

  const textChannels = channels?.filter(c => c.type === "text") ?? null
  const channelName = (id: string) => `#${channels?.find(c => c.id === id)?.name ?? id}`
  const roleName = (id: string) => `@${roles?.find(r => r.id === id)?.name ?? id}`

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
    <Panel as="section" aria-labelledby="stream-title" className="grid content-start gap-5">
      <div className="grid gap-1">
        <h2 id="stream-title" className="m-0 font-display text-xl font-semibold">
          Alertes Twitch et YouTube
        </h2>
        <p className="m-0 text-sm text-muted">Réservé aux administrateurs.</p>
      </div>

      <p role="status" className={`m-0 text-sm ${feedback?.kind === "error" ? "text-orange" : "text-msg"}`}>
        {feedback?.text}
      </p>

      {data.alerts.length === 0 ? (
        <p className="m-0 text-sm text-muted">Aucune alerte.</p>
      ) : (
        <ul className="m-0 grid list-none gap-2 p-0">
          {data.alerts.map(a => (
            <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2">
              <span className="text-sm break-all">
                {PLATFORMS[a.platform]} · <strong>{a.name}</strong> → {channelName(a.channel_id)}
                {a.role_id ? ` · ${roleName(a.role_id)}` : ""}
              </span>
              <ConfirmButton
                question={`Retirer l’alerte ${a.name} ?`}
                confirmLabel="Retirer"
                disabled={busy}
                onConfirm={() => run(() => api.admin.removeStreamAlert(a.id), "Alerte retirée.")}
              >
                Retirer
              </ConfirmButton>
            </li>
          ))}
        </ul>
      )}

      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={submit(() => {
          if (!channel.trim() || !target) return
          void run(
            () =>
              api.admin.addStreamAlert({
                platform,
                channel: channel.trim(),
                discord_channel_id: target,
                role_id: role || null,
              }),
            "Alerte ajoutée.",
            () => setChannel(""),
          )
        })}
      >
        <label className="grid gap-1">
          <span className={LABEL}>Plateforme</span>
          <select className={FIELD} value={platform} onChange={e => setPlatform(e.target.value as "twitch" | "youtube")}>
            <option value="twitch">Twitch</option>
            <option value="youtube">YouTube</option>
          </select>
        </label>
        <label className="grid gap-1">
          <span className={LABEL}>Chaîne</span>
          <input
            className={FIELD}
            value={channel}
            onChange={e => setChannel(e.target.value)}
            placeholder={platform === "twitch" ? "pseudo Twitch" : "youtube.com/channel/UC…"}
            maxLength={200}
            spellCheck={false}
          />
        </label>
        <label className="grid gap-1">
          <span className={LABEL}>Salon de l’annonce</span>
          {textChannels ? (
            <select className={FIELD} value={target} onChange={e => setTarget(e.target.value)}>
              <option value="">— Choisir —</option>
              {textChannels.map(c => (
                <option key={c.id} value={c.id}>
                  #{c.name}
                </option>
              ))}
            </select>
          ) : (
            <input className={FIELD} value={target} onChange={e => setTarget(e.target.value)} inputMode="numeric" />
          )}
        </label>
        <label className="grid gap-1">
          <span className={LABEL}>Rôle à mentionner</span>
          <select className={FIELD} value={role} onChange={e => setRole(e.target.value)}>
            <option value="">Aucun</option>
            {roles?.map(r => (
              <option key={r.id} value={r.id}>
                @{r.name}
              </option>
            ))}
          </select>
        </label>
        <div>
          <Button type="submit" size="sm" disabled={busy || !channel.trim() || !target}>
            Ajouter l’alerte
          </Button>
        </div>
      </form>

      <form
        aria-label="Clés Twitch"
        className="grid gap-3 border-t border-line pt-4"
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
      </form>
    </Panel>
  )
}
