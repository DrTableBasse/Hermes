import type { MetadataRoute } from "next"

/** Manifeste d'application : requis sur iPhone pour recevoir des notifications (site ajouté à l'écran d'accueil). */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "SaucisseLand",
    short_name: "SaucisseLand",
    description: "La communauté multi-gaming des Généraux Saucisses.",
    start_url: "/",
    display: "standalone",
    lang: "fr",
    background_color: "#0C0E1A",
    theme_color: "#0C0E1A",
    icons: [
      { src: "/icon.png", sizes: "any", type: "image/png" },
      { src: "/apple-icon.png", sizes: "any", type: "image/png" },
    ],
  }
}
