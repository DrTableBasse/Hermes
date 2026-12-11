"""Anniversaires : le jour J à 10:00 (Paris), cadeau, rôle 24 h, notification et annonce.

La base porte les règles (``birthday_set``, ``birthday_gift``) : un seul versement par membre et
par année. ``birthday_payouts`` garde l'échéance du rôle et l'état de l'annonce, ce qui permet de
reprendre après un redémarrage.
"""
from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, time, timedelta

import discord

from utils import settings, shop
from utils.database import db_manager
from utils.tenure import PARIS

logger = logging.getLogger(__name__)

HOUR = time(10, 0)
ROLE_NAME = "🎂 Anniversaire"
ROLE_DURATION = timedelta(hours=24)

# La date saisie ou modifiée le jour même n'est pas fêtée.
DUE_SQL = """
    SELECT user_id, day, month FROM birthdays
    WHERE (updated_at AT TIME ZONE 'Europe/Paris')::date < $1
"""

# Jointure sur birthdays : une date retirée n'est plus annoncée.
PENDING_SQL = """
    SELECT p.user_id, p.amount FROM birthday_payouts p JOIN birthdays b ON b.user_id = p.user_id
    WHERE p.year = $1 AND NOT p.announced AND (p.paid_at AT TIME ZONE 'Europe/Paris')::date = $2
"""

NOTIFY_SQL = """
    INSERT INTO user_notifications (user_id, type, title, description)
    SELECT $1::bigint, 'birthday', $2::text, $3::text
    WHERE EXISTS (SELECT 1 FROM user_voice_data WHERE user_id = $1::bigint)
"""


STATE_SQL = """
    SELECT amount, role_given, notified FROM birthday_payouts WHERE user_id = $1 AND year = $2
"""


def celebrated_on(day: int, month: int, today: date) -> bool:
    """Vrai si l'anniversaire ``day``/``month`` se fête ``today`` (29/02 → 28/02 hors bissextile)."""
    if (month, day) == (2, 29) and not calendar.isleap(today.year):
        day = 28
    return (today.month, today.day) == (month, day)


def parse_status_message(status: str, next_change: datetime | None) -> str:
    """Texte montré au membre pour un statut de ``birthday_set``."""
    if status == "ok":
        return ("✅ Anniversaire enregistré. Si c'est aujourd'hui, il sera fêté à partir de l'an prochain.")
    if status == "unchanged":
        return "C'est déjà la date enregistrée."
    if status == "too_soon" and next_change is not None:
        return ("❌ La date ne se modifie qu'une fois tous les 30 jours. Prochain changement possible "
                f"le {next_change.astimezone(PARIS):%d/%m/%Y à %H:%M}.")
    if status == "invalid":
        return "❌ Date impossible : ce jour n'existe pas dans ce mois."
    return "❌ Enregistrement impossible."


# ── Rôle ──────────────────────────────────────────────────────────────────────

async def _birthday_role(guild) -> discord.Role | None:
    """Rôle réglé, créé s'il manque ; ``None`` s'il est inutilisable ou si Discord refuse."""
    stored = settings.get("birthday_role")
    role = guild.get_role(int(stored)) if stored and stored.isdigit() else None
    if role is None:
        try:
            role = await guild.create_role(
                name=ROLE_NAME, permissions=discord.Permissions.none(),
                reason="Rôle créé par Hermes (anniversaires)")
        except discord.HTTPException as e:
            logger.warning("Rôle d'anniversaire non créé : %s", e)
            return None
        # Cache d'abord, comme settings.ensure_channel : pas de second rôle si la base échoue.
        settings._cache["birthday_role"] = str(role.id)
        try:
            await db_manager.execute(
                """INSERT INTO bot_settings (key, value, updated_at) VALUES ($1, $2, NOW())
                   ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""",
                "birthday_role", str(role.id))
        except Exception as e:
            logger.error("Réglage du rôle d'anniversaire non enregistré : %s", e, exc_info=True)
        return role
    if (role.is_default() or role.managed or role >= guild.me.top_role
            or any(getattr(role.permissions, p, False) for p in shop.POWERS)):
        logger.warning("Rôle d'anniversaire %s inutilisable (pouvoirs, géré ou au-dessus du bot)", role.id)
        return None
    return role


async def _give_role(member, role, year: int, now: datetime) -> None:
    # L'échéance est écrite avant l'attribution : le retrait survit à un redémarrage.
    await db_manager.execute(
        "UPDATE birthday_payouts SET role_id = $3, role_until = COALESCE(role_until, $4) "
        "WHERE user_id = $1 AND year = $2",
        member.id, year, role.id, now + ROLE_DURATION)
    await member.add_roles(role, reason="Anniversaire")
    await db_manager.execute(
        "UPDATE birthday_payouts SET role_given = TRUE WHERE user_id = $1 AND year = $2",
        member.id, year)


async def remove_expired_roles(guild) -> None:
    rows = await db_manager.fetch(
        "SELECT user_id, year, role_id FROM birthday_payouts "
        "WHERE role_until <= $1 AND NOT role_removed", discord.utils.utcnow())
    for row in rows:
        member, role = guild.get_member(row["user_id"]), guild.get_role(row["role_id"])
        try:
            if member is not None and role is not None:
                try:
                    await member.remove_roles(role, reason="Fin de l'anniversaire")
                except discord.NotFound:
                    pass  # membre ou rôle disparu entre-temps
            await db_manager.execute(
                "UPDATE birthday_payouts SET role_removed = TRUE WHERE user_id = $1 AND year = $2",
                row["user_id"], row["year"])
        except Exception as e:
            logger.warning("Rôle d'anniversaire de %s non retiré, nouvel essai plus tard : %s",
                           row["user_id"], e)


# ── Passage du jour ───────────────────────────────────────────────────────────

async def run_day(guild, now: datetime) -> None:
    """Fête les anniversaires du jour ; rejouable sans repayer ni réannoncer."""
    local = now.astimezone(PARIS)
    if local.time() < HOUR:
        return
    today = local.date()
    role, resolved = None, False
    for row in await db_manager.fetch(DUE_SQL, today):
        if not celebrated_on(row["day"], row["month"], today):
            continue
        member = guild.get_member(row["user_id"])
        if member is None or member.bot:
            continue
        try:
            await shop.mark_infinite(member)  # un portefeuille infini ne reçoit aucune pièce
            await db_manager.fetchrow("SELECT * FROM birthday_gift($1, $2)", member.id, today.year)
            # Rôle et notification suivent leur propre état : un échec est repris au passage suivant.
            state = await db_manager.fetchrow(STATE_SQL, member.id, today.year)
        except Exception as e:
            logger.error("Cadeau d'anniversaire de %s : %s", member.id, e, exc_info=True)
            continue
        if not state["role_given"]:
            try:
                if not resolved:  # une fois par passage : un rôle tout juste créé n'est pas encore en cache
                    role, resolved = await _birthday_role(guild), True
                if role is not None:
                    await _give_role(member, role, today.year, now)
            except Exception as e:
                logger.warning("Rôle d'anniversaire non attribué à %s : %s", member.id, e)
        if not state["notified"]:
            try:
                detail = (f"{state['amount']} WafiPièces ont été ajoutées à ton portefeuille."
                          if state["amount"] else "Toute la communauté te le souhaite.")
                await db_manager.execute(NOTIFY_SQL, member.id, "Joyeux anniversaire !", detail)
                await db_manager.execute(
                    "UPDATE birthday_payouts SET notified = TRUE WHERE user_id = $1 AND year = $2",
                    member.id, today.year)
            except Exception as e:
                logger.warning("Notification d'anniversaire de %s : %s", member.id, e)
    await _announce(guild, today)


async def _already_announced(guild, channel, member, today: date) -> bool:
    """Annonce envoyée mais jamais marquée (arrêt entre les deux) : on la cherche dans le salon."""
    start = datetime.combine(today, time(0, 0), tzinfo=PARIS)
    text = f"🎂 Joyeux anniversaire {member.mention} !"
    try:
        async for message in channel.history(limit=200, after=start):
            if message.author.id == guild.me.id and message.content.startswith(text):
                return True
    except Exception as e:  # historique interdit : l'annonce reste due
        logger.debug("Historique du salon d'anniversaire illisible : %s", e)
    return False


def announcement_text(mention: str, amount: int) -> str:
    gift = f" Cadeau : **{amount}** WafiPièces 🎁" if amount else ""
    return f"🎂 Joyeux anniversaire {mention} !{gift}"


async def _announce(guild, today: date) -> None:
    channel_id = settings.get("birthday_channel")
    channel = guild.get_channel(int(channel_id)) if channel_id and channel_id.isdigit() else None
    if channel is None:
        return
    for row in await db_manager.fetch(PENDING_SQL, today.year, today):
        member = guild.get_member(row["user_id"])
        if member is None:
            continue
        try:
            if not await _already_announced(guild, channel, member, today):
                await channel.send(
                    announcement_text(member.mention, row["amount"]),
                    allowed_mentions=discord.AllowedMentions(
                        everyone=False, roles=False, users=[member], replied_user=False))
            await db_manager.execute(
                "UPDATE birthday_payouts SET announced = TRUE WHERE user_id = $1 AND year = $2",
                member.id, today.year)
        except Exception as e:
            logger.warning("Annonce d'anniversaire de %s non envoyée, nouvel essai plus tard : %s",
                           member.id, e)
