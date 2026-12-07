# Registre des traitements (RGPD, article 30) — SaucisseLand

Responsable : DrTableBasse (identité civile à compléter dans l'exemplaire privé, jamais dans ce dépôt).
Contact : contact@saucisse-land.fr, ou ticket sur le site ou le serveur. Mis à jour le 2026-12-08. Texte public : `mentions-legales.md`.

| Traitement | Personnes | Données (tables) | Base | Destinataires | Durée appliquée |
|---|---|---|---|---|---|
| Connexion au site | membres connectés | `user`, `account` (jetons Discord), `session` (IP, navigateur) | contrat | administrateurs | session ; compte : sans limite |
| Activité et ludification | membres du serveur | `user_voice_data`, `user_*_stats`, `user_xp`, `*_streaks`, `activity_daily`, `member_tenure`, classements | intérêt légitime | public (profils, classements) | sans limite |
| Contributions | membres | commentaires, votes, LFG, événements, suggestions, publicités, galerie | contrat / intérêt légitime | public, équipe | sans limite ; transcriptions d'événement 90 j |
| Support | membres | `tickets` (réponses, transcription HTML), salon de transcriptions Discord | contrat | équipe `tickets.manage` | sans limite |
| Boutique | membres | `wallets`, `wafi_ledger`, `shop_purchases`, mises, locations | contrat | membre, équipe | sans limite |
| Modération | membres | `warn`, `automod_*`, `appeals`, `member_checks`, sanctions | intérêt légitime | équipe | sans limite |
| Journal Discord et du site | membres, visiteurs | `audit_events` (dont texte des messages supprimés ou modifiés), `site_requests` | intérêt légitime | équipe habilitée ; IP : administrateurs | 365 j ; 90 j |
| Salons vocaux loués | locataires et invités | `voice_rental_messages` | intérêt légitime | `moderation.view` | 90 j après la location |
| Anniversaires, notifications | volontaires | `birthdays`, `push_subscriptions` | consentement | public (annonce) ; service de notification | jusqu'au retrait |
| Confessions | auteurs | salon de log Discord, `audit_events` | intérêt légitime | administrateurs | salon : sans limite ; journal : 365 j |
| Sauvegardes et alertes | tous | copie de la base et des médias ; logs nettoyés joints aux alertes | intérêt légitime (sécurité) | administrateurs, Discord | 7 jours, 4 semaines, 6 mois |

Transferts hors UE : Discord (DPF et clauses types), YouTube et Twitch (à l'ouverture d'un lecteur), services de notification des navigateurs.

Mesures de sécurité : droits par rôle, web-api et base non exposées, secrets masqués dans les journaux, sauvegardes testées, alertes de panne.

## Demandes de droits

Répondre sous un mois. Noter ici la date, le type de demande et la suite donnée (sans données du demandeur autres que son identifiant).

## Violations de données

Noter toute violation (date, faits, effets, mesures). Notifier la CNIL sous 72 h sauf absence de risque.
