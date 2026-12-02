# Panneau de tickets (liste déroulante + formulaire), Discord et site — conception

Date : 2026-12-03. Statut : à valider par l'utilisateur avant le plan.

## Intention

Aujourd'hui `/newticket` ouvre un formulaire unique (sujet, description). L'utilisateur veut un salon dédié avec un message permanent : le membre choisit un **type** dans une liste déroulante, un **formulaire adapté** s'ouvre, puis le ticket est créé. **Les mêmes types et les mêmes formulaires** doivent exister sur le site.

## Buts / non-buts

Buts :
- Panneau Discord (message + liste déroulante + formulaire par type).
- Page du site pour ouvrir un ticket avec les mêmes types et champs.
- Types et champs définis en base, modifiables depuis le site (`/admin/tickets`), sans redéploiement.

Non-buts (cette livraison) : glisser-déposer pour ordonner les types, filtre par type dans l'administration des tickets, canal de notification par type, réponses du staff depuis le site.

Anti-but : deux logiques de création de ticket (une pour Discord, une pour le site). Il n'y en a qu'une.

## Types fournis au départ (migration)

| Type | Préfixe de salon | Champs |
|---|---|---|
| 🛠️ Support | `support` | Sujet (court, requis) · Description (long, requis) |
| 🤝 Partenariat | `partenariat` | Nom du serveur ou du projet (court, requis) · Lien (court, requis) · Taille de la communauté (court) · Ce que vous proposez (long, requis) |
| 🚨 Signalement | `signalement` | Membre concerné (court, requis) · Lien du message ou salon (court) · Ce qui s'est passé (long, requis) |
| 🎖️ Candidature staff | `candidature` | Âge (court, requis) · Disponibilités par semaine (court, requis) · Expérience de modération (long, requis) · Pourquoi vous (long, requis) |
| ❓ Autre | `ticket` | Sujet (court, requis) · Message (long, requis) |

## Contraintes

- Formulaire Discord : 5 champs au maximum par type ; libellé ≤ 45 caractères ; titre du formulaire ≤ 45 ; réponse courte ≤ 100 (réglable jusqu'à 4000 en long). Liste déroulante : 25 types au maximum.
- Un seul ticket ouvert par membre (comme `/newticket`). L'automod et les contestations gardent leurs propres tickets (`automod-…`, `contestation-…`) et ne comptent pas.
- Un seul serveur Discord, jamais plus.
- Le ticket est créé par le bot (le site passe par l'API interne), jamais par `web-api` directement.
- Tout est en français ; accents obligatoires.

## Approche retenue

Types en base, réutilisant `ticket_panels` / `ticket_types` (migration 005, tables vides et inutilisées par le bot v2). Une migration `033_ticket_types.sql` ajoute à `ticket_types` : `slug` (unique), `prefix`, `position`, `enabled`, `fields JSONB` (liste de `{label, required, long, placeholder}`) ; les colonnes `field1_*`…`field5_*` historiques restent mais ne sont plus lues. Elle ajoute aussi `tickets.answers JSONB`, crée la ligne de `ticket_panels` du serveur (catégorie = réglage `ticket_category`, repli sur la valeur historique) et insère les 5 types. Idempotente, reflétée dans `db/init.sql`.

Alternatives écartées : types écrits dans le code (chaque modification de champ demande un déploiement) ; nouvelles tables à côté des anciennes (doublon sans raison).

## Architecture

Bot :
- `bot/utils/ticket_types.py` : lecture des types, validation des réponses (champs requis, longueurs), `create_ticket_from_type(bot, guild, member, ticket_type, answers)` — **seul** point de création, appelé par Discord et par l'API ; refuse si le membre a déjà un ticket ouvert ; passe par `Tickets.create_ticket_channel(..., prefix=type.prefix)` et enregistre `type_id`, `answers` ; le message d'accueil reprend chaque réponse en champ d'embed.
- `bot/cogs/system/ticket_panel.py` : vue persistante `TicketPanelView` (liste déroulante, `custom_id` fixe) ; le choix ouvre un `Modal` construit dynamiquement depuis le type ; `/tickets panneau [salon]` (administrateurs) publie le message ou le met à jour (id du message dans `ticket_panels.message_id`).
- `bot/api.py` : `POST /tickets/open` (type, id du membre, réponses) et `POST /tickets/panel/refresh` (met à jour le message du panneau après une modification des types).

web-api (`routes/tickets.py`) :
- `GET /tickets/types` (membres connectés : types actifs et leurs champs) ; `POST /tickets/open` (limité à 3 par minute ; l'identité vient de la session, jamais du corps de la requête) ; droits `tickets.manage` pour `GET/POST/PUT/DELETE /tickets/admin/types` ; une modification appelle le rafraîchissement du panneau.
- Validation côté serveur : 1 à 5 champs, libellés ≤ 45, longueurs, préfixe en minuscules sans espace.

Site :
- `/tickets` : bouton « Nouveau ticket », liste des types, formulaire généré depuis les champs, message de confirmation avec le lien du salon. Même règle d'un ticket ouvert.
- `/admin/tickets` : section « Types de tickets » (créer, modifier champs et libellés, activer ou désactiver, ordre par numéro, bouton « Mettre à jour le panneau Discord »).

## Parties laissées au développeur

Textes exacts des messages d'erreur, couleurs, disposition de la page ; nom du salon `#ouvrir-un-ticket` (créé en lecture seule si l'utilisateur le demande).

## Tests attendus

Validation des réponses (champ requis manquant, trop long, plus de 5 champs) ; création unique avec une seule logique pour Discord et API ; ticket déjà ouvert refusé ; préfixe du salon par type ; migration idempotente ; vue persistante ; routes web-api (droits, limite, identité de session) ; pages du site (formulaire, éditeur de types) ; parité des 5 types entre la migration et le site.
