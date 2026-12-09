// Lectures du faux bot communes aux parcours.
type Bot = { calls: () => Promise<{ method: string; path: string; body: unknown }[]> }

/** Corps du dernier appel reçu sur ce chemin ; `undefined` : jamais appelé. */
export const recu = async (bot: Bot, path: string, method = "POST") =>
  (await bot.calls()).filter((call) => call.method === method && call.path === path).at(-1)?.body
