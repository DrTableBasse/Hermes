# Administration, « Envoyer un essai », livraison 2

**Spec :** `docs/superpowers/specs/2026-12-10-admin-tests-design.md`
**Exécution :** en ligne sur `feat/admin-essais`, relecture bot et web/web-api à la fin.

## Contraintes
- Même code de rendu que le message réel, valeurs d'exemple (la personne qui clique sert de membre d'exemple).
- `AllowedMentions.none()`, préfixe « Essai », composants grisés sous `essai:…` dans une vue arrêtée.
- Aucune écriture. Les messages d'essai restent.
- Rien ne part si le salon d'essai manque, est inutilisable ou visible hors staff : le bouton le dit.
- Droits : streamers `streamers.manage`, panneau `tickets.manage`, le reste `settings.manage` ; 5/min ; journalisé.

## À surveiller
1. Un rôle de streamer apparaît dans le texte sans sonner.
2. Le salon d'essai changé sur la page : les boutons se réactivent sans rechargement.
3. Plusieurs boutons sur une page : un seul appel d'état.
4. Aucun composant d'essai ne doit être écouté après un redémarrage.
5. Un refus n'est ni un 5xx ni un `ERROR`.

## Tâches
1. **Bot** : rendus extraits (`welcome_embed`, `goodbye_embed`, `announcement_text`, `congratulation_text`,
   `panel_embed`, `announcement_content`), `utils/test_send.py` (`status(guild)`, `send(guild, cible, acteur)`),
   routes `GET /tests/status`, `POST /tests/{cible}`. Tests `test_test_send.py`.
2. **web-api** : `GET /admin/tests/status`, `POST /admin/tests/{cible}` dans `routes/checks.py`, journal `test_send`.
3. **Site** : `components/admin/test-button.tsx` ; lignes de Réglages, événements, publicités, panneau, fiches de
   streamers.
4. **e2e et docs** : réponse d'état par défaut du faux bot, un parcours ; `CLAUDE.md`, design des streamers.

## Annonces non ajoutées (à proposer au propriétaire)
Succès débloqués, confessions, actualités anime, rappel de bump, rôles à réaction, message de démarrage, journaux.
