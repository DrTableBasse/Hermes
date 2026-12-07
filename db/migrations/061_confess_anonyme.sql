-- Anonymat de /confess : le succès « Confesseur Secret » et le compteur désignaient des auteurs.
-- Les déblocages partent avec le succès (ON DELETE CASCADE). Idempotent.
DELETE FROM role_rules WHERE condition_type = 'achievement'
   AND condition_value IN (SELECT id::text FROM achievements WHERE condition_type = 'confess_count');
DELETE FROM user_notifications WHERE type = 'achievement'
   AND related_id IN (SELECT id FROM achievements WHERE condition_type = 'confess_count');
DELETE FROM achievements WHERE condition_type = 'confess_count';
DELETE FROM user_command_stats WHERE command_name = 'confess';
