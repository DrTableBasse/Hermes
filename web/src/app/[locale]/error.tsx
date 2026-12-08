"use client" // Une barrière d’erreur est un composant client.

import { Button } from "@/components/ui/button"
import { CRASH_MESSAGE } from "@/lib/crash-message"

/** Page qui plante au rendu : même message que sur les actions. */
export default function ErrorPage({ retry }: { retry: () => void }) {
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto max-w-[760px] px-6">
        <h1 className="my-4 font-display text-[clamp(28px,4vw,44px)] leading-[1.05] font-semibold tracking-[-0.03em] text-balance">
          Aïe, la page a cramé.
        </h1>
        <p className="mt-0 mb-8 max-w-[56ch] text-lg text-muted">{CRASH_MESSAGE}</p>
        <Button size="lg" onClick={() => retry()}>
          Réessayer
        </Button>
      </div>
    </main>
  )
}
