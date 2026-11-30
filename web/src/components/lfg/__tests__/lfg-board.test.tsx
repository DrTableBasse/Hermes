import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { Game, LfgBoard, LfgPost } from "@/lib/api/types"

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    constructor(
      readonly status: number,
      message: string,
    ) {
      super(message)
    }
  }
  return {
    api: { lfg: { board: vi.fn(), create: vi.fn(), cancel: vi.fn(), join: vi.fn(), leave: vi.fn() } },
    ApiError,
    signIn: vi.fn(),
  }
})
vi.mock("@/lib/api/client", () => ({ api: mocks.api, ApiError: mocks.ApiError }))
vi.mock("@/lib/auth-client", () => ({ authClient: { signIn: { social: mocks.signIn } } }))

import { LfgBoardView } from "@/components/lfg/lfg-board"

const GAMES: Game[] = [
  { key: "dbd", name: "Dead by Daylight", color: "#ED4245", image: null, tagline: null, players: null, forum_url: null },
  { key: "lol", name: "League of Legends", color: "#F5A623", image: null, tagline: null, players: null, forum_url: null },
]

const post = (over: Partial<LfgPost>): LfgPost => ({
  id: 1,
  game_key: "dbd",
  user_id: "100",
  username: "Chipolata",
  avatar: null,
  starts_at: "2026-12-01T20:00:00.000Z",
  slots: 3,
  slots_left: 2,
  note: "chill",
  joiners: [{ user_id: "200", username: "Merguez" }],
  mine: false,
  joined: false,
  ...over,
})

const board = (over: Partial<LfgBoard> = {}): LfgBoard => ({
  posts: [post({}), post({ id: 2, game_key: "lol", username: "Boudin", slots: 1, slots_left: 1, joiners: [], note: null })],
  presence: [{ key: "dbd", online: 12 }],
  my_games: null,
  viewer: null,
  ...over,
})

async function renderBoard(data: LfgBoard, refetched: LfgBoard = data) {
  mocks.api.lfg.board.mockResolvedValue(refetched)
  render(<LfgBoardView initial={data} games={GAMES} />)
  await act(async () => {})
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe("LfgBoardView", () => {
  it("le filtre par jeu n'affiche que les annonces de ce jeu", async () => {
    await renderBoard(board())
    expect(screen.getByText("Chipolata")).toBeTruthy()
    expect(screen.getByText("Boudin")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "League of Legends" }))
    expect(screen.queryByText("Chipolata")).toBeNull()
    expect(screen.getByText("Boudin")).toBeTruthy()
  })

  it("la carte donne les places restantes et les noms de ceux qui viennent", async () => {
    await renderBoard(board())
    expect(screen.getByText("2 places restantes")).toBeTruthy()
    expect(screen.getByText("1 place restante")).toBeTruthy()
    expect(screen.getByText(/Merguez/)).toBeTruthy()
  })

  it("une annonce pleine affiche Complet et aucun bouton Je viens", async () => {
    await renderBoard(
      board({ posts: [post({ slots_left: 0 })], my_games: ["dbd"], viewer: "300" }),
    )
    expect(screen.getByText("Complet")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Je viens" })).toBeNull()
  })

  it("le bandeau de présence donne un nombre de joueurs, sans nom", async () => {
    await renderBoard(board())
    expect(screen.getByText("12 joueurs en ligne")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Dead by Daylight" }))
    expect(screen.getByText("12 joueurs de Dead by Daylight en ligne")).toBeTruthy()
  })

  it("le bandeau est absent quand la présence est inconnue (bot muet)", async () => {
    await renderBoard(board({ presence: null }))
    expect(screen.queryByText(/en ligne/)).toBeNull()
  })

  it("visiteur : invitation à se connecter à la place du formulaire", async () => {
    await renderBoard(board())
    expect(screen.queryByRole("button", { name: "Lancer la partie" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /Se connecter avec Discord/ }))
    expect(mocks.signIn).toHaveBeenCalledWith({ provider: "discord", callbackURL: "/jouer" })
  })

  it("membre sans rôle de jeu : message explicite, pas de formulaire", async () => {
    await renderBoard(board({ viewer: "300", my_games: [] }))
    expect(screen.getByText(/rôle d’un jeu/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Lancer la partie" })).toBeNull()
  })

  it("lancer une partie envoie le jeu, l'heure ISO, les places et la note nettoyée", async () => {
    mocks.api.lfg.create.mockResolvedValue(post({ id: 9 }))
    await renderBoard(board({ viewer: "300", my_games: ["dbd"] }))
    expect(within(screen.getByLabelText("Jeu")).getAllByRole("option").map(o => o.textContent)).toEqual(["Dead by Daylight"])
    fireEvent.change(screen.getByLabelText("Départ"), { target: { value: "2026-12-01T21:30" } })
    fireEvent.change(screen.getByLabelText("Places"), { target: { value: "3" } })
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "  on se fait une DBD  " } })
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Lancer la partie" }))
    })
    const sent = mocks.api.lfg.create.mock.calls[0][0]
    expect(sent.game_key).toBe("dbd")
    expect(sent.slots).toBe(3)
    expect(sent.note).toBe("on se fait une DBD")
    expect(sent.starts_at).toBe(new Date("2026-12-01T21:30").toISOString())
  })

  it("une note de 141 caractères bloque l'envoi côté client", async () => {
    await renderBoard(board({ viewer: "300", my_games: ["dbd"] }))
    fireEvent.change(screen.getByLabelText("Départ"), { target: { value: "2026-12-01T21:30" } })
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "x".repeat(141) } })
    expect((screen.getByRole("button", { name: "Lancer la partie" }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/140 caractères/)).toBeTruthy()
  })

  it("Je viens appelle l'API puis recharge le tableau", async () => {
    mocks.api.lfg.join.mockResolvedValue({ ok: true })
    await renderBoard(board({ viewer: "300", my_games: ["dbd"] }))
    mocks.api.lfg.board.mockClear()
    await act(async () => {
      fireEvent.click(screen.getAllByRole("button", { name: "Je viens" })[0])
    })
    expect(mocks.api.lfg.join).toHaveBeenCalledWith(1)
    expect(mocks.api.lfg.board).toHaveBeenCalledTimes(1)
  })

  it("sa propre annonce propose Annuler, jamais Je viens", async () => {
    mocks.api.lfg.cancel.mockResolvedValue({ ok: true })
    await renderBoard(
      board({ posts: [post({ mine: true, user_id: "300" })], viewer: "300", my_games: ["dbd"] }),
    )
    expect(screen.queryByRole("button", { name: "Je viens" })).toBeNull()
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Annuler l’annonce" }))
    })
    expect(mocks.api.lfg.cancel).toHaveBeenCalledWith(1)
  })

  it("une annonce où l'on vient propose Je ne viens plus", async () => {
    mocks.api.lfg.leave.mockResolvedValue({ ok: true })
    await renderBoard(board({ posts: [post({ joined: true })], viewer: "300", my_games: ["dbd"] }))
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Je ne viens plus" }))
    })
    expect(mocks.api.lfg.leave).toHaveBeenCalledWith(1)
  })

  it("l'erreur de l'API est affichée telle quelle", async () => {
    mocks.api.lfg.join.mockRejectedValue(new mocks.ApiError(409, "Cette annonce est complète"))
    await renderBoard(board({ viewer: "300", my_games: ["dbd"] }))
    await act(async () => {
      fireEvent.click(screen.getAllByRole("button", { name: "Je viens" })[0])
    })
    expect(screen.getByRole("alert").textContent).toBe("Cette annonce est complète")
  })

  it("sans annonce : état vide explicite", async () => {
    await renderBoard(board({ posts: [] }))
    expect(screen.getByText(/Aucune partie annoncée/)).toBeTruthy()
  })

  it("API muette au chargement (initial null) : message d'indisponibilité", async () => {
    mocks.api.lfg.board.mockRejectedValue(new mocks.ApiError(503, "indisponible"))
    render(<LfgBoardView initial={null} games={GAMES} />)
    await act(async () => {})
    expect(screen.getByText(/pas disponible pour l’instant/)).toBeTruthy()
  })
})
