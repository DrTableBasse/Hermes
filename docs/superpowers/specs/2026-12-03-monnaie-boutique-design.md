# Chantier 3 — WafiPiece et boutique

Statut : décidé par Claude (carte blanche de l'utilisateur, 2026-12-03). Modifiable.

## Règle absolue
La WafiPiece ne s'achète jamais avec de l'argent réel et ne se convertit en rien de réel.

## Tranche 1 : le socle (cette livraison)
- **Barème** (fixé par l'utilisateur le 2026-12-03) : message récompensé (un par minute) : 10 XP et 1 pièce ;
  vocal : 10 XP par quart d'heure cumulé dans la journée et 5 pièces à l'heure ; quête : 25 pièces.
- **Plafonds par jour** (Europe/Paris, valeurs choisies par Claude, modifiables) : 500 XP d'activité (messages et
  vocal, avant bonus et boost ; quêtes à part) et 50 pièces toutes sources d'activité. L'XP ne se dépense pas.
- **Registre** : `wafi_ledger` (jamais modifié) et `wallets` (solde `>= 0`). Tout mouvement passe par la
  fonction SQL `wafi_move`, tout achat par `wafi_buy` : débit, registre et achat dans une transaction.
- **Boutique** : trois sortes d'articles, entièrement automatiques : rôle (temporaire ou définitif, choisi par
  le staff), titre de profil, protège-série (sauve la série vocale après exactement un jour manqué).
- **Rôles** : débit d'abord, rôle ensuite ; si Discord refuse, remboursement inscrit au registre. Les rôles
  temporaires sont retirés par une boucle qui repart après un redémarrage. Un rôle géré par une règle
  automatique, un rôle « géré » ou au-dessus du bot ne peut pas être vendu.
- **Staff** : ajouter ou retirer des pièces avec un motif obligatoire (droit `settings.manage`).
- **Discord** : `/portefeuille`, `/boutique`, `/acheter`, `/pieces` (staff).
- **Site** : `/boutique` (solde, achat, historique), `/admin/boutique` (articles, pièces d'un membre).
- **Un seul moteur** : seul le bot débite et crédite ; web-api lit la base et relaie les achats au bot.

## Plus tard
- Tranche 2 : paris lancés par le staff (question à choix fixes, pot partagé au prorata), tombola, boost d'XP,
  `/donner` avec âge minimal du compte et plafond journalier.
- Tranche 3 : salon vocal personnel et publicité payante (validation du staff).
- Pas de texte libre (nom ou couleur de rôle personnalisés) sans modération.

## Tranche 2a : dons et boost (décisions)
- **Portefeuille infini** : seulement les articles de la boutique sont gratuits. Dons, mises et billets débitent le
  solde réel : l'infini ne crée jamais de pièces (le staff a `/pieces`, qui laisse une trace).
- **`/donner`** : 100 pièces par jour envoyées, 100 reçues ; compte Discord de 30 jours et 7 jours sur le serveur.
- **Boost d'XP** : ×2, cumulé (multiplié) avec le bonus de série, un seul actif à la fois ; compte dans le
  classement de la semaine ; n'augmente pas les gains de pièces.
- **Tombola et paris** (à venir) : lots internes au serveur uniquement, jamais de valeur réelle.

## Approches envisagées
- Solde calculé à chaque lecture : simple, mais débit concurrent difficile à interdire. Rejeté.
- Logique dupliquée bot / web-api : deux endroits à tenir d'accord. Rejeté.
- **Retenu** : fonctions SQL atomiques, appelées par le bot seul.
