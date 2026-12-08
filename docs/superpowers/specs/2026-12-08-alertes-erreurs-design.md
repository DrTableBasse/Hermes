# Alertes d'erreurs avec trace

## Pourquoi
Demande du propriétaire : quand quelque chose échoue (le bot ne sait pas répondre), la trace part
dans un salon pour qu'un développeur corrige. Aujourd'hui, seules les pannes complètes et les rafales
alertent (`ErrorCounterHandler` du bot : 20 en 5 min ; `ServerErrorCounter` de web-api : 10 en 5 min).
Une commande ou un bouton qui plante reste dans les journaux.

## Objectifs
- Chaque erreur distincte du bot et de web-api arrive dans le salon d'alertes avec sa trace.
- Le site qui appelle le bot sans obtenir de réponse alerte aussi.
- Pas d'inondation, pas de secret dans le salon.

Hors objectifs : erreurs du navigateur et de Next.js, outil externe (Sentry…), historique en base.

## Approches
1. **Un handler de journal** qui capte tout `ERROR` (choisie) : un seul point, rien à brancher
   commande par commande, couvre les erreurs déjà attrapées et journalisées.
2. Brancher chaque gestionnaire (commandes, vues, formulaires, boucles, routes) : traces mieux
   contextualisées, mais on en oublie forcément.

## Comportement
- **Captation** : handler `ERROR` sur le logger racine **et** sur les loggers `uvicorn*` (ils ne
  propagent pas ; côté bot, `uvicorn.Config` est construit après `setup_file_logging` et peut retirer
  les handlers : le poser après, et le prouver par un test où une route de l'API interne lève).
- `emit` ne fait que déposer dans une file bornée (il peut venir d'un autre fil) ; une tâche la vide.
  Les loggers de l'envoi d'alerte sont exclus (pas de boucle).
- **Signature** d'une erreur : type d'exception + dernière ligne de la pile située dans le dépôt ;
  sans exception, logger + fichier:ligne. Jamais le message (il contient des identifiants).
- **Anti-bruit** : première occurrence envoyée aussitôt avec ping ; répétitions regroupées, au plus un
  rappel par heure avec le nombre d'occurrences, sans ping pendant 24 h. Au plus 10 alertes par heure
  et par service, puis un seul message « trop d'erreurs ».
- Les coupures réseau ordinaires de la passerelle Discord (reconnexions de `discord.py`) sont ignorées.
- Ces alertes **remplacent** les deux alertes de rafale (« errors » du bot, « api_errors » de web-api).
- **Contenu** : embed (service, signature, occurrences, heure, version) et fichier joint avec la trace
  puis la fin des journaux, nettoyé par `alert_format.redact` ; nettoyage en échec : pas de fichier.
- **Envoi** : le bot par `send_alert`, web-api par le webhook, comme les alertes actuelles.
  Nouveau `kind` dans `KIND_STYLE` des **deux** copies de `alert_format.py`.

## Message à la personne (demande du propriétaire, 2026-12-08)
Quand une erreur survient, la personne lit : « Le bot s'est viandé, ouvre un ticket sur le salon
<salon> pour contacter le staff ! »
- Discord (commandes, boutons, menus, formulaires) : réponse visible d'elle seule ; le salon est
  celui du panneau de tickets (`ticket_panels`), à défaut « #nous-contacter ».
- Site : sur toute erreur 5xx, avec « #nous-contacter » écrit en clair (le bot peut être en panne) ;
  un message précis du serveur est conservé devant.
- Twitch ou YouTube muet : pas ce message (décision du propriétaire) ; web-api répond 424.
- Un refus normal (droits, limite, délai d'attente entre deux commandes) n'est **ni** une erreur à
  signaler **ni** ce message.

## Site vers bot
Dans web-api, alerte sur **délai dépassé ou connexion impossible** seulement. Un 4xx est un refus
normal ; un 5xx a déjà sa trace côté bot. **Une seule signature pour tout le bot** (relecture : un redémarrage ne doit pas faire une alerte
par adresse) ; la méthode et l'adresse, nombres remplacés, sont dans le message. Rien tant
que l'alerte « bot en panne » est active. Les appels sont à plusieurs endroits (`bot_client._request`,
`routes/admin.py::_bot`, appels `httpx` de `channels.py` et `content.py`, à recenser).

## Contraintes
- Une trace peut contenir du texte de membre : **le salon d'alertes doit être réservé aux
  administrateurs** (même règle que les confessions).
- Au déploiement, vérifier que `ALERT_WEBHOOK_URL`, `ALERT_PING_USER_ID` et le réglage
  `alert_channel` sont remplis, puis provoquer une erreur d'essai.
- Aucune migration.
