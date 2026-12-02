# Alertes enrichies (embed, ping, logs joints) — design

Date : 2026-12-02. Prolonge le chantier 1 (sauvegarde et alertes, livré le même jour).

## Intention

Une alerte doit donner au développeur tout ce qu'il faut pour déboguer sans ouvrir un terminal :
un embed lisible, un ping, et les derniers logs en fichier. Le salon « Site-Bot alert » est réservé à
l'équipe technique ; même là, **aucune information sensible ne doit sortir** (Discord est un service
externe : ce qu'on y poste y reste, même supprimé).

## Objectifs

- Toutes les alertes (bot, site, sauvegarde) au même format : embed + ping + `logs-<service>-<date>.txt`.
- Ping de l'utilisateur `279205522970902528` (variable `ALERT_PING_USER_ID`, vide = pas de ping).
- Logs utiles même quand le service qui les produit est mort.
- Zéro secret et zéro donnée personnelle superflue dans l'embed et dans le fichier.

## Non-objectifs

- Pas d'accès au socket Docker, pas de collecte ni d'agrégation de logs.
- Pas de ping sur les messages « rétabli » ni sur le message « OK » du dimanche.
- Les notifications push aux admins (`push_jobs.notify_admins`) ne changent pas.

## Anti-objectifs

- Un secret (jeton, mot de passe, URL de webhook) dans Discord.
- Une alerte qui n'part pas parce que la collecte des logs a échoué : dans ce cas l'embed part seul.
- Une tempête de pings : la règle de renotification existante (30 min) est conservée.

## Design

**Volume partagé `logs_data`** monté dans `bot`, `web-api` et `backup`. Chaque service écrit un fichier
tournant (5 Mo × 3) : `bot.log`, `web-api.log`, `backup.log`. Le handler est ajouté au logger racine et
aux loggers `uvicorn*` (qui ne propagent pas). Ainsi `web-api` lit `bot.log` quand le bot est mort, et
inversement.

**Contenu d'une alerte**
- Embed : titre (emoji + gravité, couleur rouge/orange/verte), description, champs : service, depuis
  quand (heure de Paris) et durée, échecs consécutifs, dernière réponse du contrôle de santé (code HTTP
  ou classe d'exception, latence), version déployée (`GIT_SHA`, « inconnue » sinon). Pied : horodatage.
- Contenu du message : `<@ID>` si l'alerte est rouge/orange/échec de sauvegarde, avec
  `allowed_mentions: {"users": ["<ID>"]}` (jamais `parse`, jamais autre chose).
- Fichier : les 300 dernières lignes pertinentes, ≤ 256 Ko, lignes tronquées à 2000 caractères.
  Bot en panne → `bot.log` + `web-api.log` ; web-api en panne → `web-api.log` + `bot.log` ;
  erreurs en rafale → le fichier du service concerné ; échec de sauvegarde → `backup.log` de l'exécution.

**Nettoyage (fail-closed)** appliqué à tout texte qui part (fichier et embed) :
1. remplacement des **valeurs littérales** des variables d'environnement sensibles (`DISCORD_TOKEN`,
   `BOT_API_TOKEN`, `BETTER_AUTH_SECRET`, `PG_PASSWORD`/`PGPASSWORD`, `ALERT_WEBHOOK_URL`,
   `DISCORD_CLIENT_SECRET`, clés VAPID privées) ;
2. motifs : URL de webhook Discord, jeton Discord, `Bearer …`, `Authorization`/`Cookie`/`Set-Cookie`,
   identifiants dans une URL (`://user:pass@`), `clé=valeur` dont la clé contient password, passwd, pwd,
   secret, token, api_key, session ;
3. adresses e-mail et adresses IP publiques masquées (les IP privées du réseau Docker restent, utiles
   au débogage).
Si le nettoyage lève une exception, le fichier n'est **pas** joint et l'embed le dit (« logs omis »).

**Envoi**
- Bot : `channel.send(content, embed, file)` dans `alert_channel` (déjà réglé sur le salon commun).
- `web-api` : webhook en `multipart/form-data` (`payload_json` + `files[0]`).
- Sauvegarde : `curl --form-string payload_json=…` + `-F files[0]=@fichier`.

**Mise en œuvre** : un module `alert_format` en Python pour le bot et un pour `web-api` (copies, avec un
test qui vérifie qu'elles sont identiques, comme pour `settings_registry`) ; le shell de `backup` a son
propre nettoyage par `sed`. `GIT_SHA` est passé en argument de build (`GIT_SHA=$(git rev-parse --short
HEAD) docker compose up -d --build`) ; à défaut, « inconnue ».

**Tests** : pytest (bot et web-api) sur le nettoyage avec un corpus de secrets-canaris (aucun ne doit
ressortir, y compris cas limites : secret coupé par la troncature, secret dans une trace d'exception),
sur le format de l'embed et sur la règle de ping ; `ci/test-backup.sh` vérifie la requête multipart de
la sauvegarde (embed, mention limitée à l'ID, fichier joint, absence des canaris).

## Décisions de l'assistant (à vérifier)

- Pas de ping sur « rétabli » et sur le message hebdomadaire.
- IP publiques et e-mails masqués ; IP privées conservées.
- Fichier plafonné à 256 Ko et 300 lignes.
- `GIT_SHA` au déploiement, « inconnue » si absent.
- Rotation des logs 5 Mo × 3 par service.

## Reste au réalisateur

Format exact des champs de l'embed, noms des fichiers de logs, choix du motif de jeton Discord, gestion
des permissions du volume `logs_data` entre les trois conteneurs.
