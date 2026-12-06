"""Barème et plafonds quotidiens de l'activité (XP et pièces). Le calcul est dans `activity_grant` (SQL)."""
from utils.core.database import db_manager

DAILY_XP_CAP = 500  # XP des messages et du vocal par jour (avant bonus de série et boost) ; les quêtes sont à part


async def grant(user_id: int, source: str, amount: int) -> tuple[int, int]:
    """(XP, pièces) à attribuer. `amount` : XP pour un message, minutes pour le vocal."""
    if source not in ("message", "voice"):
        return amount, 0  # quêtes : leurs pièces sont payées par la base
    row = await db_manager.fetchrow("SELECT * FROM activity_grant($1, $2, $3, $4)",
                                    user_id, source, int(amount), DAILY_XP_CAP)
    return row["granted_xp"], row["coins"]
