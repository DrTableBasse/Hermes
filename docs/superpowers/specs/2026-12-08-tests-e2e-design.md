# Tests de bout en bout (Playwright)

## Pourquoi
Dernier chantier de développement, et filet avant la mise à jour de toutes les dépendances. Les tests doivent dire si une montée de version a cassé le site.

## Objectifs
- **Tous les formulaires et actions** du site (choix du propriétaire), en plus de l'ouverture de toutes
  les pages en visiteur, membre et administrateur sans erreur de console ni réponse 5xx.
- Une commande, `sh e2e/run.sh`, sur le PC (Docker Desktop, Node), résultat en échec ou succès.

Hors objectifs : tester le code du bot, Discord, la connexion OAuth réelle, d'autres navigateurs que
Chromium, comparaison d'images. Échec du chantier si : un test peut toucher la production ou Discord,
ou si la suite échoue au hasard.

## Approches
1. **Vrai site, vraie web-api, vraie base, faux bot** (choisie) : stable et rapide ; ne teste pas le
   code du bot.
2. Vrai code du bot avec faux Discord : teste plus, mais imiter `discord.py` est lourd et casserait à
   sa montée de version.
3. Vrai bot sur un serveur de test : fidèle, mais second serveur, second jeton, lent et capricieux.

## Pile jetable
- `e2e/compose.e2e.yml` **autonome**, jamais superposé à `compose.yml` (son `env_file: .env` donnerait
  le jeton et le webhook réels). Nom de projet `hermes-e2e`, base en `tmpfs`, port 3100, valeurs
  factices écrites dans le fichier. Aucun accès au `.env` racine.
- Services : `db`, `web`, `web-api` (mêmes Dockerfile qu'en production), `fake-bot`.
- Base : `db/init.sql` puis les migrations (`MIGRATE_ALLOW_REPLAY=1`), puis des données de départ,
  avant de lancer `web` et `web-api` (attendre la base avec `pg_isready -h 127.0.0.1`).
  **`run.sh` impose `PSQL`** vers le conteneur `hermes-e2e` : sans cela, `db/migrate.sh` se rabat sur
  `compose.yml`, donc sur la pile du dépôt et son `.env`.
- Média : volume nommé (un `tmpfs` appartiendrait à root), supprimé par `down -v`.
- Clés VAPID factices ; services de notification push bloqués par `extra_hosts`.
- Pouls du bot (`bot_heartbeats`) semé et rafraîchi, sinon web-api croit le bot en panne.
- Navigateur : tout ce qui n'est pas `localhost` (Discord, YouTube, Twitch, Medal) reçoit une réponse
  factice (`context.route`) ; `extra_hosts` ne protège que les conteneurs.
- Le build du site a besoin d'Internet (polices Google).
- `discord.com` rendu injoignable dans les conteneurs (`extra_hosts`).
- `BETTER_AUTH_URL`, `NEXT_PUBLIC_APP_URL` et l'adresse visée par Playwright sont identiques.
- `ALERT_WEBHOOK_URL` pointe sur le faux bot : les alertes d'erreurs se vérifient aussi.

## Connexion
Données de départ : utilisateurs et sessions BetterAuth insérés en base (visiteur sans session,
membre, second membre, membre avec un seul droit, administrateur). Le cookie est signé avec
`serializeSignedCookie` de `better-call`, à la même version que celle de `web/`, pas avec une
imitation. `user.updatedAt`
est mis dans le futur pour que les droits ne soient jamais recalculés auprès de Discord.

## Limites de débit
Elles se comptent par IP : `TRUSTED_IP_HEADER` désigne un en-tête de test et chaque test envoie sa
propre adresse, aussi dans `X-Forwarded-For` (BetterAuth a sa propre
limite, lue là). Les limites par membre (export RGPD : 3 par 24 h) se respectent en changeant de
membre. Aucun code du site modifié pour les tests.

## Faux bot
- Petit serveur qui répond aux routes de l'API interne, enregistre ce qu'il reçoit et sait simuler un
  refus, une panne (5xx) et un silence. **Le refus dépend de la route** : souvent un 200 avec un champ
  `status` (boutique, événements, streamers, salons vocaux) ; un 4xx seulement pour les appels de
  `routes/admin.py`.
- Contrat des requêtes : un fichier généré depuis `bot/api.py` (routes et schémas des corps),
  versionné ; un test du bot échoue s'il n'est plus à jour ; le faux bot rejette toute requête qui ne
  le respecte pas.
- Réponses : écrites à la main, route par route, d'après le code du bot ; une route sans réponse
  déclarée fait échouer le test. **Rien ne vérifie qu'elles restent fidèles au vrai bot.**

## Couverture
- L'inventaire de référence est `web-api/journal_registry.CLASSES` (107 routes qui modifient : 77
  gestion, 28 membre, 2 aperçu). **Un garde-fou échoue si une route n'a ni cas de bout en bout ni
  exemption motivée** (route sans formulaire sur le site), sur le modèle de `test_journal_actions`.
  Déjà connues sans formulaire : `PUT /tags/{tag_id}`, `POST /notifications/{notif_id}/read`,
  `POST /endorsements`.
- Hors de cet inventaire, à couvrir aussi : export RGPD, exports CSV, transcriptions, recherche
  Twitch, déconnexion.
- Chaque cas : agir dans l'interface, puis vérifier l'effet réel :
  - écriture faite par web-api : état en base (et ligne d'audit pour la gestion) ;
  - action relayée au bot : requête reçue par le faux bot, et message affiché, succès comme refus.
- Droits : sur `/admin/*`, un membre voit une page de refus (pas une redirection) ; le membre à un
  seul droit n'ouvre que la sienne.

## Stabilité
Un seul exécutant (`workers: 1`), faux bot remis à zéro avant chaque test. Le site (30 à 600 s) et
web-api (60 s) gardent des lectures en cache : vérifier les effets en base ou sur des pages sans
cache.

**Limite assumée** : pour les actions relayées (achats, tickets, événements, rôles, salons…), l'effet
en base appartient au bot et n'est pas vérifié ici. Une montée de version qui casse le bot ne sera pas
vue par ces tests : restent les tests du bot, les alertes d'erreurs et un essai à la main.

## Organisation
`e2e/` à la racine avec son propre `package.json` (indépendant de `web/`), un fichier de tests par
section du site (aucun dossier nommé `data/`, `tmp/` ou `logs/` : ignorés par git). Traces et captures gardées en cas d'échec, ignorées par git. Pas de job de CI tant
qu'on ne sait pas où la CI GitLab tourne (le dépôt est sur GitHub).

## Ordre
Après les alertes d'erreurs (`2026-12-08-alertes-erreurs-design.md`), qui remplacent l'alerte de
rafale ; avant la mise à jour des dépendances.

## Laissé au réalisateur
Langage du faux bot, découpage des données de départ, choix des sélecteurs (rôles et libellés avant
tout ; ajouter un attribut au site seulement si rien d'autre ne tient), ordre d'écriture des cas.

Un défaut du site découvert par un test se corrige dans une validation séparée, signalée au
propriétaire.
