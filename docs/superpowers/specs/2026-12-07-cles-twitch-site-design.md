# Clés Twitch saisies sur le site (approuvé le 2026-12-07)

**But** : régler l'ID client et le secret Twitch depuis `/admin/reglages`, sans SSH ni `.env`.

**Approches** : (a) en clair dans `bot_settings` — simple, mais le secret se retrouve dans chaque sauvegarde ;
(b) chiffré dans `bot_settings` — retenu. Pas de migration.

- Droit `settings.manage`. Le secret n'est jamais renvoyé au site (seuls l'ID client, la source et la date).
- web-api ne fait que relayer au bot (réseau interne). Le bot vérifie les clés auprès de Twitch : refusées ou Twitch
  injoignable, rien n'est enregistré.
- Chiffrement `nacl.secret.SecretBox`, clé dérivée de `BOT_API_TOKEN` (s'il change : ressaisir les clés).
- Prise en compte immédiate. Le `.env` (`TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET`) reste un secours ; le site l'emporte.
- Hors sujet : clé YouTube.
