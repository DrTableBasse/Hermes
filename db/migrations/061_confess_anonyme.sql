-- Anonymat de /confess : le succès « Confesseur Secret » et le compteur désignaient des auteurs.
-- Les déblocages partent avec le succès (ON DELETE CASCADE). Idempotent.
DELETE FROM achievements WHERE condition_type = 'confess_count';
DELETE FROM user_command_stats WHERE command_name = 'confess';
