"""Ancienneté : date d'arrivée des membres, paliers d'années et félicitations.

La date en base (``member_tenure``) fait foi et n'est jamais écrasée : un membre
revenu garde sa première arrivée. Chaque palier n'est enregistré qu'une fois
(``tenure_milestones``). Les calculs sont dans ``utils.tenure``.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import time

import discord
from discord.ext import commands, tasks

from utils import settings
from utils.database import db_manager
from utils.tenure import PARIS, full_years, paris_today, reached_milestones, tenure_label

logger = logging.getLogger(__name__)

# Paliers et marqueur du premier passage en un seul ordre SQL (donc une transaction).
# EXISTS ne voit pas la ligne posée par « mark » : le premier passage rend announced = FALSE.
# La clé tenure_milestones_seeded est hors registre : jamais affichée dans Réglages.
MILESTONES_SQL = """
    WITH ins AS (
        INSERT INTO tenure_milestones (user_id, years, announced)
        SELECT u.id, u.years,
               EXISTS (SELECT 1 FROM bot_settings WHERE key = 'tenure_milestones_seeded')
        FROM unnest($1::bigint[], $2::smallint[]) AS u(id, years)
        ON CONFLICT (user_id, years) DO NOTHING
        RETURNING user_id, years, announced
    ), mark AS (
        INSERT INTO bot_settings (key, value) VALUES ('tenure_milestones_seeded', '1')
        ON CONFLICT (key) DO NOTHING
    )
    SELECT user_id, years, announced FROM ins
"""

JOIN_SQL = """
    INSERT INTO member_tenure (user_id, joined_at, source)
    VALUES ($1, $2, 'join_event')
    ON CONFLICT (user_id) DO NOTHING
"""

BACKFILL_SQL = """
    INSERT INTO member_tenure (user_id, joined_at, source)
    SELECT u.id, u.joined_at, 'discord_backfill'
    FROM unnest($1::bigint[], $2::timestamptz[]) AS u(id, joined_at)
    ON CONFLICT (user_id) DO NOTHING
    RETURNING user_id
"""

SELECT_SQL = "SELECT user_id, joined_at FROM member_tenure WHERE user_id = ANY($1::bigint[])"


def congratulation_text(display_name: str, years: int) -> str:
    name = discord.utils.escape_markdown(display_name)
    return f"🎉 **{name}** fête ses **{tenure_label(years)}** sur SaucisseLand !"


class Tenure(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()  # passage de démarrage et passage de 00:05

    async def cog_load(self):
        self.daily_pass.start()

    async def cog_unload(self):
        self.daily_pass.cancel()

    # ── Enregistrement ───────────────────────────────────────────────────────

    async def record_join(self, member: discord.Member) -> None:
        """Enregistre l'arrivée ; une date déjà connue est conservée."""
        if member.bot:
            return
        await db_manager.execute(JOIN_SQL, member.id, member.joined_at or discord.utils.utcnow())

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        try:
            await self.record_join(member)
        except Exception as e:
            logger.error("Arrivée de %s non enregistrée : %s", member.id, e, exc_info=True)

    async def backfill(self, guild: discord.Guild) -> int:
        """Ajoute les membres présents encore inconnus ; renvoie le nombre inséré."""
        members = [m for m in guild.members if not m.bot and m.joined_at]
        if not members:
            return 0
        rows = await db_manager.fetch(
            BACKFILL_SQL, [m.id for m in members], [m.joined_at for m in members])
        return len(rows)

    # ── Paliers ──────────────────────────────────────────────────────────────

    async def process_milestones(self, guild: discord.Guild) -> list[tuple[int, int]]:
        """Enregistre les paliers atteints et félicite ; renvoie les couples (membre, années) nouveaux.

        Premier passage : tout est enregistré sans message.
        """
        present = [m.id for m in guild.members if not m.bot]
        recorded = await db_manager.fetch(SELECT_SQL, present)
        if not recorded:
            # Rien en base : poser le marqueur ferait annoncer tout l'historique ensuite.
            return []
        today = paris_today()
        pairs = [(row["user_id"], years)
                 for row in recorded
                 for years in reached_milestones(full_years(row["joined_at"], today))]
        rows = await db_manager.fetch(
            MILESTONES_SQL, [u for u, _ in pairs], [y for _, y in pairs])

        highest: dict[int, int] = {}  # un seul message par membre
        for row in rows:
            if row["announced"]:
                highest[row["user_id"]] = max(row["years"], highest.get(row["user_id"], 0))
        for user_id, years in highest.items():
            member = guild.get_member(user_id)
            if member is not None:
                await self._congratulate(member, years)
        return [(row["user_id"], row["years"]) for row in rows]

    async def _congratulate(self, member: discord.Member, years: int) -> None:
        """Message dans le salon des succès puis rôles ; l'un n'empêche pas l'autre."""
        try:
            channel = await settings.configured_channel(member.guild, "achievements_channel")
            if channel is not None:
                await channel.send(
                    congratulation_text(member.display_name, years),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
        except Exception as e:
            logger.warning("Félicitations d'ancienneté pour %s non envoyées : %s", member.id, e)
        try:
            engine = self.bot.get_cog("RoleEngine")
            if engine is not None:
                await engine.evaluate_member(member)
        except Exception as e:
            logger.error("Évaluation des rôles (ancienneté) pour %s : %s", member.id, e, exc_info=True)

    # ── Passage quotidien ────────────────────────────────────────────────────

    async def run_pass(self) -> None:
        """Rattrapage des arrivées puis paliers. Ne lève jamais."""
        try:
            guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0") or "0"))
            if guild is None or guild.unavailable or not guild.chunked:
                logger.warning("Ancienneté : serveur ou liste des membres indisponible, passage reporté")
                return
            async with self._lock:
                added = await self.backfill(guild)  # en échec : pas de paliers sur une base partielle
                new = await self.process_milestones(guild)
            if added or new:
                logger.info("Ancienneté : %d arrivées ajoutées, %d paliers", added, len(new))
        except Exception as e:
            logger.error("Passage d'ancienneté : %s", e, exc_info=True)

    @commands.Cog.listener()
    async def on_ready(self):
        """Reconnexion complète : des arrivées ont pu être manquées. Le verrou évite le doublon."""
        await settings.ready.wait()
        await self.run_pass()

    @tasks.loop(time=time(0, 5, tzinfo=PARIS))
    async def daily_pass(self):
        await self.run_pass()

    @daily_pass.before_loop
    async def _before_daily_pass(self):
        await self.bot.wait_until_ready()
        await settings.ready.wait()  # salon des succès lu en base
        await self.run_pass()  # rattrapage au démarrage


async def setup(bot: commands.Bot):
    await bot.add_cog(Tenure(bot))
