"use client"

import { useState } from "react"
import { api } from "@/lib/api/client"
import type { MemberCheck, ModerationAppeal, ModerationReport } from "@/lib/api/types"
import { CRASH_MESSAGE } from "@/lib/crash-message"
import { formatDate } from "@/lib/format"
import { ConfirmButton } from "./confirm-button"
import { adminErrorText } from "./form"
import { TabPane, decided } from "./tabs"

type Props = {
  report: ModerationReport | null
  appeals: ModerationAppeal[]
  checks: MemberCheck[]
  /** Droit `moderation.act` : approuver, exclure, accepter, refuser. */
  canAct: boolean
}

const CARD = "border-t border-line pt-5"
const TH = "px-4 py-3 font-semibold"

const RULE_LABELS: Record<string, string> = { mot: "mots bloqués", spam: "spam", mentions: "mentions", invitation: "invitations" }
const STATUS_LABELS: Record<string, string> = {
  open: "ouverts", lifted: "mute levé", kicked: "exclus", closed: "clos", accepted: "acceptées",
  rejected: "refusées", pending: "en attente", approved: "approuvés", left: "partis avant décision",
}

function Counts({ title, counts, labels }: { title: string; counts: Record<string, number>; labels?: Record<string, string> }) {
  const entries = Object.entries(counts)
  return (
    <div>
      <h3 className="m-0 mb-1 text-sm font-semibold text-muted">{title}</h3>
      {entries.length === 0 ? (
        <p className="m-0 text-sm text-muted">Aucune.</p>
      ) : (
        <ul className="m-0 list-none p-0 text-sm">
          {entries.map(([k, n]) => (
            <li key={k}>
              {(labels ?? {})[k] ?? k} : <strong>{n}</strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Rapport de modération, comptes à vérifier et contestations (`/modsuite/*`). */
export function ModerationSuitePanel({ report, appeals: initialAppeals, checks: initialChecks, canAct }: Props) {
  const [appeals, setAppeals] = useState(initialAppeals)
  const [checks, setChecks] = useState(initialChecks)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (e) {
      setError(adminErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  const decideAppeal = (a: ModerationAppeal, action: "accept" | "reject") =>
    run(async () => {
      const { ok } = await api.admin.decideAppeal(a.id, action)
      if (!ok) {
        setError("Cette contestation est déjà tranchée.")
        return
      }
      setAppeals(list => list.filter(x => x.id !== a.id))
      decided()
    })

  const decideCheck = (c: MemberCheck, action: "approve" | "kick") =>
    run(async () => {
      const { ok, outcome } = await api.admin.decideMemberCheck(c.id, action)
      if (!ok) {
        setError(outcome === "failed" ? "Exclusion impossible : droits insuffisants sur ce membre." : "Ce compte est déjà traité.")
        return
      }
      setChecks(list => list.filter(x => x.id !== c.id))
      decided()
    })

  return (
    <div className="grid gap-6">
      {error && (
        <p role="alert" className="m-0 text-sm text-orange">
          {error}
        </p>
      )}

      <TabPane id="rapport">
        <section aria-labelledby="modsuite-rapport" className={CARD}>
          <h2 id="modsuite-rapport" className="m-0 mb-3 text-lg font-semibold">
            Rapport des 7 derniers jours
          </h2>
          {report === null ? (
            <p className="m-0 text-sm text-muted">Le rapport est injoignable pour l’instant. {CRASH_MESSAGE}</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <Counts title="Infractions par règle" counts={report.infractions} labels={RULE_LABELS} />
              <div>
                <h3 className="m-0 mb-1 text-sm font-semibold text-muted">Membres les plus touchés</h3>
                {report.top_members.length === 0 ? (
                  <p className="m-0 text-sm text-muted">Aucun.</p>
                ) : (
                  <ul className="m-0 list-none p-0 text-sm">
                    {report.top_members.map(m => (
                      <li key={m.user_id}>
                        {m.name} : <strong>{m.count}</strong>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <Counts title="Cas automod" counts={report.cases} labels={STATUS_LABELS} />
              <Counts title="Sanctions manuelles" counts={report.sanctions} />
              <Counts title="Contestations" counts={report.appeals} labels={STATUS_LABELS} />
              <Counts title="Comptes signalés à l’arrivée" counts={report.checks} labels={STATUS_LABELS} />
            </div>
          )}
        </section>
      </TabPane>

      <TabPane id="cas">
        <section aria-labelledby="modsuite-comptes" className={CARD}>
          <h2 id="modsuite-comptes" className="m-0 mb-3 text-lg font-semibold">
            Comptes à vérifier
          </h2>
          {checks.length === 0 ? (
            <p className="m-0 text-sm text-muted">Aucun compte à vérifier.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Comptes récents signalés, en attente de décision</caption>
                <thead className="text-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className={TH}>Membre</th>
                    <th scope="col" className={TH}>Raisons</th>
                    <th scope="col" className={TH}>Signalé le</th>
                    {canAct && <th scope="col" className={TH}>Décision</th>}
                  </tr>
                </thead>
                <tbody>
                  {checks.map(c => (
                    <tr key={c.id} className="border-b border-line/60 align-top">
                      <td className="px-4 py-3">{c.username}</td>
                      <td className="px-4 py-3">{c.reasons.join(" · ")}</td>
                      <td className="px-4 py-3">{c.created_at ? formatDate(c.created_at) : "—"}</td>
                      {canAct && (
                        <td className="flex flex-wrap gap-2 px-4 py-3">
                          <ConfirmButton
                            danger={false}
                            question={`Approuver ${c.username} ?`}
                            onConfirm={() => decideCheck(c, "approve")}
                            disabled={busy}
                          >
                            Approuver
                          </ConfirmButton>
                          <ConfirmButton
                            question={`Exclure ${c.username} du serveur ?`}
                            onConfirm={() => decideCheck(c, "kick")}
                            disabled={busy}
                          >
                            Exclure
                          </ConfirmButton>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section aria-labelledby="modsuite-contestations" className={CARD}>
          <h2 id="modsuite-contestations" className="m-0 mb-3 text-lg font-semibold">
            Contestations
          </h2>
          {appeals.length === 0 ? (
            <p className="m-0 text-sm text-muted">Aucune contestation en cours.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Contestations en attente de décision</caption>
                <thead className="text-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className={TH}>Membre</th>
                    <th scope="col" className={TH}>Motif</th>
                    <th scope="col" className={TH}>Ouverte le</th>
                    {canAct && <th scope="col" className={TH}>Décision</th>}
                  </tr>
                </thead>
                <tbody>
                  {appeals.map(a => (
                    <tr key={a.id} className="border-b border-line/60 align-top">
                      <td className="px-4 py-3">{a.username}</td>
                      <td className="px-4 py-3 whitespace-pre-wrap">{a.reason}</td>
                      <td className="px-4 py-3">{a.opened_at ? formatDate(a.opened_at) : "—"}</td>
                      {canAct && (
                        <td className="flex flex-wrap gap-2 px-4 py-3">
                          <ConfirmButton
                            danger={false}
                            question={`Accepter la contestation de ${a.username} ? Son mute est levé et ses infractions ne comptent plus.`}
                            onConfirm={() => decideAppeal(a, "accept")}
                            disabled={busy}
                          >
                            Accepter
                          </ConfirmButton>
                          <ConfirmButton
                            question={`Refuser la contestation de ${a.username} ?`}
                            onConfirm={() => decideAppeal(a, "reject")}
                            disabled={busy}
                          >
                            Refuser
                          </ConfirmButton>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </TabPane>
    </div>
  )
}
