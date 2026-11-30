"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Chip } from "@/components/ui/chip"
import { Panel } from "@/components/ui/panel"
import { ApiError, api } from "@/lib/api/client"
import type { Game, LfgBoard, LfgInput, LfgPost } from "@/lib/api/types"
import { authClient } from "@/lib/auth-client"
import { cn } from "@/lib/cn"
import { LfgForm } from "./lfg-form"

type Props = {
  /** Tableau lu côté serveur (sans session) ; `null` : API muette. */
  initial: LfgBoard | null
  games: Game[]
}

const startFormat = new Intl.DateTimeFormat("fr-FR", {
  weekday: "short",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Paris",
})

const plural = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`
const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Une erreur est survenue, réessayez")

function Presence({ board, games, filter }: { board: LfgBoard; games: Game[]; filter: string }) {
  if (board.presence === null) return null
  const rows = board.presence.filter(p => filter === "all" || p.key === filter)
  if (rows.length === 0) return null
  const total = rows.reduce((sum, p) => sum + p.online, 0)
  const name = games.find(g => g.key === filter)?.name
  return (
    <p className="m-0 flex items-center gap-2 text-sm text-msg">
      <i className="size-2 rounded-full bg-green" aria-hidden="true" />
      {name ? `${plural(total, "joueur", "joueurs")} de ${name} en ligne` : `${plural(total, "joueur", "joueurs")} en ligne`}
    </p>
  )
}

function PostCard({
  post,
  game,
  canJoin,
  busy,
  onAction,
}: {
  post: LfgPost
  game: Game | undefined
  canJoin: boolean
  busy: boolean
  onAction: (action: "join" | "leave" | "cancel", id: number) => void
}) {
  const full = post.slots_left === 0
  return (
    <Panel as="li" className="grid content-start gap-3 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Chip color={game?.color ?? "var(--color-muted)"}>{game?.name ?? post.game_key}</Chip>
        <time dateTime={post.starts_at} className="text-sm font-medium text-msg">
          {startFormat.format(new Date(post.starts_at))}
        </time>
      </div>
      <p className="m-0 font-display text-lg font-semibold">{post.username}</p>
      {post.note && <p className="m-0 text-sm text-muted">{post.note}</p>}
      <p className={cn("m-0 text-sm font-medium", full ? "text-orange" : "text-msg")}>
        {full ? "Complet" : plural(post.slots_left, "place restante", "places restantes")}
      </p>
      {post.joiners.length > 0 && (
        <p className="m-0 text-sm text-muted">Avec {post.joiners.map(j => j.username).join(", ")}</p>
      )}
      <div className="flex flex-wrap gap-2">
        {post.mine ? (
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => onAction("cancel", post.id)}>
            Annuler l’annonce
          </Button>
        ) : post.joined ? (
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => onAction("leave", post.id)}>
            Je ne viens plus
          </Button>
        ) : canJoin && !full ? (
          <Button size="sm" disabled={busy} onClick={() => onAction("join", post.id)}>
            Je viens
          </Button>
        ) : null}
      </div>
    </Panel>
  )
}

/** Tableau « Qui joue ce soir ? » : filtre par jeu, présence, annonces, « Je viens » et formulaire. */
export function LfgBoardView({ initial, games }: Props) {
  const [board, setBoard] = useState<LfgBoard | null>(initial)
  const [filter, setFilter] = useState("all")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setBoard(await api.lfg.board())
      setLoadFailed(false)
    } catch {
      setLoadFailed(true)
    }
  }, [])

  // Le rendu serveur n'a pas la session : on relit côté navigateur pour « mes jeux » et « je viens ».
  useEffect(() => {
    let cancelled = false
    api.lfg
      .board()
      .then(fresh => {
        if (!cancelled) {
          setBoard(fresh)
          setLoadFailed(false)
        }
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const gameOf = useMemo(() => new Map(games.map(g => [g.key, g])), [games])

  async function act(run: () => Promise<unknown>): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      await run()
      await refresh()
      return true
    } catch (e) {
      setError(errorText(e))
      return false
    } finally {
      setBusy(false)
    }
  }

  function onAction(action: "join" | "leave" | "cancel", id: number) {
    const run = { join: api.lfg.join, leave: api.lfg.leave, cancel: api.lfg.cancel }[action]
    void act(() => run(id))
  }

  const onCreate = (input: LfgInput) => act(() => api.lfg.create(input))

  if (board === null) {
    return (
      <Panel>
        <p className="m-0 text-muted">{loadFailed ? "Le tableau n’est pas disponible pour l’instant." : "Chargement…"}</p>
      </Panel>
    )
  }

  const myGames = games.filter(g => board.my_games?.includes(g.key))
  const posts = board.posts.filter(p => filter === "all" || p.game_key === filter)

  return (
    <div className="grid gap-8">
      <div className="grid gap-4">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filtrer par jeu">
          {[{ key: "all", name: "Tous les jeux" }, ...games].map(g => (
            <button
              key={g.key}
              type="button"
              aria-pressed={filter === g.key}
              onClick={() => setFilter(g.key)}
              className={cn(
                "rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors duration-150",
                filter === g.key ? "border-violet bg-violet/20 text-fg" : "border-white/14 text-muted hover:border-white/30",
              )}
            >
              {g.name}
            </button>
          ))}
        </div>
        <Presence board={board} games={games} filter={filter} />
      </div>

      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}

      {posts.length === 0 ? (
        <Panel>
          <p className="m-0 text-muted">Aucune partie annoncée pour le moment. Lance la première !</p>
        </Panel>
      ) : (
        <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-4 p-0">
          {posts.map(p => (
            <PostCard
              key={p.id}
              post={p}
              game={gameOf.get(p.game_key)}
              canJoin={board.viewer !== null && (board.my_games?.includes(p.game_key) ?? false)}
              busy={busy}
              onAction={onAction}
            />
          ))}
        </ul>
      )}

      <section className="grid gap-4" aria-labelledby="lancer-title">
        <h2 id="lancer-title" className="m-0 font-display text-2xl font-semibold">
          Lancer une partie
        </h2>
        {board.viewer === null ? (
          <Panel className="grid justify-items-start gap-3">
            <p className="m-0 text-muted">Connecte-toi pour annoncer une partie ou rejoindre celle d’un autre.</p>
            <Button onClick={() => void authClient.signIn.social({ provider: "discord", callbackURL: "/jouer" })}>
              Se connecter avec Discord
            </Button>
          </Panel>
        ) : myGames.length === 0 ? (
          <Panel>
            <p className="m-0 text-muted">
              Il faut le rôle d’un jeu pour lancer une partie. Prends-le dans le salon des rôles sur Discord.
            </p>
          </Panel>
        ) : (
          <Panel>
            <LfgForm games={myGames} busy={busy} onSubmit={onCreate} />
          </Panel>
        )}
      </section>
    </div>
  )
}
