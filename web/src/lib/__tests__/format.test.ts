import { describe, expect, it } from "vitest"
import {
  formatAgo,
  formatClock,
  formatCountdown,
  formatEventDay,
  formatEventHour,
  formatEventWhen,
  formatMemberSince,
  formatNumber,
  FORMER_MEMBER,
  moderatorName,
  formatSince,
  xpForLevel,
  xpProgress,
} from "@/lib/format"

describe("formatCountdown", () => {
  const now = new Date("2026-11-20T18:00:00Z")

  it("découpe l'écart en jours, heures, minutes et secondes", () => {
    const target = new Date(now.getTime() + ((2 * 24 + 3) * 3600 + 4 * 60 + 5) * 1000)
    expect(formatCountdown(target, now)).toEqual({
      days: 2, hours: 3, minutes: 4, seconds: 5, past: false,
    })
  })

  it("signale une date passée et ne renvoie jamais de valeurs négatives", () => {
    const target = new Date(now.getTime() - 90_000)
    expect(formatCountdown(target, now)).toEqual({
      days: 0, hours: 0, minutes: 0, seconds: 0, past: true,
    })
  })

  it("considère l'instant exact comme passé", () => {
    expect(formatCountdown(now, now).past).toBe(true)
  })
})

describe("formatNumber", () => {
  it("sépare les milliers par une espace insécable, à la française", () => {
    // Intl fr-FR utilise l'espace fine insécable (U+202F).
    expect(formatNumber(1234)).toBe("1 234")
    expect(formatNumber(1234)).not.toContain(" ")
  })

  it("laisse les petits nombres tels quels", () => {
    expect(formatNumber(37)).toBe("37")
  })
})

describe("formatSince", () => {
  it("donne le jour et le mois en heure de Paris", () => {
    expect(formatSince("2026-11-20T10:00:00Z")).toBe("depuis le 20/11")
    // 23 h 30 UTC le 20 = 0 h 30 le 21 à Paris.
    expect(formatSince("2026-11-20T23:30:00Z")).toBe("depuis le 21/11")
  })
})

describe("xpForLevel", () => {
  it("suit la courbe N² × 100", () => {
    expect(xpForLevel(1)).toBe(100)
    expect(xpForLevel(3)).toBe(900)
    expect(xpForLevel(45)).toBe(202_500)
  })
})

describe("xpProgress", () => {
  it("place un membre sans XP au niveau 1, barre vide", () => {
    const p = xpProgress(0)
    expect(p.level).toBe(1)
    expect(p.ratio).toBe(0)
  })

  it("donne un palier exact au début de sa barre", () => {
    expect(xpProgress(900)).toEqual({ level: 3, floor: 900, next: 1600, ratio: 0 })
  })

  it("calcule la part parcourue vers le niveau suivant", () => {
    const p = xpProgress(1250)
    expect(p.level).toBe(3)
    expect(p.ratio).toBeCloseTo(0.5)
  })

  it("reste au niveau inférieur juste sous un palier", () => {
    expect(xpProgress(1599).level).toBe(3)
    expect(xpProgress(1600).level).toBe(4)
  })

  it("traite une valeur négative ou invalide comme zéro", () => {
    expect(xpProgress(-50)).toEqual(xpProgress(0))
    expect(xpProgress(Number.NaN)).toEqual(xpProgress(0))
  })
})

describe("formatClock", () => {
  it("donne l'heure de Paris en HH:MM, été comme hiver", () => {
    expect(formatClock("2026-11-20T20:04:00Z")).toBe("21:04")
    expect(formatClock("2026-07-01T07:05:00Z")).toBe("09:05")
  })
})

describe("formatAgo", () => {
  const now = new Date("2026-11-20T21:00:00Z")
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString()

  it("passe de l'instant aux minutes, heures puis jours", () => {
    expect(formatAgo(ago(20_000), now)).toBe("À l'instant")
    expect(formatAgo(ago(2 * 60_000), now)).toBe("Il y a 2 min")
    expect(formatAgo(ago(3 * 3_600_000), now)).toBe("Il y a 3 h")
    expect(formatAgo(ago(2 * 86_400_000), now)).toBe("Il y a 2 j")
  })

  it("traite une date future (horloges décalées) comme l'instant présent", () => {
    expect(formatAgo(ago(-90_000), now)).toBe("À l'instant")
  })
})

describe("dates des events (heure de Paris)", () => {
  it("formatEventWhen : jour, date et heure ; minutes seulement si non nulles", () => {
    expect(formatEventWhen("2026-11-21T20:00:00Z")).toBe("Samedi 21 novembre, 21 h")
    expect(formatEventWhen("2026-07-04T18:30:00Z")).toBe("Samedi 4 juillet, 20 h 30")
  })

  it("formatEventHour : « 20 h » ou « 20 h 05 »", () => {
    expect(formatEventHour("2026-11-22T19:00:00Z")).toBe("20 h")
    expect(formatEventHour("2026-11-22T19:05:00Z")).toBe("20 h 05")
  })

  it("formatEventDay : jour abrégé et numéro, à Paris même près de minuit UTC", () => {
    expect(formatEventDay("2026-11-22T23:30:00Z")).toEqual({ weekday: "LUN", day: "23" })
    expect(formatEventDay("2026-11-22T14:00:00Z")).toEqual({ weekday: "DIM", day: "22" })
  })
})

describe("formatMemberSince", () => {
  it.each([
    ["2022-03-12T10:00:00Z", "2024-06-01T12:00:00Z", "Membre depuis le 12/03/2022 (2 ans)"],
    ["2026-01-01T10:00:00Z", "2026-06-01T12:00:00Z", "Membre depuis le 01/01/2026 (moins d'un an)"],
    // Jour de Paris : 23 h 30 UTC est déjà le lendemain, à l'arrivée comme aujourd'hui.
    ["2022-03-11T23:30:00Z", "2023-03-11T23:30:00Z", "Membre depuis le 12/03/2022 (1 an)"],
    // Arrivée un 29 février : l'année est pleine le 1er mars.
    ["2024-02-29T12:00:00Z", "2025-02-28T12:00:00Z", "Membre depuis le 29/02/2024 (moins d'un an)"],
    ["2024-02-29T12:00:00Z", "2025-03-01T12:00:00Z", "Membre depuis le 29/02/2024 (1 an)"],
    ["2024-02-29T12:00:00Z", "2028-02-29T12:00:00Z", "Membre depuis le 29/02/2024 (4 ans)"],
    // Date future : jamais d'années négatives.
    ["2027-01-01T12:00:00Z", "2026-06-01T12:00:00Z", "Membre depuis le 01/01/2027 (moins d'un an)"],
  ])("%s lu le %s", (iso, now, expected) => {
    expect(formatMemberSince(iso, new Date(now))).toBe(expected)
  })
})

describe("moderatorName", () => {
  it("modérateur anonymisé par la purge RGPD : « Ancien membre »", () => {
    expect(FORMER_MEMBER).toBe("Ancien membre")
    expect(moderatorName({ moderator_id: null, moderator_username: null })).toBe("Ancien membre")
  })

  it("modérateur connu : son pseudo, ou rien s'il manque", () => {
    expect(moderatorName({ moderator_id: "3", moderator_username: "Modo" })).toBe("Modo")
    expect(moderatorName({ moderator_id: "3", moderator_username: null })).toBeNull()
  })
})
