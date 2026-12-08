# Registre des traitements (RGPD, article 30) — SaucisseLand

Responsable : DrTableBasse (identité civile à compléter dans l'exemplaire privé, jamais dans ce dépôt).
Contact : contact@saucisse-land.fr, ou ticket sur le site ou le serveur. Mis à jour le 2026-12-08. Texte public : `mentions-legales.md`.

| Traitement | Personnes | Données (tables) | Base | Destinataires | Durée appliquée |
|---|---|---|---|---|---|
| Connexion au site | membres connectés | `user`, `account` (jetons Discord), `session` (IP, navigateur) | contrat | administrateurs | session ; compte : 2 ans après le départ du serveur |
| Activité et ludification | membres du serveur | `user_voice_data`, `user_*_stats`, `user_xp`, `*_streaks`, `activity_daily`, `member_tenure`, classements | intérêt légitime | public (profils, classements) | tant que membre ; effacé 2 ans après le départ |
| Contributions | membres | commentaires, votes, LFG, événements, suggestions, publicités, galerie | contrat / intérêt légitime | public, équipe | tant que membre ; 2 ans après le départ : supprimé ou anonymisé (« Ancien membre ») ; transcriptions d'événement 90 j |
| Support | membres | `tickets` (réponses, transcription HTML), salon de transcriptions Discord | contrat | équipe `tickets.manage` | fermés : 2 ans après le départ (3 ans si ticket de sanction) ; le texte dans le ticket d'un autre reste ; transcriptions envoyées dans le salon Discord : non purgées |
| Boutique | membres | `wallets`, `wafi_ledger`, `shop_purchases`, mises, locations | contrat | membre, équipe | tant que membre ; 2 ans après le départ (`wafi_forget`) |
| Modération | membres | `warn`, `automod_*`, `appeals`, `member_checks`, sanctions | intérêt légitime | équipe | 3 ans après le départ, et tant que dure un ban Discord |
| Journal Discord et du site | membres, visiteurs | `audit_events` (dont texte des messages supprimés ou modifiés), `site_requests` | intérêt légitime | équipe habilitée ; IP : administrateurs | 365 j ; 90 j |
| Salons vocaux loués | locataires et invités | `voice_rental_messages` | intérêt légitime | `moderation.view` | 90 j après la location |
| Anniversaires, notifications | volontaires | `birthdays`, `push_subscriptions` | consentement | public (annonce) ; service de notification | jusqu'au retrait ; au plus 2 ans après le départ |
| Confessions | auteurs | salon de log Discord, `audit_events` | intérêt légitime | administrateurs | salon : sans limite ; journal : 365 j |
| Sauvegardes et alertes | tous | copie de la base et des médias ; logs nettoyés joints aux alertes | intérêt légitime (sécurité) | administrateurs, Discord | 7 jours, 4 semaines, 6 mois (une donnée purgée y reste au plus 6 mois) |

Purge : délais de départ appliqués chaque nuit à 04:30 (voir CLAUDE.md, « Purge RGPD »). Rapport : `audit_events` (kind `rgpd`), nombres seulement.

Transferts hors UE : Discord (DPF et clauses types), YouTube et Twitch (à l'ouverture d'un lecteur), services de notification des navigateurs.

Mesures de sécurité : droits par rôle, web-api et base non exposées, secrets masqués dans les journaux, sauvegardes testées, alertes de panne.

## Demandes de droits

Répondre sous un mois. Noter ici la date, le type de demande et la suite donnée (sans données du demandeur autres que son identifiant).

Copie des données : le membre connecté la télécharge seul sur `/profil`. Accès sans connexion (par e-mail seulement) :

1. Recevoir la demande par e-mail à contact@saucisse-land.fr.
2. La faire confirmer par message privé depuis le compte Discord concerné ; si la personne n'y a plus accès, demander une preuve raisonnable, au cas par cas (un e-mail ne prouve pas à qui appartient un compte).
3. Sur le serveur : `docker compose exec -T web-api python -m rgpd <identifiant Discord> > export.zip`.
4. Envoyer le fichier en réponse, puis le supprimer.
5. Noter la demande ici.

## Violations de données

Noter toute violation (date, faits, effets, mesures). Notifier la CNIL sous 72 h sauf absence de risque.
