# Export RGPD : « Télécharger mes données »

Design du 2026-12-08. Chantier 8, première partie.

## Intention

Les mentions légales promettent l'accès aux données et une copie. Le membre connecté au site obtient cette copie seul, par un bouton, sans demande ni relecture de l'équipe.

**But** : un fichier complet et lisible, fabriqué au moment du clic.
**Hors champ** : effacement, purge automatique, page d'administration pour exporter un autre membre, collecte des données présentes seulement sur Discord, copie des fichiers binaires (images : nom et adresse seulement).
**Échec, même si « ça marche »** : un secret ou l'identité d'un autre membre dans le fichier ; une donnée du membre oubliée sans que personne le sache ; un export partiel présenté comme complet.

## Approches

- **A. Liste explicite table par table dans web-api (retenue par le propriétaire)** : rien ne sort sans avoir été choisi ; la liste est à tenir à jour, un test l'impose.
- B. Découverte automatique des colonnes : peu de code, mais tout sort par défaut, secrets et tiers compris.
- C. Archive préparée en différé par le bot : plus complète, mais stocke des fichiers sensibles à protéger et purger.

## Ce que voit le membre

Section « Mes données » sur `/profil` : une phrase, un bouton « Télécharger mes données », un lien vers les mentions légales. Pendant la préparation le bouton est désactivé ; un refus (limite, panne) s'affiche en clair sur la page, sans page d'erreur brute.

`mes-donnees-AAAA-MM-JJ.zip` :

```
LISEZ-MOI.txt
compte.json          connexion, sessions, anniversaire, notifications, ancienneté
activite.json        messages, vocal, XP, séries, succès, quêtes, commandes
boutique.json        solde, mouvements, achats, mises, locations
moderation.json      avertissements, automod, cas, vérifications, contestations
tickets.json         tickets et réponses aux formulaires
tickets/*.html       transcriptions de ses tickets
contributions.json   commentaires, votes, annonces, événements, suggestions, publicités, galerie
journaux.json        journal Discord et site, requêtes au site, actions comme membre de l'équipe
```

Clés des JSON en français compréhensible, dates en ISO 8601, identifiants Discord en chaînes. Les identifiants de catalogue sont accompagnés de leur nom (succès, quête, article, événement).

`LISEZ-MOI.txt` dit ce que contient chaque fichier et ce qui n'y est pas : données présentes seulement sur Discord (messages, salon des transcriptions, log des confessions, salons de l'équipe), l'export propre à Discord, les sauvegardes (environ six mois), les données des autres personnes, les secrets de connexion. Il donne le contact.

## Les autres personnes

Règle : **ce que le membre peut déjà voir sort tel quel ; sinon l'autre personne n'est pas désignée.**

- Équipe : auteur d'une sanction, `decided_by`, `banned_by`, `moderator_id`, `approved_by`, `wafi_ledger.actor` → « l'équipe » (« toi » si c'est lui).
- Autres membres : retirés. Recommandations (donnée ou reçue : catégorie et date), invitations (dates, jamais l'invité ni l'inviteur ; les codes sortent **pour leur seul créateur**, car un code permet de retrouver celui-ci, y compris dans `details.invite_code` de l'arrivée), inscriptions et votes des autres (absents).
- Transcriptions de **ses tickets** : entières (il les lit déjà sur `/tickets/{id}/transcript`). Chaque fichier HTML porte une balise `meta` CSP qui bloque scripts et chargements : hors du site, la protection « sandbox » ne s'applique plus.
- Ses messages dans les tickets **d'autrui** : absents (l'auteur n'y est identifié que par son nom), et `LISEZ-MOI.txt` le dit.
- Transcriptions de fils d'événement et messages de salons vocaux loués : **seulement ses messages** (`author_id`), jamais ceux des autres, même dans son événement ou son salon.
- Membre de l'équipe : ses actions sur autrui figurent (date, nature), sans la cible ni le détail.

## Ce qui sort, ce qui ne sort pas

Deux identités : l'identifiant Discord de la session (`sub`) pour les tables du bot ; `user.id` (via `user.discordId = sub`) pour `session` et `account`.

**Jamais** : `session.token` ; jetons et `password` de `account` ; jetons de `user_sessions` ; `push_subscriptions.endpoint`, `p256dh`, `auth` ; `verification` ; `site_requests.body`.

**Données cachées dans du JSON**, qu'un filtre sur les colonnes manque :
- `audit_events` `message/bulk_delete` : `actor_id` est nul, ses messages sont dans `details.messages[]` (`author_id` entier) ;
- `community_events.transcript[]` (`author_id` en chaîne).

**Journal (`audit_events`)** :
- acteur = lui : `details` gardés pour les genres `command`, `interaction`, `message`, `voice`, `member` ; les autres genres et les actions de gestion du site sortent sans `details` ;
- **priorité sur la ligne précédente** : si `target_id` est un autre membre, ou si une option, un choix ou un champ structuré d'une commande ou d'une interaction désigne un autre membre (`/warn`, `/kick`, changement de pseudo d'autrui…), la ligne sort sans aucun `details` ;
- cible = lui seulement : date, action, résultat et **motif (`reason`)**, comme pour les avertissements ; jamais l'acteur ni le reste de `details`. Après relecture : le motif ne sort que pour les sanctions et jamais quand c'est une raison écrite par le bot qui nomme l'équipe (« via le site par … ») ; le texte de son commentaire supprimé par l'équipe sort ; le nom du salon d'un ticket ouvert au nom d'un autre est retiré ;
- confessions et réponses de formulaire : **incluses en clair** pour leur auteur. Ne pas réutiliser le masquage de `routes/audit.py`, fait pour l'équipe ;
- masquage des **champs structurés seulement** : tout identifiant autre que le sien, et le nom d'un autre membre, dans `details`, `query` et `path`, forme « nom (id) » comprise ; `inviter_id` / `inviter_name` retirés. **Le texte libre écrit par le membre** (messages, confessions, réponses de formulaire, raisons qu'il a saisies sur ses propres affaires) **sort intact**, même s'il nomme quelqu'un.

**Tables de configuration et catalogues** (réglages, grades, jeux, types de tickets, etc.) : exclues, avec leur raison dans la liste. Leurs colonnes « qui a réglé » (`updated_by`, `created_by`, `granted_by`, `applied_by`…) donnent, pour le membre concerné, une ligne « réglage fait par toi » (quoi, quand) dans `journaux.json`.

## La liste et son garde-fou

Un module de web-api déclare **chaque table et chaque colonne** de la base : exportée (dans quel fichier, filtrée sur quelle colonne d'identité) ou écartée (raison). Une table peut avoir plusieurs colonnes d'identité (`endorsements`, `wafi_events`, `invite_uses`, décisions de l'équipe).

La référence du schéma est une base **réellement reconstruite** (`db/init.sql` + migrations), jamais une lecture des fichiers SQL : une migration supprime puis recrée `tickets`. En CI, un test sur cette base :
1. échoue si une table ou une colonne n'est pas classée ;
2. exécute chaque requête de l'export (les tests à base simulée ne voient pas un nom de colonne faux).

La base de production peut différer (tables héritées de la v1) : comparer ses colonnes à la liste au déploiement.

## Sécurité et robustesse

- Route `GET /me/export` : session obligatoire, aucun paramètre d'identité, `Cache-Control: no-store`.
- 3 exports par 24 h **par membre** (le limiteur actuel compte par IP), un seul à la fois par membre.
- Une requête qui échoue fait échouer tout l'export.
- Compression hors de la boucle d'événements ; délai maximal sur les requêtes ; délai du proxy web allongé pour ce chemin. Rien n'est écrit sur disque ni conservé.
- La requête figure dans `site_requests` comme toute autre.

## Membre sans accès au site

**La demande passe obligatoirement par e-mail**, à contact@saucisse-land.fr (décision du propriétaire). Le bouton et les mentions légales le disent. La fabrication prend un identifiant Discord, pas une session : un script lancé dans le conteneur web-api produit le même fichier, envoyé en réponse.

Un e-mail ne prouve pas à qui appartient un compte Discord (le site ne collecte plus les adresses). Avant tout envoi, la procédure fait confirmer la demande depuis ce compte Discord (message privé) ; si la personne n'y a plus accès, une preuve raisonnable est demandée au cas par cas (proposition de Claude). La procédure est écrite dans `docs/ops/registre-traitements.md`.

## Documentation

Mettre à jour `docs/ops/mentions-legales.md` (le bouton, à republier sur `/mentions-legales`), `docs/ops/registre-traitements.md` et `CLAUDE.md` (toute nouvelle table ou colonne doit être classée).

## Laissé au réalisateur

Forme de la liste, découpage des modules, mécanisme de la limite, branchement du test sur base réelle en CI, noms exacts des clés JSON.
