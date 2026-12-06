import { describe, expect, it } from "vitest"
import { PERMISSIONS } from "../permissions"
import { PRESETS, previewBatch, type BatchActor, type BatchRole } from "../access-batch"

const owner: BatchActor = { is_owner: true, permissions: [] }
const modo: BatchActor = { is_owner: false, permissions: ["moderation.view", "tickets.manage"] }
const role = (id: string, permissions: string[], locked: string | null = null): BatchRole => ({
  id, name: `R${id}`, permissions, locked,
})

describe("PRESETS", () => {
  it("n'utilise que des droits du catalogue, sans doublon", () => {
    for (const p of PRESETS) {
      expect(new Set(p.permissions).size).toBe(p.permissions.length)
      for (const k of p.permissions) expect(Object.hasOwn(PERMISSIONS, k)).toBe(true)
    }
  })
  it("propose Modération, Animation, Contenu et Tout décocher (vide)", () => {
    expect(PRESETS.map(p => p.label)).toEqual(["Modération", "Animation", "Contenu", "Tout décocher"])
    expect(PRESETS.at(-1)?.permissions).toEqual([])
    expect(PRESETS[0].permissions).toContain("moderation.act")
  })
})

describe("previewBatch", () => {
  it("ajout : n'ajoute que ce qui manque, ne retire rien", () => {
    const [r] = previewBatch([role("1", ["tickets.manage"])], ["tickets.manage", "moderation.view"], "add", owner)
    expect(r).toMatchObject({ added: ["moderation.view"], removed: [], status: "changed" })
  })
  it("remplacement : retire ce qui n'est pas coché", () => {
    const [r] = previewBatch([role("1", ["tickets.manage", "admin.view"])], ["admin.view"], "replace", owner)
    expect(r).toMatchObject({ added: [], removed: ["tickets.manage"], status: "changed" })
  })
  it("sans effet : unchanged", () => {
    const [r] = previewBatch([role("1", ["admin.view"])], ["admin.view"], "add", owner)
    expect(r.status).toBe("unchanged")
  })
  it("rôle verrouillé : refusé avec le motif", () => {
    const [r] = previewBatch([role("1", [], "Au-dessus de votre rôle")], ["admin.view"], "add", owner)
    expect(r).toMatchObject({ status: "refused", reason: "Au-dessus de votre rôle" })
  })
  it("droit que l'acteur n'a pas : refusé, nommé", () => {
    const [r] = previewBatch([role("1", [])], ["moderation.view", "settings.manage"], "add", modo)
    expect(r.status).toBe("refused")
    expect(r.reason).toContain("settings.manage")
  })
  it("retirer un droit que l'acteur n'a pas : refusé", () => {
    const [r] = previewBatch([role("1", ["settings.manage"])], [], "replace", modo)
    expect(r.status).toBe("refused")
  })
  it("un droit non possédé mais inchangé ne bloque pas", () => {
    const [r] = previewBatch([role("1", ["settings.manage"])], ["settings.manage", "moderation.view"], "add", modo)
    expect(r).toMatchObject({ status: "changed", added: ["moderation.view"] })
  })
})
