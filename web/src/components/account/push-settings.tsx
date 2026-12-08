"use client"

import { useEffect, useId, useState, useSyncExternalStore } from "react"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"
import { ApiError, api } from "@/lib/api/client"
import type { Game, PushConfig, PushPreferences } from "@/lib/api/types"
import { cn } from "@/lib/cn"
import { checkAvailability, hasLocalSubscription, subscribeThisDevice, unsubscribeThisDevice, type Availability } from "@/lib/push"

type Choices = Pick<PushPreferences, "lfg" | "lfg_games" | "bell" | "alerts">

const noSubscription = () => () => {}

function Check({
  label,
  checked,
  onChange,
  hint,
  disabled,
}: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  hint?: string
  disabled?: boolean
}) {
  const id = useId()
  return (
    <div className={cn("flex items-start gap-3 text-sm", disabled && "opacity-60")}>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={e => onChange(e.target.checked)}
        className="mt-0.5 size-4 flex-none accent-violet"
      />
      <div className="grid gap-0.5">
        <label htmlFor={id} className="font-semibold text-fg">
          {label}
        </label>
        {hint && (
          <span id={`${id}-hint`} className="text-muted">
            {hint}
          </span>
        )}
      </div>
    </div>
  )
}

/** Page « Notifications » : appareil, choix du membre (annonces par jeu, cloche, alertes admin). */
export function PushSettings({ games }: { games: Game[] }) {
  // Lu côté navigateur seulement : `null` pendant le rendu serveur et l'hydratation.
  const availability = useSyncExternalStore<Availability | null>(noSubscription, checkAvailability, () => null)
  const [config, setConfig] = useState<PushConfig | null>(null)
  const [prefs, setPrefs] = useState<PushPreferences | null>(null)
  const [needsLogin, setNeedsLogin] = useState(false)
  const [local, setLocal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const found = checkAvailability()
    void (async () => {
      try {
        const [cfg, p, sub] = await Promise.all([
          api.push.config(),
          api.push.preferences(),
          found === "ok" ? hasLocalSubscription() : Promise.resolve(false),
        ])
        if (cancelled) return
        setConfig(cfg)
        setPrefs(p)
        setLocal(sub)
      } catch (e) {
        if (cancelled) return
        if (e instanceof ApiError && e.status === 401) setNeedsLogin(true)
        else setError("Les réglages sont indisponibles pour l’instant.")
        try {
          const cfg = await api.push.config()
          if (!cancelled) setConfig(cfg)
        } catch {
          /* configuration illisible : rien à proposer */
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  async function save(next: Choices) {
    if (!prefs) return
    const previous = prefs
    setPrefs({ ...prefs, ...next })
    setError(null)
    try {
      await api.push.putPreferences(next)
    } catch (e) {
      setPrefs(previous)
      setError(e instanceof ApiError && e.status >= 500 ? e.message : "Enregistrement impossible, réessaie.")
    }
  }

  async function toggleDevice() {
    if (!config?.public_key) return
    setBusy(true)
    setError(null)
    try {
      if (local) await unsubscribeThisDevice()
      else await subscribeThisDevice(config.public_key)
      setLocal(!local)
    } catch {
      setError(local ? "Impossible de désactiver sur cet appareil." : "Impossible d’activer : vérifie l’autorisation du navigateur.")
    } finally {
      setBusy(false)
    }
  }

  if (availability === null) return <Panel><p className="m-0 text-muted">Chargement…</p></Panel>
  if (needsLogin) {
    return (
      <Panel>
        <p className="m-0 text-muted">Connecte-toi avec Discord pour régler tes notifications.</p>
      </Panel>
    )
  }

  const choices: Choices | null = prefs
    ? { lfg: prefs.lfg, lfg_games: prefs.lfg_games, bell: prefs.bell, alerts: prefs.alerts }
    : null

  return (
    <div className="grid gap-6">
      <Panel className="grid gap-3">
        <h2 className="m-0 font-display text-xl font-semibold">Cet appareil</h2>
        {availability === "insecure" ? (
          <p className="m-0 text-muted">
            Disponible quand le site sera en HTTPS : les navigateurs n’autorisent les notifications que sur une page sécurisée.
          </p>
        ) : availability === "unsupported" ? (
          <p className="m-0 text-muted">Ce navigateur ne prend pas en charge les notifications. Sur iPhone, ajoute d’abord le site à l’écran d’accueil.</p>
        ) : config && !config.enabled ? (
          <p className="m-0 text-muted">Les notifications ne sont pas encore activées sur ce site.</p>
        ) : (
          <>
            <p className="m-0 text-muted">
              Rien n’est envoyé tant que tu n’as pas activé les notifications sur cet appareil. Aucun ping Discord n’est lié.
            </p>
            <div>
              <Button disabled={busy || !config?.public_key} variant={local ? "ghost" : "primary"} onClick={() => void toggleDevice()}>
                {local ? "Désactiver sur cet appareil" : "Activer sur cet appareil"}
              </Button>
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="m-0 text-sm text-orange">
            {error}
          </p>
        )}
      </Panel>

      {choices && prefs && (
        <Panel className="grid gap-4">
          <h2 className="m-0 font-display text-xl font-semibold">Ce que tu reçois</h2>
          <Check
            label="Nouvelles annonces"
            hint="Quand quelqu’un lance une partie « Qui joue ce soir ? » sur un de tes jeux."
            checked={choices.lfg}
            onChange={v => void save({ ...choices, lfg: v })}
          />
          {choices.lfg && (
            <fieldset className="m-0 grid gap-2 border-0 p-0 pl-7">
              <legend className="sr-only">Jeux suivis</legend>
              {games.map(g => (
                <Check
                  key={g.key}
                  label={g.name}
                  checked={choices.lfg_games.includes(g.key)}
                  onChange={v =>
                    void save({
                      ...choices,
                      lfg_games: v ? [...choices.lfg_games, g.key] : choices.lfg_games.filter(k => k !== g.key),
                    })
                  }
                />
              ))}
            </fieldset>
          )}
          <Check
            label="Notifications de la cloche"
            hint="Succès, passage de niveau, quête terminée, remerciement, commentaire."
            checked={choices.bell}
            onChange={v => void save({ ...choices, bell: v })}
          />
          {prefs.can_alerts && (
            <Check
              label="Alertes d’administration"
              hint="Quand le bot ou le site signale une panne."
              checked={choices.alerts}
              onChange={v => void save({ ...choices, alerts: v })}
            />
          )}
        </Panel>
      )}
    </div>
  )
}
