# Administration : nouveau design (chantier A)

## Intention
L'administration est « fouillis et tout en bloc » (propriétaire, 2026-12-10) : 21 sections dans une seule barre qui
défile, puis des cartes empilées. Il a choisi le **modèle 1, barre latérale**, parmi cinq maquettes :
https://claude.ai/artifact/TjujsFadatMXq94jdCp1BG (page privée).

## Buts
- Trouver une page d'un coup d'œil, sans faire défiler la navigation.
- Lire une page comme une suite de lignes et d'onglets, pas une pile de cartes.

## Hors sujet
- Aucune nouvelle fonctionnalité, aucune route, aucun changement de droits ou d'URL.
- La liste « À traiter » et la recherche du modèle 4 (proposées « plus tard », non demandées).
- Les boutons de test : chantier B (`2026-12-10-admin-tests-design.md`).
- Le reste du site.

## Approches
| Approche | Contrepartie | |
|---|---|---|
| Navigation et composants communs d'abord, puis les pages une à une | Pages anciennes et neuves coexistent un moment | **retenue** |
| Refonte des 21 pages en une livraison | Gros diff, difficile à relire et à essayer | écartée |
| CSS seul sur les cartes existantes | Ne règle pas la navigation | écartée |

Modèle choisi par le propriétaire ; l'ordre de réalisation est un choix de Claude.

## Navigation (choix de Claude, vus sur la maquette, non validés un par un)
Barre latérale à gauche, titres de famille toujours dépliés, dans cet ordre :
- **Accueil** : Vue d'ensemble, Analytique
- **Modération** : Modération, Automod, Tickets, Galerie
- **Communauté** : Quêtes, Événements, Boutique, Jeux, Streamers
- **Site** : Contenus, État-major
- **Serveur Discord** : Salons, Rôles, Règles, Commandes, Permissions
- **Système** : Réglages, Accès, Journal du site

- La famille s'ajoute à `web/src/lib/admin-sections.ts`. `adminEntryHref` doit garder la même cible qu'aujourd'hui.
- Une section non autorisée n'apparaît pas ; une famille vide non plus ; la page courante garde `aria-current`.
- Sous 900 px de large : la barre devient un bouton « Menu » qui ouvre la même liste groupée.
- La largeur du cadre passe de 1200 à environ 1400 px pour ne pas écraser les tableaux.

## Contenu des pages
- Titre, une phrase, puis des onglets quand la page a plusieurs usages (Automod : Réglages, Cas ouverts, Journal,
  Rapport de la semaine). L'onglet est dans l'URL, pour qu'un lien et le retour arrière le gardent.
- Un réglage = une ligne : nom et aide à gauche, champ à droite, séparée par un filet. Chaque ligne peut recevoir
  une action et un résultat sous elle (utilisé par le chantier B).
- Les cartes restent pour ce qui est une liste d'objets (streamers, jeux, galerie).
- Couleurs et polices du site inchangées.

## Contraintes
- Les ancres `/admin/reglages#setting-<clé>` continuent de fonctionner.
- Tests vitest et parcours e2e adaptés, pas supprimés : un contenu passé dans un onglet doit rester atteint.
- Les noms accessibles se comparent par sous-chaîne en e2e (voir `CLAUDE.md`).

## Livraisons
1. Navigation, ligne de réglage, onglets ; Réglages et Automod convertis.
2. Les autres pages, par famille.

## Laissé au réalisateur
Découpage des composants, espacements, liste exacte des onglets des autres pages.
