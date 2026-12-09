// Garde-fou : chaque route qui modifie quelque chose (routes.json) a été appelée avec succès pendant les
// tests, ou porte une exemption motivée. Lit le journal de web-api. `--rapport` : liste sans échouer.
import { readFileSync } from "node:fs"
import { pathToFileURL } from "node:url"

const key = ({ method, route }) => `${method} ${route}`

export function bilan(routes, appelees, exemptions) {
  const known = new Set(routes.map(key))
  const called = new Set(appelees.map(key))
  const exempt = new Set(exemptions.map(key))
  const inutiles = exemptions.flatMap((exemption) => {
    const name = key(exemption)
    if (!known.has(name)) return [`${name} : route inconnue`]
    if (called.has(name)) return [`${name} : appelée par les tests`]
    return exemption.motif?.trim() ? [] : [`${name} : sans motif`]
  })
  return { manquantes: [...known].filter((name) => !called.has(name) && !exempt.has(name)), inutiles }
}

async function main() {
  const { default: pg } = await import("pg")
  const read = (file) => JSON.parse(readFileSync(new URL(file, import.meta.url), "utf8"))
  const client = new pg.Client({ host: "127.0.0.1", port: 3102, user: "hermes", password: "e2e", database: "hermes" })
  // web-api vide sa file de journal toutes les 2 s.
  await new Promise((resolve) => setTimeout(resolve, 3000))
  await client.connect()
  const { rows } = await client.query("SELECT DISTINCT method, route FROM site_requests WHERE status < 400")
  await client.end()

  const routes = read("./routes.json")
  const { manquantes, inutiles } = bilan(routes, rows, read("./exemptions.json"))
  console.log(`\nCouverture : ${routes.length - manquantes.length}/${routes.length} routes appelées ou exemptées.`)
  for (const name of manquantes) console.log(`  sans cas : ${name}`)
  for (const name of inutiles) console.log(`  exemption à retirer : ${name}`)
  if (!process.argv.includes("--rapport") && (manquantes.length || inutiles.length)) process.exitCode = 1
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main()
