import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"
import { ArticleCard } from "@/components/articles/article-card"
import type { Article } from "@/lib/api/types"

afterEach(cleanup)

const ARTICLE: Article = {
  id: 1, author_id: null, title: "Titre", slug: "titre", content: "Texte", cover_image_url: null, published: true,
  created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z", tags: [], author: null,
}

describe("ArticleCard", () => {
  it("auteur anonymisé par la purge RGPD : « Par Ancien membre »", () => {
    render(<ArticleCard article={ARTICLE} />)
    expect(screen.getByText("Ancien membre")).toBeTruthy()
    expect(screen.queryByText("—")).toBeNull()
  })
})
