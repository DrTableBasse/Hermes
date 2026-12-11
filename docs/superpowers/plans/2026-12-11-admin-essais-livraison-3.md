# Administration, essais, livraison 3 (streamers, phrase d'automod, alerte d'essai)

**Spec :** `docs/superpowers/specs/2026-12-10-admin-tests-design.md`
**Exécution :** en ligne sur `feat/admin-essais`, relecture bot et web/web-api à la fin.

## Contraintes
- Fiche de streamer : chaîne trouvée, salon et rôle utilisables ; `streamers.manage` ; plateforme muette : 424.
- Phrase d'automod : mots bloqués, mentions, invitations ; jamais le spam ; ni strike ni journal ; `moderation.view` ;
  route `POST` classée `apercu`.
- Alerte d'essai : `send_webhook` sans `kind` (aucun ping), depuis web-api ; administrateurs ; 5/min ; journalisée.

## À surveiller
1. Un rôle non mentionnable : l'annonce partirait sans faire sonner, le dire.
2. Une phrase avec « @Nom » tapé à la main compte comme une mention.
3. Automod coupé : le dire, au lieu de « rien à signaler ».
4. Aucun webhook configuré : refus clair, pas de faux succès.
5. La phrase saisie n'est gardée nulle part.

## Tâches
1. **Bot** : cible `stream:<id>` dans `utils/checks.py` ; `POST /automod/test-phrase`.
2. **web-api** : droit de `stream:<id>` ; `POST /automod/test-phrase` ; `POST /admin/tests/alert`.
3. **Site** : « Vérifier » par fiche ; « Essayer une phrase » dans les réglages de l'automod ; « Envoyer une alerte
   d'essai » sur Réglages (administrateurs).
4. **e2e et docs** : parcours, `CLAUDE.md`.
