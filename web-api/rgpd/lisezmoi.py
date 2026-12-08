"""Texte du fichier LISEZ-MOI.txt de l'export ; ``{date}`` est la date de Paris."""

TEXT = """Tes données SaucisseLand, au {date}.

Contenu
- compte.json : connexion au site, sessions, anniversaire, notifications, ancienneté.
- activite.json : messages, vocal, XP, séries, succès, quêtes, commandes.
- boutique.json : solde, mouvements, achats, mises, locations.
- moderation.json : avertissements, automod, vérifications, contestations.
- tickets.json et tickets/ : tes tickets, tes réponses et leurs transcriptions.
- contributions.json : ce que tu as publié ou fait (commentaires, événements, suggestions...).
- journaux.json : journal Discord et du site, requêtes au site, actions comme membre de l'équipe
  (certaines décisions ne figurent que dans le journal, conservé 365 jours).

Ce qui n'y est pas
- Les données des autres personnes : leur nom est retiré ou remplacé par « l'équipe ».
- Les jetons et secrets de connexion, ni l'adresse technique d'envoi des notifications.
- Le détail de tes actions qui visent quelqu'un d'autre, et la plupart des choix faits dans les
  menus Discord : ils peuvent désigner d'autres personnes.
- Ce qui n'existe que sur Discord : tes messages, le salon des transcriptions, le journal des
  confessions, les salons de l'équipe. Discord propose son propre export (Paramètres, Données et
  confidentialité).
- Tes messages dans les tickets d'autres membres.
- Les fichiers eux-mêmes (images) : seuls leur nom et leur adresse figurent.
- Les copies de sauvegarde, conservées environ six mois.

Une question, une rectification, un effacement : contact@saucisse-land.fr
"""
