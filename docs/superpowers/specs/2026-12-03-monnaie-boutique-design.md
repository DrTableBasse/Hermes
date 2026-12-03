# Chantier 3 — WafiPiece et boutique

Statut : décidé par Claude (carte blanche de l'utilisateur, 2026-12-03). Modifiable.

## Règle absolue
La WafiPiece ne s'achète jamais avec de l'argent réel et ne se convertit en rien de réel.

## Tranche 1 : le socle (cette livraison)
- **Barème** (fixé avec l'utilisateur le 2026-12-03 : les pièces se méritent) : quêtes du jour et de la semaine,
  une par difficulté, 3 / 6 / 10 pièces, hors plafonds ; bump 5 pièces (2 payés par membre et par jour) ; passif
  faible : vocal 1 par heure, messages 1 pour 30 récompensés (2 au plus), 5 par jour en tout.
- **Plafonds hors quêtes** : 60 pièces par jour, 300 par semaine (lundi, Europe/Paris).
- **XP** (ne se dépense pas) : message récompensé (un par minute) 10 ; vocal 10 par quart d'heure ; 500 par jour.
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

## Tranche 2b : tombola et paris (2026-12-03)

- Discord d'abord, annonce à boutons et saisie du montant dans une fenêtre ; site plus tard.
- Écarté : lot en texte libre (risque de lot à valeur réelle), création de pièces par une cote fixe.
- Tombola : billet 1 à 100 pièces, 20 billets au plus par membre, lot = pot ou article de la boutique.
- Pari : 2 à 4 choix, mise de 100 au plus, pari mutuel arrondi à l'inférieur (le reste disparaît),
  sans gagnant tout est rendu, sans résultat après 7 jours tout est rendu.
