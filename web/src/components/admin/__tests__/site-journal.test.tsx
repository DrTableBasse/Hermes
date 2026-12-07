import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { SiteAction, SiteActionsPage, SiteRequest, SiteRequestsPage } from "@/lib/api/types"

const admin = vi.hoisted(() => ({ journalActions: vi.fn(), journalFacets: vi.fn(), journalRequests: vi.fn() }))
vi.mock("@/lib/api/client", async importOriginal => {
  const real = await importOriginal<typeof import("@/lib/api/client")>()
  return { ...real, api: { admin } }
})

import { SiteJournal } from "@/components/admin/site-journal"
import { sectionOf } from "@/lib/audit"

const action = (over: Partial<SiteAction>): SiteAction => ({
  id: 1,
  occurred_at: "2026-11-23T10:00:00+00:00",
  kind: "setting",
  action: "shop_item_update",
  source: "site",
  actor_id: "1",
  actor_name: "Kéfir",
  target_id: null,
  target_name: "Rôle VIP",
  channel_id: null,
  channel_name: null,
  success: true,
  details: {},
  ...over,
})

const request = (over: Partial<SiteRequest>): SiteRequest => ({
  id: "11111111-1111-1111-1111-111111111111",
  occurred_at: "2026-11-23T10:00:00+00:00",
  method: "POST",
  path: "/admin/shop/items",
  route: "/admin/shop/items",
  query: null,
  status: 200,
  duration_ms: 12,
  user_id: "1",
  user_name: "Kéfir",
  ip: "203.0.113.4",
  user_agent: "Firefox",
  body: null,
  ...over,
})

const actionsPage = (events: SiteAction[], over: Partial<SiteActionsPage> = {}): SiteActionsPage => ({
  events,
  total: events.length,
  page: 1,
  pages: 1,
  ...over,
})
const requestsPage = (requests: SiteRequest[]): SiteRequestsPage => ({ requests, total: requests.length, page: 1, pages: 1 })

async function mount(isAdmin: boolean) {
  await act(async () => {
    render(<SiteJournal isAdmin={isAdmin} />)
  })
}

beforeEach(() => {
  admin.journalActions.mockResolvedValue(actionsPage([]))
  admin.journalFacets.mockResolvedValue({ actions: ["shop_item_update", "game_create", "ban"], actors: [{ id: "1", name: "Kéfir" }] })
  admin.journalRequests.mockResolvedValue(requestsPage([]))
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("SiteJournal", () => {
  it("non-admin : pas d'onglet Requêtes ni de lien « requête »", async () => {
    admin.journalActions.mockResolvedValue(actionsPage([action({ request_id: "abc" })]))
    await mount(false)
    expect(screen.getByRole("tablist")).toBeTruthy()
    expect(screen.getByRole("tab", { name: "Actions du site" }).getAttribute("aria-selected")).toBe("true")
    expect(screen.getByRole("tab", { name: "Discord" })).toBeTruthy()
    expect(screen.queryByRole("tab", { name: "Requêtes" })).toBeNull()
    expect(screen.queryByRole("button", { name: "requête" })).toBeNull()
    expect(admin.journalRequests).not.toHaveBeenCalled()
    expect(screen.getByRole("tabpanel")).toBeTruthy()
  })

  it("filtres envoyés en paramètres, lien CSV par le proxy", async () => {
    await mount(true)
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "Boutique" } })
    await act(async () => {})
    expect(admin.journalActions.mock.calls.at(-1)).toEqual([{ action: ["shop_item_update"] }, 1])
    fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-11-01" } })
    fireEvent.click(screen.getByLabelText("Échecs seulement"))
    fireEvent.change(screen.getByLabelText("Auteur"), { target: { value: "Kéfir" } })
    fireEvent.change(screen.getByLabelText("Rechercher"), { target: { value: "prix" } })
    fireEvent.click(screen.getByRole("button", { name: "Appliquer" }))
    await act(async () => {})
    expect(admin.journalActions.mock.calls.at(-1)).toEqual([
      { action: ["shop_item_update"], from: "2026-11-01", failedOnly: true, actor: "Kéfir", q: "prix" },
      1,
    ])
    const csv = screen.getByRole("link", { name: "Exporter CSV" })
    expect(csv.getAttribute("href")).toBe(
      "/api/proxy/admin/journal/actions.csv?q=prix&actor=K%C3%A9fir&action=shop_item_update&from=2026-11-01&success=false",
    )
  })

  it("rend avant / après en « prix : 500 → 750 », en heure de Paris", async () => {
    admin.journalActions.mockResolvedValue(
      actionsPage([action({ details: { avant: { prix: 500 }, après: { prix: 750 } } })]),
    )
    await mount(false)
    const row = within(screen.getByRole("table")).getAllByRole("row")[1]
    expect(within(row).getByText("prix : 500 → 750")).toBeTruthy()
    expect(within(row).getByText("article de boutique modifié")).toBeTruthy()
    expect(within(row).getByText(/23\/11\/2026.*11:00/)).toBeTruthy()
    expect(within(row).getByText("Boutique")).toBeTruthy()
  })

  it("lien « requête » : bascule sur l'onglet Requêtes filtré sur request_id", async () => {
    const rid = "22222222-2222-2222-2222-222222222222"
    admin.journalActions.mockResolvedValue(actionsPage([action({ request_id: rid })]))
    admin.journalRequests.mockResolvedValue(requestsPage([request({ id: rid, body: { name: "VIP", token: "***" } })]))
    await mount(true)
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "requête" }))
    })
    expect(screen.getByRole("tab", { name: "Requêtes" }).getAttribute("aria-selected")).toBe("true")
    expect(admin.journalRequests.mock.calls.at(-1)).toEqual([{ requestId: rid }, 1])
    expect(screen.getByRole("link", { name: "Exporter CSV" }).getAttribute("href")).toBe(
      `/api/proxy/admin/journal/requests.csv?request_id=${rid}`,
    )
    // Corps masqué en JSON mis en forme.
    expect(screen.getByText(/"token": "\*\*\*"/).tagName).toBe("PRE")
  })

  it("statuts : 5xx orange, 4xx distinct, 2xx neutre ; IP et user-agent affichés", async () => {
    admin.journalRequests.mockResolvedValue(
      requestsPage([
        request({ id: "a", status: 503 }),
        request({ id: "b", status: 404 }),
        request({ id: "c", status: 200 }),
      ]),
    )
    await mount(true)
    await act(async () => {
      fireEvent.click(screen.getByRole("tab", { name: "Requêtes" }))
    })
    expect(admin.journalRequests.mock.calls.at(-1)).toEqual([{}, 1])
    expect(screen.getByText("503").className).toContain("text-orange")
    const c404 = screen.getByText("404").className
    expect(c404).not.toContain("text-orange")
    expect(c404).toContain("text-gold")
    expect(screen.getByText("200").className).toContain("text-muted")
    expect(screen.getAllByText("203.0.113.4").length).toBe(3)
  })

  it("échecs seulement (requêtes) : failed=true, indépendant du statut", async () => {
    await mount(true)
    await act(async () => {
      fireEvent.click(screen.getByRole("tab", { name: "Requêtes" }))
    })
    fireEvent.change(screen.getByLabelText("Statut"), { target: { value: "5xx" } })
    fireEvent.click(screen.getByLabelText("Échecs seulement"))
    await act(async () => {})
    expect(admin.journalRequests.mock.calls.at(-1)).toEqual([{ status: "5xx", failed: true }, 1])
    fireEvent.change(screen.getByLabelText("Statut"), { target: { value: "" } })
    await act(async () => {})
    expect(admin.journalRequests.mock.calls.at(-1)).toEqual([{ failed: true }, 1])
    expect((screen.getByLabelText("Échecs seulement") as HTMLInputElement).checked).toBe(true)
    expect(screen.getByRole("link", { name: "Exporter CSV" }).getAttribute("href")).toBe(
      "/api/proxy/admin/journal/requests.csv?failed=true",
    )
  })

  it("section sans action connue : message, aucune requête ; facets en échec : « Filtres indisponibles »", async () => {
    await mount(false)
    const calls = admin.journalActions.mock.calls.length
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "Jeux" } })
    await act(async () => {})
    expect(screen.queryByText("Aucune action de cette section dans le journal.")).toBeNull()
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "Tickets" } })
    await act(async () => {})
    expect(screen.getByText("Aucune action de cette section dans le journal.")).toBeTruthy()
    expect(admin.journalActions.mock.calls.length).toBe(calls + 1)
    expect(screen.queryByRole("link", { name: "Exporter CSV" })).toBeNull()
    cleanup()
    admin.journalFacets.mockRejectedValue(new Error("x"))
    await mount(false)
    expect(screen.getByText("Filtres indisponibles")).toBeTruthy()
    expect((screen.getByLabelText("Section") as HTMLSelectElement).disabled).toBe(true)
  })

  it("filtres de requêtes : méthode et statut", async () => {
    await mount(true)
    await act(async () => {
      fireEvent.click(screen.getByRole("tab", { name: "Requêtes" }))
    })
    fireEvent.change(screen.getByLabelText("Méthode"), { target: { value: "POST" } })
    fireEvent.change(screen.getByLabelText("Statut"), { target: { value: "5xx" } })
    await act(async () => {})
    expect(admin.journalRequests.mock.calls.at(-1)).toEqual([{ method: "POST", status: "5xx" }, 1])
  })

  it("sectionOf classe les actions", () => {
    expect(sectionOf("ban")).toBe("Modération")
    expect(sectionOf("voice_ban_add")).toBe("Salons vocaux")
    expect(sectionOf("update")).toBe("Accès")
    expect(sectionOf("role_permissions_update")).toBe("Accès")
    expect(sectionOf("role_rule_create")).toBe("Rôles")
    expect(sectionOf("twitch_keys_set")).toBe("Streamers")
    expect(sectionOf("zzz")).toBe("Autre")
  })

  it("onglets au clavier : flèches, Début, Fin ; tabIndex itinérant ; aria-controls vers un panneau existant", async () => {
    await mount(true)
    const [actions, discord, requests] = screen.getAllByRole("tab")
    expect(actions.getAttribute("tabindex")).toBe("0")
    expect(requests.getAttribute("tabindex")).toBe("-1")
    expect(document.getElementById(actions.getAttribute("aria-controls") as string)).toBeTruthy()
    expect(requests.getAttribute("aria-controls")).toBeNull()
    await act(async () => {
      fireEvent.keyDown(actions, { key: "ArrowRight" })
    })
    expect(discord.getAttribute("aria-selected")).toBe("true")
    await act(async () => {
      fireEvent.keyDown(discord, { key: "ArrowRight" })
    })
    expect(requests.getAttribute("aria-selected")).toBe("true")
    expect(document.activeElement).toBe(requests)
    expect(requests.getAttribute("tabindex")).toBe("0")
    expect(document.getElementById(requests.getAttribute("aria-controls") as string)).toBeTruthy()
    await act(async () => {
      fireEvent.keyDown(requests, { key: "ArrowRight" })
    })
    expect(actions.getAttribute("aria-selected")).toBe("true")
    expect(document.activeElement).toBe(actions)
    await act(async () => {
      fireEvent.keyDown(actions, { key: "ArrowLeft" })
    })
    expect(requests.getAttribute("aria-selected")).toBe("true")
    await act(async () => {
      fireEvent.keyDown(requests, { key: "Home" })
    })
    expect(actions.getAttribute("aria-selected")).toBe("true")
    await act(async () => {
      fireEvent.keyDown(actions, { key: "End" })
    })
    expect(requests.getAttribute("aria-selected")).toBe("true")
  })

  it("page au-delà de la dernière : retour à la dernière page", async () => {
    admin.journalActions.mockImplementation(async (_f: unknown, page: number) =>
      actionsPage([action({})], { page, pages: page > 1 ? 1 : 3 }),
    )
    await mount(false)
    fireEvent.click(screen.getByRole("button", { name: "Suivant" }))
    await act(async () => {})
    expect(admin.journalActions.mock.calls.map(c => c[1])).toEqual([1, 2, 1])
  })

  it("onglet Discord : origine envoyée, salon à la place de la section, libellé du bouton, refus", async () => {
    admin.journalActions.mockImplementation(async (f: { origin?: string }) =>
      f.origin === "discord"
        ? actionsPage([
            action({ id: 2, kind: "interaction", action: "bouton", source: "hermes", target_name: null, channel_name: "tickets", details: { libellé: "Lever le mute", custom_id: "automod:lift:5" } }),
            action({ id: 3, kind: "command", action: "/pieces ajouter", source: "hermes", target_name: null, channel_name: null, success: false, details: { options: { montant: "50" }, refus: "droits insuffisants" } }),
            action({ id: 4, kind: "interaction", action: "formulaire", source: "hermes", target_name: null, details: { champs: { Sujet: "Aide" } } }),
          ])
        : actionsPage([]),
    )
    await mount(false)
    await act(async () => {
      fireEvent.click(screen.getByRole("tab", { name: "Discord" }))
    })
    expect(admin.journalActions.mock.calls.at(-1)).toEqual([{ origin: "discord" }, 1])
    expect(admin.journalFacets).toHaveBeenLastCalledWith("discord")
    expect(screen.queryByLabelText("Section")).toBeNull()
    const rows = within(screen.getByRole("table")).getAllByRole("row")
    expect(within(rows[0]).getByText("Salon")).toBeTruthy()
    expect(within(rows[1]).getByText("bouton « Lever le mute »")).toBeTruthy()
    expect(within(rows[1]).getByText("#tickets")).toBeTruthy()
    expect(within(rows[2]).getByText("/pieces ajouter")).toBeTruthy()
    expect(within(rows[2]).getByText("refusée")).toBeTruthy()
    expect(within(rows[3]).getByText("Champ « Sujet »")).toBeTruthy()
    expect(screen.getByRole("link", { name: "Exporter CSV" }).getAttribute("href")).toBe(
      "/api/proxy/admin/journal/actions.csv?origine=discord",
    )
  })
})
