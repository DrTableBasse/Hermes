"""Tombolas et paris : lecture et appels aux fonctions SQL, qui seules déplacent des pièces."""
from utils.core.database import db_manager


async def create(kind: str, title: str, hours: int, max_per_user: int, created_by: int, channel_id: int,
                 options: list[str] | None = None, ticket_price: int = 1, item_id: int | None = None) -> int:
    return await db_manager.fetchval(
        "INSERT INTO wafi_events (kind, title, options, item_id, ticket_price, max_per_user, closes_at, "
        "created_by, channel_id) VALUES ($1, $2, $3, $4, $5, $6, NOW() + make_interval(hours => $7), $8, $9) "
        "RETURNING id", kind, title, options or [], item_id, ticket_price, max_per_user, hours, created_by, channel_id)


async def get(event_id: int):
    return await db_manager.fetchrow(
        "SELECT e.*, i.name AS item_name, e.closes_at <= NOW() AS expired FROM wafi_events e "
        "LEFT JOIN shop_items i ON i.id = e.item_id WHERE e.id = $1", event_id)


async def totals(event_id: int) -> dict:
    """{choix: quantité} (une tombola n'a que le choix 0)."""
    rows = await db_manager.fetch(
        "SELECT choice, SUM(qty) AS qty FROM wafi_stakes WHERE event_id = $1 GROUP BY choice", event_id)
    return {r["choice"]: int(r["qty"]) for r in rows}


async def set_message(event_id: int, message_id: int) -> None:
    await db_manager.execute("UPDATE wafi_events SET message_id = $2 WHERE id = $1", event_id, message_id)


async def stake(user_id: int, event_id: int, choice: int, qty: int) -> dict:
    row = await db_manager.fetchrow("SELECT * FROM wafi_stake($1, $2, $3, $4)", user_id, event_id, choice, qty)
    return {"status": row["status"], "balance": row["new_balance"]}


async def settle(event_id: int, actor: int | None = None, choice: int | None = None) -> str:
    return await db_manager.fetchval("SELECT wafi_settle($1, $2, $3)", event_id, actor, choice)


async def cancel(event_id: int, actor: int | None = None) -> str:
    return await db_manager.fetchval("SELECT wafi_cancel($1, $2)", event_id, actor)


async def open_events(kind: str) -> list:
    return await db_manager.fetch(
        "SELECT id, title, options FROM wafi_events WHERE kind = $1 AND status = 'open' ORDER BY id DESC LIMIT 25", kind)


async def raffles_to_draw() -> list:
    return await db_manager.fetch(
        "SELECT id FROM wafi_events WHERE kind = 'raffle' AND status = 'open' AND closes_at <= NOW()")


async def abandoned_bets() -> list:
    """Paris clos depuis 7 jours sans résultat : on rend les mises."""
    return await db_manager.fetch(
        "SELECT id FROM wafi_events WHERE kind = 'bet' AND status = 'open' "
        "AND closes_at <= NOW() - INTERVAL '7 days'")


async def unannounced() -> list:
    return await db_manager.fetch(
        "SELECT id FROM wafi_events WHERE status <> 'open' AND NOT announced ORDER BY id")


async def newly_closed_bets() -> list:
    """Paris dont les mises viennent de fermer : l'annonce perd ses boutons, une seule fois."""
    return await db_manager.fetch(
        "UPDATE wafi_events SET closed_shown = TRUE WHERE kind = 'bet' AND status = 'open' "
        "AND closes_at <= NOW() AND NOT closed_shown RETURNING id")


async def claim_announcement(event_id: int) -> bool:
    """Réserve la publication du résultat : la boucle et la commande ne l'envoient pas deux fois."""
    return bool(await db_manager.fetchval(
        "UPDATE wafi_events SET announced = TRUE WHERE id = $1 AND status <> 'open' AND NOT announced RETURNING id",
        event_id))


async def release_announcement(event_id: int) -> None:
    """Envoi échoué : la boucle réessaiera."""
    await db_manager.execute("UPDATE wafi_events SET announced = FALSE WHERE id = $1", event_id)
