# Fermer un ticket depuis le site

## Intention
Aujourd'hui seul le bouton Discord (ou `/ticket close`) ferme un ticket. La page `/tickets/[id]` doit pouvoir le faire aussi, avec le même effet.

## Approches
- **Retenue** : sortir la logique de `ticket_manager.close_ticket` dans une fonction commune, appelée par Discord et par le site (web-api puis API interne du bot).
- Écartée : refaire la fermeture dans web-api. Seul le bot peut lire le salon (transcription), le renommer et y écrire.

## Design
- Qui : le propriétaire du ticket ou le staff `tickets.manage`.
- Écran : bouton « Fermer le ticket », confirmation dans la page (pas de boîte du navigateur), puis discussion en « fermé ».
- Effet identique à Discord : transcription envoyée et enregistrée, salon renommé `✅`, supprimé après 48 h, message « Fermé par <pseudo> (via le site) ».
- Refus identique : une publicité en attente de décision bloque la fermeture.
- Journal : une fermeture par le staff est journalisée, pas celle d'un membre sur son propre ticket.
- Double clic ou fermeture simultanée : une seule transcription part.
- Salon supprimé à la main : le ticket se ferme sans transcription.
- Tickets automod et contestation : même règle que sur Discord.

## Non-objectifs
Pas de motif de fermeture, pas de notification au membre, pas de réouverture.
