# Rôles à louer et Super-Membre — design court (à approuver)

## Intention
La location d'un rôle est un luxe rare. Les titres de profil restent les décorations courantes.

## Articles (30 jours, réglés sur /admin/boutique, sans code)
- Rôle décoratif : 5 000 pièces (Princesse, le prince ; nouveaux rôles à confirmer).
- ⭐ Super-Membre (1336395680209698997) : 10 000 pièces.

## Approches
1. Liste d'exceptions dans le code (retenue) : les rôles listés peuvent ouvrir un salon.
2. Case dans l'admin : plus souple, mais migration, UI et risque de vendre un salon privé par erreur.

## Changements
- `bot/utils/shop.py` : liste des rôles autorisés à ouvrir des salons (Super-Membre au départ ; en ajouter
  un = une ligne). Pour eux, seul le refus « voir le salon » est levé ; pouvoirs (serveur ou salon),
  rôles gérés et rôles utilisés par Hermes restent refusés.
- Rappel en MP 48 h avant la fin d'un rôle loué, une fois par échéance (migration 046).
- Don PayPal = Super-Membre à vie, attribué par le staff comme aujourd'hui. Si le membre le loue à ce
  moment-là, une commande staff rend son achat de Super-Membre (lui seul) définitif, sinon le rôle serait retiré à l'échéance.
  Les pièces déjà payées ne sont pas rendues.
- Les détenteurs actuels de Super-Membre (donateurs) ne sont jamais touchés.

## Non-objectifs
Renouvellement anticipé, intégration PayPal automatique, tout lien entre argent réel et WafiPièces.
