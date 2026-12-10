# Administration : « Vérifier » et « Envoyer un essai » (chantier B)

## Intention
Le propriétaire veut pouvoir tester depuis le site ce qui peut l'être (clés d'API, rôles, salons…) au lieu de
découvrir un mauvais réglage le jour où il sert (2026-12-10). Public : le staff.

## Décisions du propriétaire (2026-12-10)
- Un essai qui envoie un message part **sans aucun ping**.
- Il part dans un **salon d'essai réservé au staff**, pas dans le vrai salon.
- Cela **remplace** « jamais d'envoi d'essai » des alertes live (`2026-12-07-streamers-design.md` et `CLAUDE.md`,
  à mettre à jour à la réalisation).

## Hors sujet
- Créer puis supprimer des rôles ou salons « pour voir ».
- Tester en bloc, programmer des vérifications, garder un historique des résultats.

## Approches
| Approche | Contrepartie | |
|---|---|---|
| Une logique de contrôle unique dans le bot (une route Vérifier, une route Essai, un registre de cibles), un composant commun côté site | Un registre à tenir à jour | **retenue** |
| Une route et un bouton par page | Messages et droits qui divergent | écartée |
| Contrôles calculés par web-api depuis les listes de rôles et salons | Duplique les règles de droits Discord, ne voit ni les clés ni les envois | écartée |

## Vérifier (n'envoie rien, n'écrit rien)
Répond sur place : réussi, ou la liste des problèmes en français, avec quoi faire.
- **Clés Twitch, YouTube** (enregistrées) : la plateforme les accepte-t-elle ? Plateforme muette : « La plateforme ne
  répond pas » (424), jamais « clé invalide ». La clé YouTube est limitée à l'adresse du serveur : le refus
  correspondant doit le dire.
- **Chaque réglage `channel` et `category`** de `settings_registry.py` : existe, bon type, et Hermes a les droits que
  la fonction utilise (voir, écrire, intégrer des liens, fils, créer des salons…). Les droits requis sont déclarés par
  clé, d'après ce que fait le code.
- **Chaque réglage `role`**, et `authorized_roles`, `staff_roles` : existe ; si Hermes le donne : « Gérer les rôles »,
  rôle sous le sien, non géré par Discord, sans pouvoirs dangereux. Un rôle que Hermes ne donne pas (administration…)
  n'est contrôlé que sur son existence. `birthday_role` vide : Hermes peut-il le créer ?
- **Lien d'invitation** : Discord le reconnaît. **Vignettes anime** : l'adresse répond une image (attention aux
  adresses internes : seules les adresses publiques sont contactées).
- **Streamers** (par fiche) : chaîne trouvée, salon et rôle utilisables.
- **Automod** : une phrase saisie → serait-elle supprimée, par quelle règle (mots bloqués, mentions, invitations ; le
  spam en rafale ne se teste pas sur une phrase). Aucun strike, aucun journal automod.
- **Salon d'essai** : Hermes peut y écrire **et aucun rôle hors staff ne le voit**, `@everyone` compris (définition,
  choix de Claude : `admin_role`, `mod_role`, `staff_roles`, rôles administrateurs Discord et rôle d'Hermes). Les
  accès donnés à un membre en particulier sont signalés sans bloquer.
- **Salons et rôles réglés hors du registre** (choix de Claude) : salon d'annonce et catégorie des événements
  (`community_event_config`), salon des publicités, catégorie des salons vocaux loués, salon de journal et rôle mute
  de l'automod, salon réel du panneau de tickets (`ticket_panels`). Mêmes contrôles, bouton sur leur page.
- **Réglages sans effet** (constaté le 2026-12-10) : `member_logs_channel` et `authorized_roles` ne sont lus par aucun
  code. « Vérifier » répond « Hermes n'utilise pas ce réglage », jamais « réussi ». `ticket_panel_channel` ne sert
  qu'au lien du site : « Vérifier » signale s'il diffère du salon réel du panneau. Les retirer est hors sujet.
- Les vérifications existantes (aperçu des règles de rôles, audit du mute) gardent leur fonctionnement.

## Envoyer un essai
- Réglage nouveau `test_channel` « Salon d'essai (staff) ». S'il est créé par Hermes, il est créé privé. Sans lui, ou
  s'il est visible d'un rôle hors staff, le bouton est désactivé et dit pourquoi.
- Cibles : message d'une fiche streamer, accueil et départ, anniversaire, palier d'ancienneté, annonce d'événement,
  publicité, suggestion, panneau de tickets, rapport hebdomadaire de modération. Toute autre annonce découverte à la
  réalisation se propose au propriétaire avant d'être ajoutée.
- Règles impératives :
  - le **même code de rendu** que le vrai message, avec des valeurs d'exemple ;
  - `AllowedMentions.none()` toujours, membre fêté et « Je viens » compris ;
  - message précédé de « Essai » ;
  - **aucun composant actif** : le menu du panneau de tickets et les boutons `cevent:`, `sugg:` sont persistants, un
    clic ouvrirait un vrai ticket. Envoyer sans boutons, ou désactivés avec un `custom_id` inerte ;
  - **aucune écriture** : ni `live_announced`, ni publicité, suggestion, événement, `birthday_payouts`, pièces,
    fil, ni `ticket_panels`.
- Les essais restent dans le salon ; personne ne les efface automatiquement.

## Webhook d'alertes (exception)
Un seul moyen de le tester : envoyer. Bouton « Envoyer une alerte d'essai » : `send_webhook` sans `kind` (donc sans
ping), dans le salon d'alertes. Il vient de web-api, sans passer par le bot.

## Droits, journal, erreurs
- Choix de Claude : chaque bouton demande le droit qui permet de modifier ce qu'il teste (streamers :
  `streamers.manage` ; événements : `settings.manage` ; types et panneau de tickets : `tickets.manage` ; réglages et
  salon d'essai : `settings.manage`). Phrase automod : `moderation.view`. Clés et alerte d'essai : `is_admin`.
- Essai et alerte d'essai : limités en débit (5/min).
- web-api : Essai et alerte d'essai classés `gestion` dans `journal_registry.py` (`_log` et test de la ligne
  d'audit) ; Vérifier en GET ou classé `apercu`.
- Chaque route : cas e2e ou exemption, `routes.json`, `contract.json`, réponses du faux bot.
- Un test qui échoue est un **résultat normal** : `WARNING` au plus, jamais `ERROR` (qui alerte avec ping). Une
  vraie panne du code d'essai reste une erreur ordinaire.
- Aucune clé, aucun secret dans une réponse.

## Livraisons
1. Salon d'essai ; Vérifier sur les réglages, les rôles et les clés.
2. Envoyer un essai.
3. Streamers, phrase automod, alerte d'essai.

## Ordre avec le chantier A
B n'en dépend pas, mais ses boutons se placent mieux sur les lignes de A. Proposition : A (livraison 1), puis B.

## Laissé au réalisateur
Forme des routes et du registre, formulation des messages, valeurs d'exemple.
