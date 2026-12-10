import type { Metadata } from "next"
import { AdminDenied } from "@/components/admin/admin-denied"
import { AdminNav } from "@/components/admin/admin-nav"
import { adminGate } from "@/lib/admin-gate"

export const metadata: Metadata = {
  title: "Administration · SaucisseLand",
  robots: { index: false, follow: false },
}

/**
 * Cadre de l'administration. `src/proxy.ts` renvoie déjà l'absence de session à l'accueil ; ici, un
 * membre connecté sans aucun droit d'administration reçoit une page 403, les autres une navigation
 * limitée aux sections que leurs droits ouvrent. Chaque page vérifie son propre droit (navigation
 * entre sous-pages : le layout n'est pas rejoué), et web-api refuse de toute façon une route sans son droit.
 */
export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const gate = await adminGate()
  if (gate.kind !== "ok") {
    return (
      <main className="relative px-6 pt-10">
        <AdminDenied gate={gate} />
      </main>
    )
  }
  return (
    <main className="relative pt-10 pb-24">
      <div className="relative mx-auto grid max-w-[1400px] grid-cols-[minmax(0,1fr)] items-start gap-6 px-6 min-[900px]:grid-cols-[232px_minmax(0,1fr)] min-[900px]:gap-10">
        <AdminNav permissions={gate.permissions} />
        <div className="min-w-0">{children}</div>
      </div>
    </main>
  )
}
