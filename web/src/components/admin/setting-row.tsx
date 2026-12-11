import type { ComponentProps } from "react"
import { cn } from "@/lib/cn"

/** Section d'une page d'administration : un filet au-dessus, pas de carte. */
export function FlatSection({ className, ...rest }: ComponentProps<"section">) {
  return <section className={cn("border-t border-line pt-6", className)} {...rest} />
}

/** Une page de réglages : des sections séparées par un filet, des lignes « nom à gauche, champ à droite ». */
export function SettingSection({ id, title, help, children }: { id: string; title: string; help?: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="border-t border-line pt-6">
      <h2 id={id} className="m-0 font-display text-xl font-semibold">
        {title}
      </h2>
      {help && <p className="m-0 mt-1 mb-2 text-sm text-muted">{help}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}

/** `below` : une action et son résultat sous la ligne (« Vérifier », « Envoyer un essai »). */
export function SettingRow({ label, htmlFor, below, children }: { label: string; htmlFor?: string; below?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line/60 py-3 last:border-b-0">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-sm font-semibold">
          {label}
        </label>
      ) : (
        <span className="text-sm font-semibold">{label}</span>
      )}
      {children}
      {below && <div className="w-full">{below}</div>}
    </div>
  )
}
