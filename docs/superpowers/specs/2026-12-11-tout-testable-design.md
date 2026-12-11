# Toute fonctionnalité configurable se teste

## Intention
Règle du propriétaire (2026-12-11) : tout ce qui se configure doit pouvoir être testé, pour qu'un mauvais réglage se
voie avant le jour où il sert. Prolonge `2026-12-10-admin-tests-design.md`.

## Objectif
- **Voir le résultat** : chaque réglage a son « Vérifier » ; ce qu'Hermes publie à cause d'un réglage a son essai dans
  le salon d'essai.
- **Simuler les règles** : « que se passerait-il pour ce membre ? » sans rien modifier.

Hors sujet : serveur ou base de test, tests programmés, historique des résultats, essais en message privé.

## Approches
| Approche | Contrepartie | |
|---|---|---|
| Jouer la vraie règle puis tout annuler (transaction annulée pour les règles en base, aucune action Discord) | Il faut prouver que rien ne s'échappe | **retenue** |
| Récrire chaque règle en lecture seule | Deux versions d'une règle, la simulation finit par mentir | écartée |
| Copie d'essai d'Hermes | Lourd, et ne teste pas les réglages réels | écartée |

## Règles impératives
- Essais : celles du design du 2026-12-10 (salon d'essai, même code de rendu, aucune mention, composants morts,
  préfixe « Essai », aucune écriture).
- Simulations : aucune écriture durable, aucun appel qui modifie Discord ; chaque simulation a un test qui compare la
  base avant et après ; un refus simulé est un résultat, jamais une `ERROR`.
- Garde-fou : un test échoue si un réglage de salon n'a ni essai ni raison écrite de ne pas en avoir.

## Livraisons
1. Essais manquants : démarrage, confession, actualité anime, rôles à réaction, rappel de bump, journaux (général,
   administration, vocal, messages, bump) et alerte de santé. Les succès débloqués ne publient rien sur Discord ;
   `gallery_channel` et `bump_channel` ne font que lire : « Vérifier » suffit.
2. Simulations boutique (achat d'un article par un membre), quêtes (ce qu'une quête paierait), commandes (ce membre
   peut-il lancer cette commande).
3. Le reste, après inventaire page par page (jeux, tickets, événements, XP, rôles loués, salons vocaux…).

## Choix de Claude
- Les messages privés (rappels) s'essaient dans le salon d'essai, pas en MP.
- Droit demandé : celui de la page d'où le réglage se modifie.
