import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const client = vi.hoisted(() => ({
  api: {
    communityEvents: {
      list: vi.fn(), signup: vi.fn(), admin: vi.fn(), setConfig: vi.fn(), create: vi.fn(), update: vi.fn(),
      cancel: vi.fn(), options: vi.fn(),
    },
  },
}))
const refresh = vi.hoisted(() => vi.fn())
const ApiError = vi.hoisted(() => class extends Error { status = 409 })
vi.mock("@/lib/api/client", () => ({ ...client, ApiError }))
const signIn = vi.hoisted(() => vi.fn())
vi.mock("@/lib/auth-client", () => ({ authClient: { signIn: { social: signIn } } }))
vi.mock("next/navigation", () => ({ useSearchParams: () => null, useRouter: () => ({ refresh }) }))

import { EventsAdmin } from "@/components/events/events-admin"
import { OrganizerActions, ProposeEvent } from "@/components/events/member-events"
import { SignupButtons } from "@/components/events/signup-buttons"
import { eventMinutes, parisInput, signupOpen } from "@/lib/community-events"

const events = client.api.communityEvents
const event = {
  id: 3, title: "Soirée", description: "", game_key: null, game_name: null,
  starts_at: "2030-12-10T20:00:00+00:00", ends_at: "2030-12-10T22:00:00+00:00", capacity: 5,
  organizer_name: "Chef", status: "scheduled" as const, yes_count: 1, maybe_count: 0, my_answer: null,
  voice_url: null, is_mine: false,
}
const click = async (name: string | RegExp) => {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })) })
}
const type = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

beforeEach(() => {
  let now = Date.parse("2026-12-06T12:00:00Z") // ConfirmButton ignore un clic trop proche de l’ouverture
  vi.spyOn(Date, "now").mockImplementation(() => (now += 1000))
  events.signup.mockResolvedValue({ ok: true })
  events.create.mockResolvedValue({ id: 4 })
  events.update.mockResolvedValue({ id: 3 })
  events.cancel.mockResolvedValue({ id: 3 })
  events.setConfig.mockResolvedValue({ ok: true })
  events.admin.mockResolvedValue({
    config: {
      announce_channel_id: null, category_id: null, max_minutes: 240,
      member_creation: true, member_weekly_max: 3, member_day_max: 1, day_max: 3,
    },
    games: [{ key: "dbd", name: "Dead by Daylight" }],
  })
  events.list.mockResolvedValue({ upcoming: [event], past: [] })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

describe("dates", () => {
  it("heure de Paris, été comme hiver", () => {
    expect(parisInput("2026-12-10T20:00:00Z")).toBe("2026-12-10T21:00")
    expect(parisInput("2026-07-10T22:30:00Z")).toBe("2026-07-11T00:30")
    expect(eventMinutes(event)).toBe(120)
  })

  it("les inscriptions ferment au début ou à l’annulation", () => {
    expect(signupOpen(event, Date.parse("2030-12-10T19:59:00Z"))).toBe(true)
    expect(signupOpen(event, Date.parse("2030-12-10T20:00:00Z"))).toBe(false)
    expect(signupOpen({ ...event, status: "cancelled" }, 0)).toBe(false)
  })
})

describe("inscription", () => {
  it("sans connexion : aucun bouton", () => {
    render(<SignupButtons id={3} title="Soirée" answer={null} signedIn={false} />)
    expect(screen.queryByRole("button")).toBeNull()
    expect(screen.getByText(/Connecte-toi/)).toBeTruthy()
  })

  it("envoie la réponse puis recharge ; la réponse courante est marquée", async () => {
    render(<SignupButtons id={3} title="Soirée" answer="maybe" signedIn />)
    expect(screen.getByRole("button", { name: "Peut-être" }).getAttribute("aria-pressed")).toBe("true")
    await click("Je viens")
    expect(events.signup).toHaveBeenCalledWith(3, "yes")
    expect(refresh).toHaveBeenCalled()
  })

  it("session expirée : lien de reconnexion", async () => {
    events.signup.mockRejectedValue(Object.assign(new ApiError("Not authenticated"), { status: 401 }))
    render(<SignupButtons id={3} title="Soirée" answer={null} signedIn />)
    await click("Je viens")
    await click("Se reconnecter")
    expect(signIn).toHaveBeenCalledWith({ provider: "discord", callbackURL: "/evenements/3" })
  })

  it("refus : message annoncé", async () => {
    events.signup.mockRejectedValue(new ApiError("L'événement est complet."))
    render(<SignupButtons id={3} title="Soirée" answer={null} signedIn />)
    expect(screen.queryByRole("button", { name: "Je ne viens plus" })).toBeNull()
    await click("Je viens")
    expect(screen.getByRole("alert").textContent).toContain("complet")
  })
})

describe("administration", () => {
  const renderAdmin = async (canCreate = true, canConfigure = true) => {
    await act(async () => {
      render(<EventsAdmin canCreate={canCreate} canConfigure={canConfigure} channels={[
        { id: "20", name: "annonces", type: "text", category: null },
        { id: "10", name: "Événements", type: "category", category: null },
      ]} />)
    })
  }

  it("crée un événement avec l’heure saisie telle quelle et un jeu facultatif", async () => {
    await renderAdmin(true, false)
    expect(screen.queryByLabelText(/Salon d’annonce/)).toBeNull()
    type(/Titre/, "Tournoi")
    type(/Début/, "2026-12-12T21:00")
    type(/Durée/, "90")
    type(/Jeu/, "dbd")
    await click("Créer l’événement")
    expect(events.create).toHaveBeenCalledWith({
      title: "Tournoi", description: "", game_key: "dbd", starts_at: "2026-12-12T21:00", minutes: 90, capacity: null,
    })
  })

  it("modifie : seuls les champs changés partent", async () => {
    await renderAdmin()
    await click("Modifier Soirée")
    expect((screen.getByLabelText(/Début/) as HTMLInputElement).value).toBe("2030-12-10T21:00")
    type(/Places/, "")
    await click("Enregistrer les changements")
    expect(events.update).toHaveBeenCalledWith(3, { capacity: null })
  })

  it("annule après confirmation", async () => {
    await renderAdmin()
    await click("Annuler Soirée")
    await click("Confirmer")
    expect(events.cancel).toHaveBeenCalledWith(3)
  })

  it("réglages seuls : salon, catégorie et plafond, sans formulaire de création", async () => {
    await renderAdmin(false, true)
    expect(screen.queryByRole("button", { name: "Créer l’événement" })).toBeNull()
    type(/Salon d’annonce/, "20")
    type(/Catégorie/, "10")
    type(/Durée maximale/, "180")
    type(/Par membre et par semaine/, "2")
    type(/Au total par jour/, "0")
    await click("Enregistrer les réglages")
    expect(events.setConfig).toHaveBeenCalledWith({
      announce_channel_id: "20", category_id: "10", max_minutes: 180,
      member_creation: true, member_weekly_max: 2, member_day_max: 1, day_max: 0,
    })
    fireEvent.click(screen.getByLabelText(/Les membres peuvent proposer/))
    await click("Enregistrer les réglages")
    expect(events.setConfig).toHaveBeenLastCalledWith(expect.objectContaining({ member_creation: false }))
  })

  it("prévient quand rien ne peut être créé faute de réglages", async () => {
    await renderAdmin()
    expect(screen.getByText(/Aucun événement ne peut être créé/)).toBeTruthy()
  })
})

describe("événements des membres", () => {
  beforeEach(() => {
    events.options.mockResolvedValue({ max_minutes: 240, can_create: true, games: [{ key: "dbd", name: "Dead by Daylight" }] })
  })

  it("propose un événement avec le formulaire existant", async () => {
    await act(async () => { render(<ProposeEvent />) })
    await click("Proposer un événement")
    type(/Titre/, "Soirée jeux")
    type(/Début/, "2026-12-12T21:00")
    await click("Publier l’événement")
    expect(events.create).toHaveBeenCalledWith({
      title: "Soirée jeux", description: "", game_key: null, starts_at: "2026-12-12T21:00", minutes: 120, capacity: null,
    })
    expect(refresh).toHaveBeenCalled()
  })

  it("affiche le refus du bot tel quel", async () => {
    events.create.mockRejectedValue(new ApiError("Tu as déjà un événement ce jour-là."))
    await act(async () => { render(<ProposeEvent />) })
    await click("Proposer un événement")
    type(/Titre/, "Soirée")
    type(/Début/, "2026-12-12T21:00")
    await click("Publier l’événement")
    expect(screen.getByRole("alert").textContent).toContain("ce jour-là")
  })

  it("création fermée : pas de formulaire", async () => {
    events.options.mockResolvedValue({ max_minutes: 240, can_create: false, games: [] })
    await act(async () => { render(<ProposeEvent />) })
    await click("Proposer un événement")
    expect(screen.getByText(/fermée pour l’instant/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Publier l’événement" })).toBeNull()
  })

  it("l’organisateur modifie (seuls les champs changés) puis annule", async () => {
    await act(async () => { render(<OrganizerActions event={{ ...event, is_mine: true }} />) })
    await click("Modifier")
    type(/Titre/, "Nouveau titre")
    await click("Enregistrer les changements")
    expect(events.update).toHaveBeenCalledWith(3, { title: "Nouveau titre" })
    await click("Annuler l’événement")
    await click("Confirmer")
    expect(events.cancel).toHaveBeenCalledWith(3)
  })
})
