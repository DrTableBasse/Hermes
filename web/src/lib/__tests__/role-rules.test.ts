import { describe, expect, it } from "vitest"
import { conditionText, RULE_CONDITIONS } from "@/lib/role-rules"

const seniority = (value: string) =>
  conditionText({ condition_type: "seniority_years", condition_value: value, achievement_name: null })

describe("condition seniority_years", () => {
  it("écrit « 1 an » au singulier et « N ans » au pluriel", () => {
    expect(seniority("1")).toBe("Ancienneté ≥ 1 an")
    expect(seniority("3")).toBe("Ancienneté ≥ 3 ans")
  })

  it("figure dans la liste des conditions", () => {
    expect(RULE_CONDITIONS).toContainEqual({ key: "seniority_years", label: "Ancienneté (années)" })
  })
})
