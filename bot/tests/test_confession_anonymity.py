"""/confess ne laisse aucune trace publique de son auteur : ni compteur, ni succès."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_confess_is_journaled_but_never_counted():
    body = _read("main.py").split("async def on_app_command_completion")[1].split("bot.tree.on_error")[0]
    skip = body.index("if command.name == 'confess':")
    assert body.index("await record_command(") < skip < body.index("command_stats_manager.increment")
    assert "confess_count" not in body


def test_the_achievement_is_gone_from_the_schema():
    assert "confess_count" not in _read("..", "db", "init.sql")
    assert "confess_count" not in _read("..", "db", "bulk_achievements.sql")
    migration = _read("..", "db", "migrations", "061_confess_anonyme.sql")
    assert "DELETE FROM achievements WHERE condition_type = 'confess_count'" in migration
    assert "DELETE FROM user_command_stats WHERE command_name = 'confess'" in migration
