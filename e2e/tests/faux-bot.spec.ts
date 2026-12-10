// Le faux bot refuse ce que le vrai bot refuserait : sans cela, un test passerait sur une requête cassée.
import { expect, test } from "../support/fixtures"

const BOT = "http://127.0.0.1:3101"
const JETON = { authorization: "Bearer e2e-jeton" }
const send = (method: string, path: string, body?: unknown, headers: Record<string, string> = JETON) =>
  fetch(`${BOT}${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })

const refused = [
  ["chemin inconnu", "POST", "/shop/inconnu", { user_id: 1 }, "chemin"],
  ["méthode inconnue", "DELETE", "/shop/buy", { user_id: 1, item_id: 2 }, "chemin"],
  ["champ requis absent", "POST", "/shop/buy", { user_id: 1 }, "item_id"],
  ["champ inconnu", "POST", "/shop/buy", { user_id: 1, item_id: 2, prix: 0 }, "prix"],
  ["corps absent", "POST", "/ads/channels", undefined, "corps"],
  ["corps sur une route qui n'en lit pas", "POST", "/games/reload", { a: 1 }, "a"],
] as const

for (const [name, method, path, body, reason] of refused) {
  test(`refuse : ${name}`, async ({ bot }) => {
    await bot.answer(method, `^${path}$`, { body: { status: "ok" } })
    const res = await send(method, path, body)
    const calls = await bot.calls()
    await bot.reset() // l'appel fautif est voulu : il ne doit pas faire échouer le test
    expect(res.status).toBe(599)
    expect(calls).toHaveLength(1)
    expect(calls[0].invalid).toContain(reason)
  })
}

const incompletes = [
  ["jeton absent", "POST", "/games/reload", {}, "jeton"],
  ["paramètre d'adresse absent", "GET", "/shop/events", JETON, "user_id"],
] as const

for (const [name, method, path, headers, reason] of incompletes) {
  test(`refuse : ${name}`, async ({ bot }) => {
    await bot.answer(method, `^${path}$`, { body: { status: "ok" } })
    const res = await send(method, path, undefined, headers)
    const calls = await bot.calls()
    await bot.reset() // l'appel fautif est voulu
    expect(res.status).toBe(599)
    expect(calls[0].invalid).toContain(reason)
  })
}

test("accepte une requête conforme", async ({ bot }) => {
  await bot.answer("POST", "^/shop/buy$", { body: { status: "bought" } })
  await bot.answer("POST", "^/community-events/announce-channel$", { body: { status: "ok" } })
  expect((await send("POST", "/shop/buy", { user_id: 1, item_id: 2 })).status).toBe(200)
  // Corps facultatif omis.
  expect((await send("POST", "/community-events/announce-channel")).status).toBe(200)
  expect((await bot.calls()).filter((call) => call.invalid || call.unknown)).toEqual([])
})

test("un identifiant Discord reçu en nombre garde tous ses chiffres", async ({ bot }) => {
  await bot.answer("POST", "^/shop/buy$", { body: { status: "bought" } })
  await fetch(`${BOT}/shop/buy`, { method: "POST", headers: JETON, body: '{"user_id": 900000000000000001, "item_id": 2}' })
  expect((await bot.calls())[0].body).toEqual({ user_id: "900000000000000001", item_id: 2 })
})

test("un appel sans réponse déclarée fait échouer le test", async () => {
  test.fail()
  expect((await send("POST", "/games/reload")).status).toBe(599)
})

test("un appel hors contrat fait échouer le test", async ({ bot }) => {
  test.fail()
  await bot.answer("POST", "^/shop/buy$", { body: { status: "bought" } })
  expect((await send("POST", "/shop/buy", { user_id: 1 })).status).toBe(599)
})
