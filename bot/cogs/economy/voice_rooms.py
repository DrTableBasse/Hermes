"""Salons vocaux loués : boutons persistants, rappels, échéances et journal."""
import logging
import os

import discord
from discord.ext import commands, tasks

from utils.economy import voice_room_log as vlog, voice_room_perms as perms, voice_rooms as rooms
from utils.core.database import db_manager
from utils.economy.voice_room_controls import ControlButton, DmButton

logger = logging.getLogger(__name__)


class VoiceRoomsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(ControlButton, DmButton)
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(minutes=5)
    async def loop(self):
        # Sans la liste complète des membres, un locataire présent passerait pour parti.
        guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0")))
        if guild is None or not guild.chunked:
            return
        for job in (rooms.repair_pending, rooms.expire, rooms.restore_access, rooms.remind):
            try:
                await job(guild)
            except Exception as e:
                logger.error("Salons loués (%s) : %s", job.__name__, e)
        try:
            await vlog.purge()
        except Exception as e:
            logger.error("Purge du journal des salons : %s", e)

    @loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        rental = await rooms.current(member.id)
        if rental is not None:
            await rooms.end(member.guild, rental["id"], "left")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if channel.type == discord.ChannelType.voice:
            await rooms.channel_deleted(channel.id)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.roles == after.roles:
            return
        role_id = await rooms.mute_role_id(after.guild.id)
        muted = any(r.id == role_id for r in after.roles)
        if muted == any(r.id == role_id for r in before.roles):
            return
        if not muted:
            await rooms.restore_access(after.guild, after.id)
            return
        for row in await db_manager.fetch("SELECT user_id, channel_id FROM voice_rentals WHERE status = 'active'"):
            channel = after.guild.get_channel(row["channel_id"])
            if channel is not None:
                try:
                    await perms.revoke_allows(channel, after, keep_view=row["user_id"] == after.id)
                except discord.HTTPException as e:
                    logger.warning("Droits d'un membre muté non retirés sur %s : %s", channel.id, e)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is not None:
            await vlog.record(message)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        if "content" in payload.data:
            await vlog.record_edit(payload.message_id, payload.data["content"])

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        await vlog.record_delete([payload.message_id])

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload):
        await vlog.record_delete(payload.message_ids)


async def setup(bot):
    await bot.add_cog(VoiceRoomsCog(bot))
