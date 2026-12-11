"""WafiPiece et boutique. Seul module qui débite ou crédite : tout passe par `wafi_move`, `wafi_buy` et `wafi_give`.

La WafiPiece ne s'achète jamais avec de l'argent réel et ne se convertit en rien de réel."""
import logging

import discord

from utils.automod_rules import DEFAULT_MUTE_ROLE_ID
from utils.database import db_manager

logger = logging.getLogger(__name__)

DAILY_CAP = 60  # activité et bumps ; 300 par semaine (dans wafi_move). Les quêtes sont hors plafond.
BUMP_COINS = 5  # deux bumps payés par membre et par jour
GIFT_CAP = 100  # pièces données, et reçues, par jour
GIFT_ACCOUNT_DAYS, GIFT_MEMBER_DAYS = 30, 7  # contre les doubles comptes
INFINITE_ROLE_ID = 777118790369804309  # GroFlex : solde « -1 » (= infini), achats gratuits
# Gains passifs, déjà convertis en pièces par `utils.activity`. Les quêtes sont payées par la base.
EARNING_SOURCES = ("message", "voice")
# Un rôle qui donne l'un de ces pouvoirs ne se vend pas.
POWERS = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_messages",
          "manage_webhooks", "manage_nicknames", "manage_expressions", "manage_threads", "manage_events",
          "kick_members", "ban_members", "moderate_members", "mention_everyone", "view_audit_log",
          "mute_members", "deafen_members", "move_members")


# Rôles vendables bien qu'ils ouvrent un salon (voir le salon seulement, jamais un pouvoir).
SUPER_MEMBER_ROLE_ID = 1336395680209698997  # ⭐ Super-Membre : loué, ou à vie après un don
CHANNEL_ROLE_IDS = frozenset({SUPER_MEMBER_ROLE_ID})
RESERVED_NAMES = {"administration", "modération", "rédacteur", "mute"}
_USED_ROLE = (
    "SELECT 1 WHERE EXISTS (SELECT 1 FROM role_rules WHERE role_id = $1) "
    "OR EXISTS (SELECT 1 FROM command_permissions WHERE role_id = $1) "
    "OR EXISTS (SELECT 1 FROM site_permissions WHERE discord_role_id = $1) "
    "OR EXISTS (SELECT 1 FROM automod_config WHERE mute_role_id = $1) "
    "OR EXISTS (SELECT 1 FROM bot_settings WHERE (key LIKE '%role%') AND "
    "($2 = ANY(string_to_array(replace(value, ' ', ''), ',')) OR value = $3))")


async def earn(user_id: int, amount: int, source: str) -> None:
    """Gain d'activité, plafonné par jour. Ne lève jamais : l'XP ne dépend pas de la monnaie."""
    if source not in EARNING_SOURCES or amount <= 0:
        return
    try:
        await db_manager.fetchrow("SELECT * FROM wafi_move($1, $2, $3, $4, $5, $6)",
                                  user_id, int(amount), "earn", f"Activité : {source}", None, DAILY_CAP)
    except Exception as e:
        logger.warning("Gain de WafiPiece impossible pour %s : %s", user_id, e)


async def bump_reward(user_id: int) -> int:
    """Pièces d'un bump réussi (0 au-delà de deux par jour ou d'un plafond). Ne lève jamais."""
    try:
        row = await db_manager.fetchrow("SELECT * FROM wafi_move($1, $2, $3, $4, $5, $6)",
                                        user_id, BUMP_COINS, "bump", "Bump du serveur", None, DAILY_CAP)
        return row["applied"]
    except Exception as e:
        logger.warning("Pièces de bump impossibles pour %s : %s", user_id, e)
        return 0


async def balance(user_id: int) -> int:
    return int(await db_manager.fetchval("SELECT balance FROM wallets WHERE user_id = $1", user_id) or 0)


def shown(amount: int, infinite: bool) -> str:
    return "**-1** (= ∞)" if infinite else f"**{amount}**"


async def mark_infinite(member) -> bool:
    """Aligne le drapeau du portefeuille sur le rôle actuel du membre."""
    infinite = any(r.id == INFINITE_ROLE_ID for r in member.roles)
    await db_manager.execute(
        "INSERT INTO wallets (user_id, infinite) VALUES ($1, $2) "
        "ON CONFLICT (user_id) DO UPDATE SET infinite = EXCLUDED.infinite", member.id, infinite)
    return infinite


async def sync_infinite(guild) -> None:
    role = guild.get_role(INFINITE_ROLE_ID)
    ids = [m.id for m in role.members] if role else []
    await db_manager.execute(
        "INSERT INTO wallets (user_id, infinite) SELECT unnest($1::bigint[]), TRUE "
        "ON CONFLICT (user_id) DO UPDATE SET infinite = TRUE", ids)
    await db_manager.execute(
        "UPDATE wallets SET infinite = FALSE WHERE infinite AND NOT (user_id = ANY($1::bigint[]))", ids)


async def give(giver, receiver, amount: int) -> dict:
    """Statuts : sent, self, bot, too_new, funds, send_cap, receive_cap, invalid."""
    if giver.id == receiver.id:
        return {"status": "self"}
    if receiver.bot:
        return {"status": "bot"}
    now = discord.utils.utcnow()
    if ((now - giver.created_at).days < GIFT_ACCOUNT_DAYS
            or giver.joined_at is None or (now - giver.joined_at).days < GIFT_MEMBER_DAYS):
        return {"status": "too_new"}
    row = await db_manager.fetchrow("SELECT * FROM wafi_give($1, $2, $3, $4)", giver.id, receiver.id, amount, GIFT_CAP)
    return {"status": row["status"], "balance": row["new_balance"]}


async def xp_boost(user_id: int) -> int:
    """2 pendant un boost acheté, 1 sinon. Ne lève jamais : l'XP ne dépend pas de la boutique."""
    try:
        active = await db_manager.fetchval(
            "SELECT 1 FROM shop_purchases WHERE user_id = $1 AND kind = 'xp_boost' AND status = 'active' "
            "AND expires_at > NOW()", user_id)
    except Exception as e:
        logger.warning("Boost d'XP illisible pour %s : %s", user_id, e)
        return 1
    return 2 if active else 1


async def enabled_items() -> list:
    return await db_manager.fetch(
        "SELECT id, kind, name, description, price, duration_days FROM shop_items WHERE enabled ORDER BY price, id")


async def role_of(item_id: int) -> int:
    return await db_manager.fetchval("SELECT role_id FROM shop_items WHERE id = $1", item_id)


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
    # Les droits du bot et du site viennent d'identifiants de rôle, sans permission Discord.
    if role.name.lower() in RESERVED_NAMES or role_id == DEFAULT_MUTE_ROLE_ID:
        return "Ce rôle est réservé."
    if await db_manager.fetchval(_USED_ROLE, role_id, str(role_id), role.name):
        return "Ce rôle sert déjà à Hermes (réglage, droits, règle ou automod)."
    for channel in guild.channels:
        allow = channel.overwrites_for(role).pair()[0]
        opens = allow.view_channel and role_id not in CHANNEL_ROLE_IDS
        if opens or any(getattr(allow, p, False) for p in POWERS):
            return "Ce rôle ouvre un salon ou y donne des pouvoirs."
    return None


async def refund(purchase_id: int) -> None:
    """Annule un achat encore actif et rend son prix, en une seule instruction."""
    await db_manager.fetchrow(
        "WITH p AS (UPDATE shop_purchases SET status = 'refunded' WHERE id = $1 AND status = 'active' "
        "RETURNING user_id, price, name) "
        "SELECT m.* FROM p, LATERAL wafi_move(p.user_id, p.price, 'refund', 'Remboursement : ' || p.name) m",
        purchase_id)


async def check_role(guild, member, item) -> tuple[str | None, object]:
    """``(refus, rôle à donner)`` avant tout débit : le même contrôle pour l'achat et pour sa simulation."""
    if item["kind"] != "role":
        return None, None
    if await role_problem(guild, item["role_id"]):
        return "role_unavailable", None
    role = guild.get_role(item["role_id"])
    return ("owned", None) if role in member.roles else (None, role)


async def buy(guild, user_id: int, item_id: int) -> dict:
    """Statuts : bought, funds, owned, unavailable, not_member, role_unavailable, failed (remboursé)."""
    item = await db_manager.fetchrow("SELECT * FROM shop_items WHERE id = $1 AND enabled", item_id)
    if item is None:
        return {"status": "unavailable"}
    if item["kind"] == "voice_room":  # un salon se loue : jamais de débit par wafi_buy
        from utils import voice_rooms
        result = await voice_rooms.rent(guild, user_id)
        return {**result, "status": "bought"} if result["status"] == "rented" else result
    member = guild.get_member(user_id)
    if member is None:
        return {"status": "not_member"}
    refusal, role = await check_role(guild, member, item)
    if refusal:
        return {"status": refusal}
    infinite = await mark_infinite(member)
    row = await db_manager.fetchrow("SELECT * FROM wafi_buy($1, $2)", user_id, item_id)
    if row["status"] != "bought":
        return {"status": row["status"]}
    if role is not None:
        if not await _grant(member, role, row["purchase_id"]):
            return {"status": "failed"}
    return {"status": "bought", "balance": row["new_balance"], "infinite": infinite}


async def _grant(member, role, purchase_id: int) -> bool:
    """Donne le rôle payé ; au moindre échec (refus, réseau, délai), rembourse."""
    # Noté avant : si le bot s'arrête ici, la reprise ne prend pas ce rôle pour un rôle déjà détenu.
    await db_manager.execute("UPDATE shop_purchases SET grant_started = TRUE WHERE id = $1", purchase_id)
    try:
        await member.add_roles(role, reason="Achat à la boutique")
    except Exception as e:
        logger.warning("Rôle acheté impossible à donner à %s : %s", member.id, e)
        if role not in member.roles:  # réponse perdue mais rôle bien donné : pas de remboursement
            await refund(purchase_id)
            return False
    await _mark_granted(purchase_id)
    return True


async def _mark_granted(purchase_id: int) -> None:
    await db_manager.execute("UPDATE shop_purchases SET granted = TRUE WHERE id = $1", purchase_id)


async def repair_ungranted(guild) -> None:
    """Achats débités dont le rôle n'a jamais été donné (bot arrêté entre les deux)."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, role_id, name, prize, grant_started FROM shop_purchases "
        "WHERE status = 'active' AND kind = 'role' AND NOT granted AND created_at < NOW() - INTERVAL '2 minutes' ORDER BY id")
    for row in rows:
        member, role = guild.get_member(row["user_id"]), guild.get_role(row["role_id"])
        if member is None or role is None or await role_problem(guild, row["role_id"]):
            await refund(row["id"])
        elif row.get("grant_started") and role in member.roles:
            await _mark_granted(row["id"])  # donné juste avant l'arrêt ; l'échéance ne change pas
        elif row["prize"] and role in member.roles:
            await _compensate(member, row)
        else:
            await _grant(member, role, row["id"])


async def _compensate(member, row) -> None:
    """Rôle gagné mais déjà détenu : jamais suivi (il serait retiré à l'échéance), sa valeur est versée."""
    await refund(row["id"])
    try:
        await member.send(f"🎟️ Tu avais déjà le rôle « {row['name']} » gagné à la tombola : tu le gardes, "
                          "et la valeur du lot (au plus le pot) est versée sur ton /portefeuille.")
    except discord.HTTPException as e:
        logger.info("MP de compensation impossible à %s : %s", member.id, e)


async def remind_expiring(guild) -> None:
    """Prévient une fois par échéance, 48 h avant la fin d'un rôle loué plus de 48 h."""
    # Réservé avant l'envoi : un MP fermé n'est pas retenté, une échéance prolongée redonne un rappel.
    rows = await db_manager.fetch(
        "UPDATE shop_purchases SET reminded_for = expires_at WHERE kind = 'role' AND status = 'active' AND granted "
        "AND expires_at > NOW() AND expires_at <= NOW() + INTERVAL '48 hours' "
        "AND expires_at - created_at > INTERVAL '49 hours' AND reminded_for IS DISTINCT FROM expires_at "
        "RETURNING user_id, name, expires_at")
    for row in rows:
        member = guild.get_member(row["user_id"])
        if member is None:
            continue
        try:
            await member.send(f"⏳ Ton rôle « {row['name']} » se termine "
                              f"{discord.utils.format_dt(row['expires_at'], 'R')}. "
                              "Tu pourras le racheter à la /boutique après l’échéance.")
        except Exception as e:  # déjà réservé : un échec ne doit pas faire perdre les rappels suivants
            logger.info("Rappel de rôle impossible à %s : %s", row["user_id"], e)


async def make_permanent(user_id: int) -> list[str]:
    """Retire l'échéance du Super-Membre loué (donateur) ; les pièces ne sont pas rendues."""
    rows = await db_manager.fetch(
        "UPDATE shop_purchases SET expires_at = NULL WHERE user_id = $1 AND role_id = $2 AND kind = 'role' "
        "AND status = 'active' AND expires_at IS NOT NULL RETURNING name", user_id, SUPER_MEMBER_ROLE_ID)
    return [row["name"] for row in rows]


async def expire_due(guild) -> None:
    """Retire les rôles temporaires échus. Un retrait refusé reste actif et sera retenté."""
    rows = await db_manager.fetch(
        "SELECT id, user_id, kind, role_id FROM shop_purchases "
        "WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= NOW() ORDER BY id")
    for row in rows:
        if row["kind"] == "role":
            member, role = guild.get_member(row["user_id"]), guild.get_role(row["role_id"])
            # Payé par un autre achat, ou celui-ci prolongé depuis la lecture : le rôle reste.
            still_paid = await db_manager.fetchval(
                "SELECT 1 FROM shop_purchases WHERE (id = $3 AND expires_at > NOW()) OR (user_id = $1 "
                "AND role_id = $2 AND status = 'active' AND id <> $3 AND (expires_at IS NULL OR expires_at > NOW()))",
                row["user_id"], row["role_id"], row["id"])
            if member is not None and role is not None and not still_paid:
                try:
                    await member.remove_roles(role, reason="Fin de la durée achetée")
                except discord.HTTPException as e:
                    logger.warning("Rôle expiré impossible à retirer à %s : %s", row["user_id"], e)
                    continue
        # Un tirage a pu prolonger l'achat pendant la boucle : il reste alors actif.
        await db_manager.execute(
            "UPDATE shop_purchases SET status = 'expired' WHERE id = $1 AND expires_at <= NOW()", row["id"])
