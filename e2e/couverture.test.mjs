import assert from "node:assert/strict"
import { test } from "node:test"

import { bilan } from "./couverture.mjs"

const route = (method, path) => ({ method, route: path })
const routes = [route("POST", "/a"), route("POST", "/b"), route("DELETE", "/c")]
const vide = { manquantes: [], inutiles: [] }

test("tout appelé ou exempté : rien à signaler", () => {
  const exemptions = [{ ...route("DELETE", "/c"), motif: "aucun formulaire" }]
  assert.deepEqual(bilan(routes, [route("POST", "/a"), route("POST", "/b")], exemptions), vide)
})

test("une route ni appelée ni exemptée manque", () => {
  assert.deepEqual(bilan(routes, [route("POST", "/a"), route("DELETE", "/b")], []).manquantes, ["POST /b", "DELETE /c"])
})

test("une exemption d'une route appelée, disparue ou sans motif est signalée", () => {
  const exemptions = [
    { ...route("POST", "/a"), motif: "aucun formulaire" },
    { ...route("POST", "/disparue"), motif: "aucun formulaire" },
    { ...route("DELETE", "/c"), motif: "  " },
  ]
  assert.deepEqual(bilan(routes, [route("POST", "/a"), route("POST", "/b")], exemptions).inutiles, [
    "POST /a : appelée par les tests",
    "POST /disparue : route inconnue",
    "DELETE /c : sans motif",
  ])
})
