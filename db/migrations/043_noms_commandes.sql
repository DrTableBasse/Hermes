-- command_status : la clé passe du nom court au nom complet (« creer » -> « tombola creer » et
-- « pari creer »), et le bot lit désormais la ligne du serveur pour toutes les commandes.
-- Règle : aucune commande désactivée avant la migration ne se réactive.
--
-- Les commandes converties ou listées ci-dessous ne lisaient que la ligne sans serveur
-- (guild_id NULL) : leurs lignes de serveur étaient sans effet et sont supprimées, sinon elles
-- l'emporteraient maintenant.
-- La conversion ne joue qu'une fois (un rejeu effacerait des réglages faits depuis) : elle est
-- marquée par un commentaire sur la table.
DO $$
BEGIN
  IF obj_description('command_status'::regclass, 'pg_class') = '043_noms_commandes' THEN
    RETURN;
  END IF;

  CREATE TEMP TABLE noms_043 (ancien TEXT, nouveau TEXT) ON COMMIT DROP;
  INSERT INTO noms_043 VALUES
    ('statut', 'automod statut'), ('detection', 'automod detection'), ('seuils', 'automod seuils'),
    ('mot-ajouter', 'automod mot-ajouter'), ('mot-retirer', 'automod mot-retirer'),
    ('mots', 'automod mots'), ('exemption', 'automod exemption'), ('role-mute', 'automod role-mute'),
    ('audit', 'automod audit'), ('cas-liste', 'automod cas-liste'), ('cas-lever', 'automod cas-lever'),
    ('rapport', 'moderation rapport'), ('panneau', 'ticket panneau'),
    ('creer', 'tombola creer'), ('creer', 'pari creer'),
    ('annuler', 'tombola annuler'), ('annuler', 'pari annuler'),
    ('tirer', 'tombola tirer'), ('resultat', 'pari resultat');

  -- État effectif d'avant : la ligne sans serveur du nom court.
  CREATE TEMP TABLE etat_043 ON COMMIT DROP AS
    SELECT n.nouveau,
           bool_and(COALESCE(s.is_enabled, FALSE)) AS is_enabled,
           max(s.disabled_by_name) AS disabled_by_name
    FROM noms_043 n
    JOIN command_status s ON s.command_name = n.ancien AND s.guild_id IS NULL
    GROUP BY n.nouveau;

  DELETE FROM command_status
  WHERE command_name IN (SELECT ancien FROM noms_043);

  -- Lignes de serveur sans effet jusqu'ici.
  DELETE FROM command_status
  WHERE guild_id IS NOT NULL
    AND (command_name IN ('contester', 'portefeuille', 'boutique', 'acheter', 'donner', 'pieces',
                          'check_articles')
         OR command_name IN (SELECT nouveau FROM noms_043));

  -- Une ligne déjà au nom complet (bot mis à jour avant la migration) : « désactivée » l'emporte.
  UPDATE command_status s
  SET is_enabled = FALSE, disabled_by_name = e.disabled_by_name, updated_at = NOW()
  FROM etat_043 e
  WHERE s.command_name = e.nouveau AND s.guild_id IS NULL AND NOT e.is_enabled;

  INSERT INTO command_status (command_name, guild_id, is_enabled, disabled_by_name)
  SELECT e.nouveau, NULL, e.is_enabled, e.disabled_by_name
  FROM etat_043 e
  WHERE NOT EXISTS (SELECT 1 FROM command_status s
                    WHERE s.command_name = e.nouveau AND s.guild_id IS NULL);

  COMMENT ON TABLE command_status IS '043_noms_commandes';
END $$;
