// Faux bot : répond à la place de l'API interne, note ce qu'il reçoit, simule refus et pannes.
// Aucune dépendance. Les routes /__… servent aux tests.
import { readdirSync, readFileSync } from "node:fs"
import { createServer } from "node:http"

// Généré depuis bot/api.py (cd bot && python -m scripts.export_contract).
const ROUTES = JSON.parse(readFileSync(new URL("./contract.json", import.meta.url), "utf8")).routes.map((route) => ({
  ...route,
  pattern: new RegExp(`^${route.path.replace(/\{[^}]+\}/g, "[^/]+")}$`),
}))

/** Pourquoi le vrai bot refuserait cette requête, ou `null`. */
const breach = (method, url, raw, authorization) => {
  const path = url.pathname
  const route = ROUTES.find((r) => r.method === method && r.pattern.test(path))
  if (!route) return `chemin absent du contrat : ${method} ${path}`
  // La sonde de santé est la seule route ouverte du vrai bot.
  if (path !== "/health" && authorization !== "Bearer e2e-jeton") return "jeton absent ou faux"
  const absent = (route.query ?? []).filter((name) => !url.searchParams.has(name))
  if (absent.length) return `paramètres d'adresse manquants : ${absent.join(", ")}`
  if (!raw.length) return route.body && !route.body.optional ? "corps absent" : null
  const body = json(raw)
  if (typeof body !== "object" || body === null || Array.isArray(body)) return "corps qui n'est pas un objet JSON"
  const known = route.body?.properties ?? []
  const extra = Object.keys(body).filter((key) => !known.includes(key))
  if (extra.length) return `champs inconnus : ${extra.join(", ")}`
  const missing = (route.body?.required ?? []).filter((key) => !(key in body))
  return missing.length ? `champs manquants : ${missing.join(", ")}` : null
}

// Réponses par défaut, écrites d'après le code du bot : [{ method, path (expression), status?, body }].
const REPONSES = new URL("./reponses/", import.meta.url)
const DEFAULTS = [
  { method: "GET", path: "^/health$", body: { status: "ok" } },
  ...readdirSync(REPONSES).flatMap((file) => JSON.parse(readFileSync(new URL(file, REPONSES), "utf8"))),
]

let calls = []
let webhooks = []
let answers = [] // réponses programmées par le test, prioritaires

const read = (req) =>
  new Promise((resolve) => {
    const chunks = []
    req.on("data", (chunk) => chunks.push(chunk))
    req.on("end", () => resolve(Buffer.concat(chunks)))
  })

const send = (res, status, body) => {
  res.writeHead(status, { "content-type": "application/json" })
  res.end(status === 204 ? undefined : JSON.stringify(body ?? {}))
}

// Un identifiant Discord dépasse la précision des nombres JavaScript : il est gardé en texte.
const json = (buffer) => {
  try {
    return JSON.parse(buffer.toString("utf8").replace(/([:[,]\s*)(\d{16,})(?=\s*[,}\]])/g, '$1"$2"'))
  } catch {
    return null
  }
}

createServer(async (req, res) => {
  const url = new URL(req.url, "http://fake-bot")
  const raw = await read(req)

  if (url.pathname === "/__reset") {
    calls = []
    webhooks = []
    answers = []
    return send(res, 200)
  }
  if (url.pathname === "/__calls") return send(res, 200, calls)
  if (url.pathname === "/__webhooks") return send(res, 200, webhooks)
  if (url.pathname === "/__answer") {
    answers.unshift(json(raw))
    return send(res, 200)
  }
  if (url.pathname === "/__webhook") {
    webhooks.push(raw.toString("utf8"))
    return send(res, 204)
  }

  const call = { method: req.method, path: url.pathname, query: url.search, body: raw.length ? json(raw) : null }
  const matches = (a) => a.method === req.method && new RegExp(a.path).test(url.pathname)
  const answer = answers.find(matches) ?? DEFAULTS.find(matches)
  const invalid = breach(req.method, url, raw, req.headers.authorization)
  // La sonde de santé revient sans cesse : elle n'apprend rien aux tests.
  if (url.pathname !== "/health") calls.push({ ...call, ...(invalid && { invalid }), ...(!answer && { unknown: true }) })
  if (invalid) return send(res, 599, { detail: `faux bot : ${invalid}` })
  if (!answer) return send(res, 599, { detail: `faux bot : route sans réponse ${req.method} ${url.pathname}` })
  if (answer.delayMs) await new Promise((resolve) => setTimeout(resolve, answer.delayMs))
  return send(res, answer.status ?? 200, answer.body)
}).listen(8001, "0.0.0.0")
