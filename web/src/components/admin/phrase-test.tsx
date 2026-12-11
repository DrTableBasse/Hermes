"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api/client"
import type { PhraseVerdict } from "@/lib/api/types"
import { adminErrorText, FIELD, LABEL } from "./form"

/**
 * Essayer une phrase contre les réglages enregistrés de l'automod : rien n'est envoyé, journalisé ni compté.
 * Donner `key` les réglages enregistrés (un verdict ne leur survit pas), `unsaved` quand ils sont modifiés.
 */
export function PhraseTest({ unsaved = false }: { unsaved?: boolean }) {
  const [content, setContent] = useState("")
  const [busy, setBusy] = useState(false)
  const [verdict, setVerdict] = useState<PhraseVerdict | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function test() {
    setBusy(true)
    setVerdict(null)
    setError(null)
    try {
      setVerdict(await api.admin.testPhrase(content))
    } catch (e) {
      setError(adminErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid max-w-2xl gap-2">
      <label htmlFor="automod-phrase" className={LABEL}>
        Phrase à essayer
      </label>
      <textarea
        id="automod-phrase"
        rows={2}
        maxLength={4000}
        value={content}
        readOnly={busy}
        onChange={e => {
          setContent(e.target.value)
          setVerdict(null)
        }}
        className={FIELD}
      />
      <div>
        <Button type="button" size="sm" variant="ghost" disabled={busy || unsaved || !content.trim()} onClick={() => void test()}>
          {busy ? "Essai…" : "Tester la phrase"}
        </Button>
      </div>
      <p className="m-0 text-sm text-muted">
        {unsaved ? "Enregistre d’abord : l’essai porte sur les réglages enregistrés." : "L’essai porte sur les réglages enregistrés."}
      </p>
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
      {verdict && !unsaved && (
        <div role="status" className="grid gap-1 text-sm">
          <p className={verdict.deleted ? "m-0 text-orange" : "m-0 text-green"}>
            {verdict.deleted ? `Serait supprimée : ${verdict.detail}.` : "Ne serait pas supprimée."}
          </p>
          {verdict.notes.map(n => (
            <p key={n} className="m-0 text-muted">
              {n}
            </p>
          ))}
        </div>
      )}
    </div>
  )
}
