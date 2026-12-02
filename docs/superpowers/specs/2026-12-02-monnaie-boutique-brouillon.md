# Chantier 3 — Monnaie (WafiPiece) et boutique — BROUILLON

Statut : brouillon de brainstorming, rien n'est décidé ni codé. Date : 2026-12-02.

## Intention

Une monnaie du serveur, la **WafiPiece**, avec une boutique pour la dépenser. Elle sert de base aux récompenses du starboard, aux paris et aux tournois des chantiers suivants.

## Directions retenues (mélange A + B + C)

- **A. Récompense de l'activité** : gain par messages, vocal, quêtes, séries, succès, avec plafond journalier ; dépense dans une boutique.
- **B. Entre membres** : don de pièces, paris, mise en dépôt (mise bloquée jusqu'au résultat).
- **C. Contribution** : le staff accorde ou retire des pièces avec un motif ; gains automatiques sur des événements du serveur (suggestion adoptée, bump, starboard) quand ces chantiers existent.

## Ce qui existe déjà

XP et niveaux (`user_xp`), séries (`user_streaks`, multiplicateur d'XP), quêtes hebdo (`xp_reward`), succès, moteur de rôles par niveau (`role_engine`). Aucune monnaie. L'XP ne se dépense pas : il reste séparé des WafiPièces.

## Découpage proposé

1. **Socle (A)** : registre des mouvements (une ligne par mouvement : membre, montant, raison, date ; solde calculé, jamais négatif), gains avec plafond, `/portefeuille`, boutique Discord + site, catalogue géré depuis `/admin`.
2. **Entre membres (B)** : `/donner` (limite journalière, journal visible du staff), mise en dépôt, paris.
3. **Contribution (C)** : `/pieces donner` et page admin (motif obligatoire, tout est tracé), gains automatiques branchés plus tard.

## Boutique — souhaits de l'utilisateur

- **Rôles** : couleur ou nom personnalisé, temporaires ou définitifs, prix différents.
- **Vocal à soi** : salon vocal géré par le membre (nom, places, invités), pour une durée achetée ou définitif. À préciser.
- **Publicité** : annonce payante (stream, serveur ami, projet) dans un salon dédié ; validation par le staff, fréquence limitée. À préciser.
- **Donner des points** : `/donner`.
- **Paris** : à préciser (voir questions).

## Autres idées proposées

- Protège-série (sauve la série quand on manque un jour).
- Boost d'XP temporaire (×1,5 pendant 24 h, prix élevé).
- Titre et badge sur le profil et le classement du site.
- Offrir un article à un autre membre.
- Tombola hebdomadaire (billets en WafiPièces, lot ajoutable par le staff).
- Message épinglé pendant une journée.
- Salon textuel perso pour un groupe d'amis.

Proposition d'ouverture : les cinq souhaits + protège-série + titre ; le reste ensuite.

## Choix par défaut (modifiables)

- L'XP et les WafiPièces restent séparés.
- Le solde ne peut jamais être négatif.
- Un seul serveur.

## Questions ouvertes

- Paris : duels entre deux membres, paris sur les résultats de tournois ou de matchs, paris du serveur (par exemple « premier du classement cette semaine »), autre ?
- Vocal perso : temporaire (durée achetée) ou définitif ? Un seul par membre ?
- Publicité : prix, fréquence maximale, qui valide, durée d'affichage.
- Rythme de gain (exemple : 1 pièce toutes les 5 minutes de vocal, plafond de 100 par jour) et prix de départ.
- Rôles : liste fixe choisie par le staff ou personnalisation libre (couleur, nom) ?
- Plafonds et protections contre les abus (comptes multiples, échanges truqués).
