"""WafiPiece et boutique. Seul module qui débite ou crédite : tout passe par `wafi_move` et `wafi_buy`.

La WafiPiece ne s'achète jamais avec de l'argent réel et ne se convertit en rien de réel."""
import logging

import discord

from utils.database import db_manager

logger = logging.getLogger(__name__)

DAILY_CAP = 100
# Pièces par évènement ; le vocal rapporte une pièce par minute. L'XP (10 par message) remplirait le plafond
# en dix messages : le barème est donc séparé.
COINS = {"message": lambda xp: 2, "voice": lambda xp: xp, "quest": lambda xp: 25}
# Un rôle qui donne l'un de ces pouvoirs ne se vend pas.
POWERS = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_messages",
          "manage_webhooks", "manage_nicknames", "manage_expressions", "manage_threads", "manage_events",
          "kick_members", "ban_members", "moderate_members", "mention_everyone", "view_audit_log",
          "mute_members", "deafen_members", "move_members")


async def earn(user_id: int, amount: int, source: str) -> None:
    """Gain d'activité, plafonné par jour. Ne lève jamais : l'XP ne dépend pas de la monnaie."""
    if source not in COINS or amount <= 0:
        return
    try:
        await db_manager.fetchrow("SELECT * FROM wafi_move($1, $2, $3, $4, $5, $6)",
                                  user_id, int(COINS[source](amount)), "earn", f"Activité : {source}", None, DAILY_CAP)
    except Exception as e:
        logger.warning("Gain de WafiPiece impossible pour %s : %s", user_id, e)


async def balance(user_id: int) -> int:
    return int(await db_manager.fetchval("SELECT balance FROM wallets WHERE user_id = $1", user_id) or 0)


async def enabled_items() -> list:
    return await db_manager.fetch(
        "SELECT id, kind, name, description, price, duration_days FROM shop_items WHERE enabled ORDER BY price, id")


async def staff_move(user_id: int, amount: int, reason: str, actor: str) -> dict:
    row = await db_manager.fetchrow("SELECT * FROM wafi_move($1, $2, $3, $4, $5)",
                                    user_id, amount, "staff", reason, actor)
    return {"applied": row["applied"], "balance": row["new_balance"]}


async def role_problem(guild, role_id: int) -> str | None:
    """Pourquoi ce rôle ne peut pas être vendu (`None` : il peut l'être)."""
    role = guild.get_role(role_id)
    if role is None:
        return "Rôle introuvable."
    if role.managed or not role.is_assignable():
        return "Hermes ne peut pas attribuer ce rôle."
    if any(getattr(role.permissions, p, False) for p in POWERS):
        return "Ce rôle donne des pouvoirs de modération ou d'administration."
    if await db_manager.fetchval("SELECT 1 FROM role_rules WHERE role_id = $1 LIMIT 1", role_id):
        return "Ce rôle est déjà géré par une règle automatique."
    return None


async def refund(purchase_id: int) -> None:
    """Annule un achat encore actif et rend son prix, en une seule instruction."""
    await db_manager.fetchrow(
        "WITH p AS (UPDATE shop_purchases SET status = 'refunded' WHERE id = $1 AND status = 'active' "
        "RETURNING user_id, price, name) "
        "SELECT m.* FROM p, LATERAL wafi_move(p.user_id, p.price, 'refund', 'Remboursement : ' || p.name) m",
        purchase_id)


async def buy(guild, user_id: int, item_id: int) -> dict:
    """Statuts : bought, funds, owned, unavailable, not_member, role_unavailable, failed (remboursé)."""
    item = await db_manager.fetchrow("SELECT * FROM shop_items WHERE id = $1 AND enabled", item_id)
    if item is None:
        return {"status": "unavailable"}
    member = guild.get_member(user_id)
    if member is None:
        return {"status": "not_member"}
    role = None
    if item["kind"] == "role":
        if await role_problem(guild, item["role_id"]):
            return {"status": "role_unavailable"}
        role = guild.get_role(item["role_id"])
        if role in member.roles:
            return {"status": "owned"}
    row = await db_manager.fetchrow("SELECT * FROM wafi_buy($1, $2)", user_id, item_id)
    if row["status"] != "bought":
        return {"status": row["status"]}
    if role is not None:
        if not await _grant(member, role, row["purchase_id"]):
            return {"status": "failed"}
    return {"status": "bought", "balance": row["new_balance"]}


async def _grant(member, role, purchase_id: int) -> bool:
    """Donne le rôle payé ; au moindre échec (refus, réseau, délai), rembourse."""
    try:
        await member.add_roles(role, reason="Achat à la boutique")
    except Exception as e:
        logger.warning("Rôle acheté impossible à donner à %s : %s", member.id, e)
        await refund(purchase_id)
        return False
    await db_manager.execute("UPDATE shop_purchases SET granted = TRUE WHERE id = $1", purchase_id)
    return True


async def repair_ungranted(guild) -> None:
    """Achats débités dont le rôle n'a jamais été donné (bot arrêté entre les deux)."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, role_id FROM shop_purchases WHERE status = 'active' AND kind = 'role' "
        "AND NOT granted AND created_at < NOW() - INTERVAL '2 minutes' ORDER BY id")
    for row in rows:
        member, role = guild.get_member(row["user_id"]), guild.get_role(row["role_id"])
        if member is None or role is None:
            await refund(row["id"])
        else:
            await _grant(member, role, row["id"])


async def expire_due(guild) -> None:
    """Retire les rôles temporaires échus. Un retrait refusé reste actif et sera retenté."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, kind, role_id FROM shop_purchases "
        "WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= NOW() ORDER BY id")
    for row in rows:
        if row["kind"] == "role":
            member, role = guild.get_member(row["user_id"]), guild.get_role(row["role_id"])
            still_paid = await db_manager.fetchval(
                "SELECT 1 FROM shop_purchases WHERE user_id = $1 AND role_id = $2 AND status = 'active' "
                "AND id <> $3 AND (expires_at IS NULL OR expires_at > NOW())",
                row["user_id"], row["role_id"], row["id"])
            if member is not None and role is not None and not still_paid:
                try:
                    await member.remove_roles(role, reason="Fin de la durée achetée")
                except discord.HTTPException as e:
                    logger.warning("Rôle expiré impossible à retirer à %s : %s", row["user_id"], e)
                    continue
        await db_manager.execute("UPDATE shop_purchases SET status = 'expired' WHERE id = $1", row["id"])
