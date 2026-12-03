# Discussion sur les tickets depuis le site

**But** : le membre (et le staff) lit et écrit dans un ticket depuis `/tickets/<id>`, comme dans le projet du BDE.

**Décisions (validées par « go » le 2026-12-03)**
- Le salon Discord reste la source de vérité : pas de table de messages, le transcript de fermeture est inchangé.
- Lecture : le bot relit l'historique du salon (`GET /tickets/channel/{channel_id}/messages?after=`), 50 messages au plus ; seuls les messages de personnes et ceux postés depuis le site sont rendus (les embeds et boutons du bot sont ignorés). Pièces jointes : liens en lecture seule.
- Écriture : le bot poste un embed « pseudo + avatar » avec le pied « via le site », `allowed_mentions` vide (aucune mention possible). Ticket fermé : refus (409). Texte seul, 1000 caractères au plus.
- Droits : le propriétaire du ticket ou `tickets.manage` ; ailleurs 403 (jamais 404 révélateur). Le bot n'accepte que les salons présents dans `tickets` (le jeton ne permet pas de poster ailleurs).
- Site : page `/tickets/[id]`, rafraîchie toutes les 5 s tant que l'onglet est visible ; envoi limité à 20/min.
- Hors périmètre (second temps) : envoi d'images depuis le site, notifications, indicateur « lu ».

**Tâches** : 1 bot (utils + routes internes) · 2 web-api · 3 site (page, composant, liens) · 4 déploiement et essai réel.
