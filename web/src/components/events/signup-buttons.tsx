"use client"

import { useRouter } from "next/navigation"
import { useState } from "react"
import { Button } from "@/components/ui/button"
import { botActionErrorText } from "@/components/admin/form"
import { ApiError, api } from "@/lib/api/client"
import { authClient } from "@/lib/auth-client"
import type { EventAnswer } from "@/lib/api/types"

type Props = { id: number; title: string; answer: "yes" | "maybe" | null; signedIn: boolean }

/** « Je viens » / « Peut-être » / « Je ne viens plus » : le bot applique et met l'annonce à jour. */
export function SignupButtons({ id, title, answer, signedIn }: Props) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [expired, setExpired] = useState(false)

  if (!signedIn) return <p className="m-0 text-sm text-muted">Connecte-toi avec Discord pour t’inscrire.</p>

  async function send(next: EventAnswer) {
    setBusy(true)
    setError(null)
    setExpired(false)
    try {
      await api.communityEvents.signup(id, next)
      router.refresh()
    } catch (e) {
      setError(botActionErrorText(e))
      setExpired(e instanceof ApiError && e.status === 401)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-2">
      <div role="group" aria-label={`Ta réponse : ${title}`} className="flex flex-wrap gap-2">
        <Button size="sm" variant={answer === "yes" ? "primary" : "ghost"} aria-pressed={answer === "yes"} disabled={busy} onClick={() => send("yes")}>
          Je viens
        </Button>
        <Button size="sm" variant={answer === "maybe" ? "primary" : "ghost"} aria-pressed={answer === "maybe"} disabled={busy} onClick={() => send("maybe")}>
          Peut-être
        </Button>
        {answer && (
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => send("no")}>
            Je ne viens plus
          </Button>
        )}
      </div>
      {error && <p role="alert" className="m-0 text-sm text-orange">{error}</p>}
      {expired && (
        <div>
          <Button size="sm" onClick={() => void authClient.signIn.social({ provider: "discord", callbackURL: `/evenements/${id}` })}>
            Se reconnecter
          </Button>
        </div>
      )}
    </div>
  )
}
