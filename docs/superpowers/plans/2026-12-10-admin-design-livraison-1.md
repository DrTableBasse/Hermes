# Administration, nouveau design, livraison 1

**Spec :** `docs/superpowers/specs/2026-12-10-admin-design-design.md`
**But :** barre latérale par familles, ligne de réglage et onglets ; Réglages et Automod convertis.
**Exécution :** en ligne, sur la branche `feat/admin-design`, relecture à la fin. Le propriétaire a délégué
(« je te laisse faire », 2026-12-10). Ni route, ni droit, ni URL ne change.

## Contraintes
- `adminEntryHref` et l'ordre de `ADMIN_SECTIONS` inchangés ; `/admin/reglages#setting-<clé>` fonctionne.
- Noms accessibles inchangés (tests vitest et e2e) ; la navigation s'appelle « Administration ».
- Un contenu passé dans un onglet reste monté (les saisies en cours ne se perdent pas).

## À surveiller
1. Un onglet inconnu dans l'URL montre l'onglet par défaut, pas une page vide.
2. Un message d'erreur ou de succès reste visible quel que soit l'onglet.
3. Sur téléphone, le menu se referme après avoir choisi une page.
4. Des cas à trancher restent signalés depuis l'onglet Réglages (nombre sur l'onglet).
5. Une section sans droit n'apparaît pas, une famille vide non plus.

## Tâche 1 : familles et barre latérale
- `web/src/lib/admin-sections.ts` : `ADMIN_FAMILIES: ReadonlyArray<{ label: string; hrefs: AdminSection["href"][] }>`,
  ordre de la spec ; `allowedFamilies(permissions): { label: string; sections: AdminSection[] }[]` (familles vides retirées).
- `web/src/components/admin/admin-nav.tsx` : titres de famille, liens ; sous 900 px un bouton « Menu »
  (`aria-expanded`) ouvre la liste, qui se referme quand le chemin change.
- `web/src/app/[locale]/admin/layout.tsx` : grille `232px + 1fr` dès 900 px, largeur 1400 px.
- Tests `components/admin/__tests__/admin-nav.test.tsx` : chaque section dans exactement une famille ; titres et
  ordre ; famille sans droit absente ; « Menu » bascule `aria-expanded` et se referme au changement de chemin.

## Tâche 2 : onglets et ligne de réglage
- `web/src/components/admin/tabs.tsx` : `AdminTabs({ tabs: { id: string; label: string }[] })` (liens `?onglet=id`,
  `aria-current`), `TabPane({ id, children })`. Onglet courant : `useSearchParams()?.get("onglet")`, parmi
  `reglages | cas | journal | rapport`, sinon `reglages` ; hors routeur (`null`), tout est montré.
- `web/src/components/admin/setting-row.tsx` : `SettingRow({ label, htmlFor?, help?, children })`,
  `SettingSection({ id, title, help?, children })` (région nommée par son titre, filet, pas de carte).
- Tests `tabs.test.tsx` : défaut, onglet demandé, onglet inconnu, hors routeur.

## Tâche 3 : Réglages en lignes
- `settings-panel.tsx` : une colonne de `SettingSection` par groupe, plus de `Panel`.
- `setting-field.tsx` : nom et « Actuel » à gauche, contrôle et retour à droite dès `md`.
- Tests existants verts sans modification de leurs requêtes.

## Tâche 4 : Automod en onglets
- `admin/automod/page.tsx` : `AdminTabs` : Réglages, Cas ouverts (nombre de cas + contestations + comptes), Journal,
  Rapport de la semaine.
- `automod-panel.tsx` : réglages et audit du mute dans `TabPane reglages`, cas dans `cas`, journal dans `journal` ;
  interrupteurs et seuils en `SettingRow`. `moderation-suite-panel.tsx` : contestations et comptes dans `cas`,
  rapport dans `rapport`.
- Test dans `pages.test.tsx` : les 4 onglets, le nombre à trancher.
- `e2e/tests/moderation.spec.ts` : `?onglet=cas` pour les cas, comptes et contestations.

## Vérification
`cd web && npm test && npm run lint && npx tsc --noEmit` ; `sh e2e/run.sh` si Docker tourne ; relecture.
