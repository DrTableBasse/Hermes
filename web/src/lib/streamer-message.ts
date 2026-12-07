/**
 * Message d'annonce d'un streamer, pour l'aperçu du site. Même règle que `render_message` du bot
 * (`bot/utils/live_alerts.py`), qui reste l'autorité : remplacement littéral des variables, message par défaut si vide.
 */

export type StreamPlatform = "twitch" | "youtube"

export const MAX_MESSAGE = 1000

export const DEFAULT_MESSAGES: Record<StreamPlatform, string> = {
  twitch: "🔴 **{streamer}** est en live sur Twitch !",
  youtube: "📺 **{streamer}** a publié une vidéo ou un live sur YouTube.",
}

export const VARIABLES = [
  { key: "{streamer}", label: "nom du streamer" },
  { key: "{titre}", label: "titre du live ou de la vidéo" },
  { key: "{jeu}", label: "jeu (Twitch seulement)" },
  { key: "{lien}", label: "lien vers le live" },
] as const

export function renderMessage(
  template: string | null,
  platform: StreamPlatform,
  values: { streamer: string; title: string; game: string; url: string },
): string {
  const text = (template ?? "").trim() || DEFAULT_MESSAGES[platform]
  const map: Record<string, string> = {
    "{streamer}": values.streamer,
    "{titre}": values.title,
    "{jeu}": platform === "twitch" ? values.game : "",
    "{lien}": values.url,
  }
  return text.replace(/\{streamer\}|\{titre\}|\{jeu\}|\{lien\}/g, key => map[key])
}
