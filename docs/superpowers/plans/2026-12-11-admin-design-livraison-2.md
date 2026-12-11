# Administration, nouveau design, livraison 2

**Spec :** `docs/superpowers/specs/2026-12-10-admin-design-design.md`
**But :** les autres pages en sections à filet, lignes et onglets.
**Exécution :** en ligne sur `feat/admin-design`, relecture à la fin (consignes du week-end du 2026-12-11).

## Contraintes
- Aucune route, aucun droit, aucune URL ne change ; l'onglet est dans `?onglet=`.
- Noms accessibles inchangés ; tests adaptés, pas supprimés.
- Un contenu d'onglet reste monté ; les messages de succès et d'erreur sont hors des onglets.
- Les cartes restent pour les listes d'objets (streamers, jeux, galerie, état-major) et les chiffres (analytique).

## À surveiller
1. Un `?onglet=` d'une autre page ou inconnu montre l'onglet par défaut.
2. Le journal de modération garde `onglet` quand ses filtres réécrivent l'URL.
3. Un ancien lien filtré (`/admin/moderation?kind=…`) ouvre l'onglet Journal.
4. Cliquer un membre dans le journal ramène à sa fiche et l'amène à l'écran.
5. Sans le droit d'un onglet, il n'existe pas ; un seul onglet : pas de barre d'onglets.

## Onglets par page
| Page | Onglets (`id`) |
|---|---|
| Boutique | Articles (`articles`), Pièces (`pieces`), Publicités (`publicites`), Salons vocaux (`vocaux`) ; les trois premiers avec `settings.manage` |
| Événements | À venir (`avenir`), Passés (`passes`), Réglages (`reglages`, `settings.manage`) |
| Tickets | Historique (`historique`), Types (`types`) |
| Contenus | Règlement (`reglement`), Mentions légales (`mentions-legales`), Grades (`grades`) |
| Quêtes | En cours (`encours`), Bibliothèque (`bibliotheque`) |
| Modération | Sanctions (`sanctions`), Journal (`journal`) |
| Accès | Rôle par rôle (`roles`), Par groupe (`groupe`) |
| Rôles | Rôles (`roles`), Attribution en lot (`lot`, `members.roles`) |
| Permissions, Journal du site | onglets existants, désormais dans l'URL |

Commandes, Règles, Salons, Streamers, Jeux, Galerie, État-major, Analytique : un seul usage, pas d'onglet.

## Tâche 1 : onglets génériques
- `components/admin/tabs.tsx` : `useUrlTab(ids: string[], fallback?: string): [string | null, (id) => void]`
  (`null` hors routeur) ; `AdminTabs({ tabs, fallback?, children })` fournit l'onglet courant par contexte et
  rend la barre seulement s'il y a au moins deux onglets ; `TabPane` lit le contexte (sans contexte : visible) ;
  `useCurrentTab()`, `showTab(id)`, `tabClass(active)`. Le lien d'un onglet garde les autres paramètres.
- `setting-row.tsx` : `FlatSection(props: ComponentProps<"section">)` : filet, sans carte.
- Automod passe à la nouvelle forme (`<AdminTabs tabs>…</AdminTabs>`).
- Tests `tabs.test.tsx` : défaut, onglet demandé, inconnu, hors routeur, `fallback`, un seul onglet sans barre,
  paramètres conservés dans le lien.

## Tâche 2 : pages à onglets
- Une page par ligne du tableau ci-dessus ; `Panel` → `FlatSection` dans les composants touchés ; réglages des
  événements, des publicités et des salons loués en `SettingRow`.
- `audit-journal.tsx` : la réécriture d'URL garde `onglet`.
- `moderation-panel.tsx` : `fallback="journal"` si l'URL porte des filtres ; clic sur un membre du journal →
  `showTab("sanctions")` puis défilement jusqu'à la fiche.
- `permissions-tabs.tsx`, `site-journal.tsx` : `useUrlTab`, rôles ARIA et clavier inchangés.
- Tests : un par comportement de « À surveiller » 2 à 5.

## Tâche 3 : pages sans onglet
- Vue d'ensemble : « Réglages à vérifier » et « Outils » (rangés par famille) en lignes ; une phrase pour chaque
  section.
- Commandes : une ligne par commande.
- Clés Twitch et YouTube : section à filet.

## Tâche 4 : e2e et vérification
- `e2e/tests/*.spec.ts` : ajouter `?onglet=` là où un contenu a changé d'onglet.
- `npm test`, `npm run lint`, `npx tsc --noEmit` dans `node:26` ; `sh e2e/run.sh` ; relecture ; commit.
