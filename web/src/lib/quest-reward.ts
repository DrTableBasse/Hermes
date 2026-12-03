import type { Quest } from "@/lib/api/types"

/** Mêmes montants que le déclencheur SQL `pay_quest_coins`. */
export const QUEST_LEVELS = {
  easy: { label: "Facile", coins: 3 },
  medium: { label: "Moyen", coins: 6 },
  hard: { label: "Difficile", coins: 10 },
} as const

const ORDER = { easy: 0, medium: 1, hard: 2 } as const

/** Quêtes du jour puis de la semaine, de la plus facile à la plus difficile. */
export function sortQuests<T extends Pick<Quest, "difficulty" | "period">>(quests: T[]): T[] {
  const rank = (q: T) => (q.period === "daily" ? 0 : 10) + ORDER[q.difficulty ?? "easy"]
  return [...quests].sort((a, b) => rank(a) - rank(b))
}

/** « Du jour · Facile · +3 pièces » */
export function questTag(quest: Pick<Quest, "difficulty" | "period">): string {
  const level = QUEST_LEVELS[quest.difficulty ?? "easy"]
  return `${quest.period === "daily" ? "Du jour" : "Semaine"} · ${level.label} · +${level.coins}\u00a0pièces`
}
