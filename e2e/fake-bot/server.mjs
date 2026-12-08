// Faux bot : répond à la place de l'API interne, note ce qu'il reçoit, simule refus et pannes.
// Aucune dépendance. Les routes /__… servent aux tests.
import { createServer } from "node:http"

const DEFAULTS = [["GET", "^/health$", { status: 200, body: { status: "ok" } }]]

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

const json = (buffer) => {
  try {
    return JSON.parse(buffer.toString("utf8"))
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
  const programmed = answers.find((a) => a.method === req.method && new RegExp(a.path).test(url.pathname))
  const fallback = DEFAULTS.find(([m, p]) => m === req.method && new RegExp(p).test(url.pathname))
  const answer = programmed ?? fallback?.[2]
  // La sonde de santé revient sans cesse : elle n'apprend rien aux tests.
  if (url.pathname !== "/health") calls.push(answer ? call : { ...call, unknown: true })
  if (!answer) return send(res, 599, { detail: `faux bot : route sans réponse ${req.method} ${url.pathname}` })
  if (answer.delayMs) await new Promise((resolve) => setTimeout(resolve, answer.delayMs))
  return send(res, answer.status ?? 200, answer.body)
}).listen(8001, "0.0.0.0")
