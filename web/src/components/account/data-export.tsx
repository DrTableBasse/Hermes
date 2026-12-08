"use client"

import Link from "next/link"
import { useId, useState } from "react"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import { Button } from "@/components/ui/button"
import { Panel } from "@/components/ui/panel"

const FAILED = "Préparation impossible, réessaie plus tard."
const REFUSALS: Record<number, string> = {
  429: "Limite de 3 exports par jour atteinte, réessaie demain.",
  409: "Un export est déjà en préparation.",
  401: "Ta session a expiré, reconnecte-toi.",
  503: "Trop d’exports en cours, réessaie dans une minute.",
}

/** Lien `download` temporaire : naviguer vers l'adresse afficherait le JSON brut en cas d'erreur. */
function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

/** Section « Mes données » du profil : copie RGPD en fichier ZIP. */
export function DataExport() {
  const id = useId()
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    setBusy(true)
    setDone(null)
    setError(null)
    try {
      const response = await fetch("/api/proxy/me/export")
      if (!response.ok) {
        setError(REFUSALS[response.status] ?? (response.status >= 500 ? `${FAILED} ${CRASH_MESSAGE}` : FAILED))
        return
      }
      const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1]
      save(await response.blob(), name ?? "mes-donnees.zip")
      setDone("Fichier téléchargé.")
    } catch {
      setError(FAILED)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel as="section" aria-labelledby={`${id}-title`} className="grid max-w-[760px] gap-4">
      <h2 id={`${id}-title`} className="m-0 font-display text-2xl font-bold">
        Mes données
      </h2>
      <p className="m-0 text-muted">
        Reçois une copie de tes données dans un fichier ZIP. Si tu n’arrives pas à te connecter, la demande se fait par
        e-mail à contact@saucisse-land.fr.
      </p>
      <div className="flex flex-wrap items-center gap-4">
        <Button disabled={busy} onClick={() => void download()}>
          {busy ? "Préparation…" : "Télécharger mes données"}
        </Button>
        <Link href="/mentions-legales" className="text-sm text-msg underline">
          Mentions légales
        </Link>
      </div>
      {/* Site en HTTP : Chrome retient le fichier jusqu'à confirmation. À retirer une fois en HTTPS. */}
      <p className="m-0 text-sm text-muted">Si ton navigateur retient le fichier, choisis « Conserver ».</p>
      {/* Toujours monté : un lecteur d’écran n’annonce que le changement de texte. */}
      <p role="status" className="m-0 text-sm text-cyan empty:sr-only">
        {done}
      </p>
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}
    </Panel>
  )
}
