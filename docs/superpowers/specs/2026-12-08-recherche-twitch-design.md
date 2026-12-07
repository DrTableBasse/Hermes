# Recherche d'une chaîne Twitch avec son logo

## Intention
Sur `/admin/streamers`, choisir la bonne chaîne quand on ne connaît pas le pseudo exact : on tape, on voit logo et nom, on clique.

## Approches
- **Retenue** : recherche Twitch (`search/channels`, clés déjà configurées) relayée site → web-api → bot, liste en direct.
- Écartée pour l'instant : YouTube (clé absente, environ 100 recherches par jour avec la clé gratuite).

## Design
- Dès 2 caractères, après une courte pause de frappe : 8 résultats au plus (logo, nom, @pseudo, « En direct »), le pseudo exact en tête.
- Un clic choisit la chaîne ; son logo reste affiché. Saisir un pseudo exact ou une adresse marche toujours.
- Le logo apparaît aussi sur les fiches Twitch existantes (lu chez Twitch, gardé 1 h en mémoire, aucune migration). Twitch muet : la liste des fiches s'affiche sans logo.
- Droit `streamers.manage`.

## Plan
1. bot : `live_alerts.twitch_search`, logos dans `listing()`, `GET /live-alerts/twitch-search`.
2. web-api : `GET /admin/stream-alerts/twitch-search?q=` (2 à 100 caractères pour accepter une adresse collée, 30/minute).
3. web : `api.admin.searchTwitch`, liste de résultats dans le formulaire d'ajout, logos sur les fiches.
