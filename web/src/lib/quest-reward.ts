import type { Quest } from "@/lib/api/types"

/** Mêmes montants que le déclencheur SQL `pay_quest_coins`. */
export const QUEST_LEVELS = {
  easy: { label: "Facile", coins: 3 },
  medium: { label: "Moyen", coins: 6 },
  hard: { label: "Difficile", coins: 10 },
} as const

/** « Du jour · Facile · +3 pièces » */
export function questTag(quest: Pick<Quest, "difficulty" | "period">): string {
  const level = QUEST_LEVELS[quest.difficulty ?? "easy"]
  return `${quest.period === "daily" ? "Du jour" : "Semaine"} · ${level.label} · +${level.coins} pièces`
}
