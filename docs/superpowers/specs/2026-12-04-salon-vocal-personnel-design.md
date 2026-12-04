# Salon vocal personnel (fin du chantier 3)

## Intention

Donner aux membres une nouvelle raison de dépenser leurs WafiPièces : louer un salon vocal à eux, comme un abonnement à la semaine, sans affaiblir la modération.

## Objectifs

- Louer un salon à 50 pièces par semaine, une semaine minimum, un seul salon par membre.
- Prévenir avant la suppression (48 h, 24 h, 2 h) en MP et sur le site.
- Conserver les messages écrits du salon, « sait-on jamais ».

## Non-objectifs et anti-objectifs

- Pas de renouvellement automatique : aucun débit sans un clic du locataire.
- Pas de salon textuel séparé (on utilise le chat intégré au salon vocal).
- Pas d'enregistrement audio.
- Échec si : un locataire peut écarter le staff ou le bot, contourner un mute, être débité sans obtenir son salon, ou perdre du temps payé en renouvelant.

## Approches

1. **Article de boutique + table de locations dédiée (retenu).** Visible dans `/boutique` et sur `/boutique`, prix réglable sur `/admin/boutique`, échéances, rappels et réglages dans leur propre table.
2. Système séparé (`/salon louer`, page à part) : un peu plus simple, mais un second endroit où dépenser et un réglage de prix à part. Écarté.
3. Tout dans `shop_purchases` : le moins de code, mais l'achat classique ne gère ni renouvellement, ni rappels, ni réglages. Écarté.

## Location

- Nouveau type d'article `voice_room` (contrainte `shop_items_kind_check`). L'article est créé par la migration au prix de 50 ; sa durée est toujours d'une semaine.
- Paiement d'avance possible : l'échéance ne peut jamais dépasser maintenant + 4 semaines. Renouveler ajoute 7 jours à l'échéance en cours.
- 10 locations simultanées au maximum (réglable). Un seul salon actif par membre (index unique partiel).
- Le débit passe par des fonctions SQL dédiées (location, renouvellement), seules à toucher au solde, qui vérifient ces trois limites sous verrou (`wafi_buy` répond `owned` et ne convient pas). Cas ajoutés à `ci/test-wafi.sql`.
- L'échéance vit uniquement dans la table des locations : le job `expire_due` de la boutique ne doit pas la gérer.
- Débit puis création du salon, avec remboursement si Discord refuse ; réparation au démarrage des locations débitées sans salon (même principe que `_grant` / `repair_ungranted`).
- GroFlex (portefeuille infini) : gratuit, avec les mêmes limites (4 semaines, 10 salons).
- Le renouvellement paie le prix actuel de l'article. Article désactivé : plus de nouvelle location ni de renouvellement.

## Le salon

- Créé dans une catégorie réglable sur `/admin/boutique` ; sans catégorie réglée, la location est refusée sans débit.
- Nom de départ : « Salon de <pseudo> ». Ouvert à tous (selon les droits normaux du serveur).
- Un message de contrôle dans le chat du salon, boutons persistants réservés au locataire : **Renommer, Places, Verrouiller / Ouvrir, Inviter, Expulser, Bloquer / Débloquer**. Il annonce que les messages écrits sont conservés et lisibles par le staff.
- Le locataire n'a **aucune permission de gestion Discord**. Ses permissions propres se limitent à voir et se connecter : une permission « parler » ou « écrire » accordée à un membre passerait outre le rôle `mute`. Même règle pour les invités.
- Les rôles du staff et le bot gardent toujours l'accès. Expulser et Bloquer refusent le staff et les bots.
- Renommer : filtre (mots bloqués de l'automod, mentions, longueur) et délai respectant la limite Discord sur les renommages de salon (environ 2 par 10 minutes, à confirmer).
- Le temps passé dans un salon loué compte comme n'importe quel temps vocal.
- Commandes éventuelles sous des noms uniques (pas de `creer` / `annuler`), chacune avec `@command_enabled()`.

## Échéance

- Rappels à 48 h, 24 h et 2 h : MP avec les boutons **Renouveler** (1 semaine) et **Abandonner le salon**, et notification sur le site. MP fermés : la notification du site suffit. Chaque rappel n'est envoyé qu'une fois ; après un arrêt du bot, seul le plus proche de l'échéance part. Un renouvellement réarme les rappels.
- **Abandonner** : arrête les rappels ; le salon reste jusqu'à la fin du temps payé, sans remboursement. Renouveler reste possible depuis le site ou le salon.
- À l'échéance, le salon est supprimé (membres déconnectés). Une suppression refusée par Discord est retentée.
- Les réglages (nom, places, verrou, bloqués) ne sont pas repris dans une location ultérieure.

## Cas limites

- Le locataire quitte le serveur ou est banni : la location se termine, salon supprimé, sans remboursement.
- Salon supprimé à la main par le staff : location terminée, sans remboursement automatique (le staff dispose de `/pieces`).
- Locataire sous mute automod : il ne peut pas louer ; une location en cours continue. Il peut renouveler ou abandonner, mais tous les boutons de gestion lui sont refusés (renommer serait un moyen d'écrire en public). À la levée, le locataire d'un salon verrouillé retrouve son accès (aussitôt, et par la boucle si le bot était arrêté) ; les invités mutés sont à réinviter. *(choix du rédacteur)*

## Pouvoirs du staff

- Depuis `/admin/boutique` : **Terminer la location** (salon supprimé, sans remboursement automatique ; `/pieces` au besoin) et **interdire un membre de location**, ou lever l'interdiction. Un membre interdit ne peut ni louer ni renouveler. Droit `settings.manage`.

## Journal des messages

- Chaque message du chat d'un salon loué est enregistré à l'arrivée, avec ses modifications et suppressions (la version d'origine est conservée). Les pièces jointes sont notées par leur nom et leur lien, non copiées ; la page du journal signale que ces liens Discord peuvent avoir expiré.
- Lecture réservée au staff (`moderation.view`), sur le site, avec la même protection que les transcriptions de tickets (échappement `utils/transcript.py`, en-têtes isolés).
- Effacement automatique 90 jours après la fin de la location.

## Site

- `/boutique` : louer, voir son salon et son échéance, renouveler, abandonner. web-api relaie au bot (`/shop/*` ou `/voice-rooms/*`), ne débite jamais lui-même.
- `/admin/boutique` : prix, catégorie, nombre maximum de salons, liste des locations avec accès aux journaux.

## Laissé au réalisateur

Schéma des tables, découpage des modules, textes des messages, fréquence des boucles.

## Tests

Tests bot et web-api sur les règles (limites, droits des boutons, rappels, journal), test SQL des fonctions, puis essai réel en salon staff avant l'annonce aux membres.
