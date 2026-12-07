-- Minimisation (RGPD) : l'adresse e-mail Discord ne sert à rien. BetterAuth exige une valeur unique :
-- elle devient technique. Idempotent.
UPDATE "user"
   SET "email" = COALESCE("discordId", "id") || '@discord.invalid', "emailVerified" = FALSE
 WHERE "email" IS NULL OR "email" NOT LIKE '%@discord.invalid';
