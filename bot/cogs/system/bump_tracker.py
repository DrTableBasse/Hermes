import re
import logging
import discord
from discord.ext import commands
from utils import shop
from utils import settings
from utils.embed_style import hermes_embed, Colors

logger = logging.getLogger(__name__)
DISBOARD_ID         = 302050872383242240
CARLGG_ID           = 235148962103951360


def _extract_bumper_id(message: discord.Message) -> int | None:
    """Try every available Discord API surface to find who ran /bump."""
    # interaction_metadata (discord.py 2.5+ — preferred)
    meta = getattr(message, 'interaction_metadata', None)
    if meta is not None:
        user = getattr(meta, 'user', None)
        if user is not None:
            return user.id
        uid = getattr(meta, 'user_id', None)
        if uid is not None:
            return int(uid)

    # message.interaction (deprecated but still populated by some clients)
    intr = getattr(message, 'interaction', None)
    if intr is not None:
        user = getattr(intr, 'user', None)
        if user is not None:
            return user.id

    # Embed text fallback: DISBOARD embeds a <@USER_ID> mention
    if message.embeds:
        for embed in message.embeds:
            text = ' '.join(filter(None, [
                embed.description, embed.title,
                *(f.name for f in embed.fields),
                *(f.value for f in embed.fields),
            ]))
            m = re.search(r'<@!?(\d+)>', text)
            if m:
                return int(m.group(1))

    return None


def bump_log_embed(member: str, channel: str, when, count: int, progression: str, coins: int,
                   role_given: str | None, footer: str) -> discord.Embed:
    embed = hermes_embed(title="📣 Commande /bump détectée !", color=Colors.BLUE)
    embed.add_field(name="Utilisateur",     value=member,  inline=True)
    embed.add_field(name="Salon",           value=channel, inline=True)
    embed.add_field(name="Heure",           value=discord.utils.format_dt(when, 'F'), inline=False)
    embed.add_field(name="Bumps total 🏅",  value=f"{count} bump{'s' if count != 1 else ''}", inline=True)
    embed.add_field(name="Progression 🎖️", value=progression, inline=True)
    if coins:
        embed.add_field(name="WafiPièces 🪙", value=f"+{coins}", inline=True)
    if role_given:
        embed.add_field(name="🎊 Rôle obtenu", value=f"**{role_given}** attribué !", inline=False)
    embed.set_footer(text=footer)
    return embed


class BumpTrackerCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.channel.id != settings.get_int('bump_channel'):
            return
        if message.author.id == CARLGG_ID:
            if 'bumped this server' not in message.content:
                return
        elif message.author.id != DISBOARD_ID:
            return

        # Démarre le compte à rebours des rappels (/rappel-bump), quel que soit l'auteur
        try:
            from utils.database import bump_reminder_manager
            await bump_reminder_manager.record_bump(message.created_at)
        except Exception as e:
            logger.error("BumpTracker: enregistrement du bump pour les rappels échoué: %s", e)

        bumper_id = _extract_bumper_id(message)
        if bumper_id is None:
            logger.warning(
                "BumpTracker: impossible de déterminer l'auteur du bump (msg %s, author %s)",
                message.id, message.author.id,
            )
            return

        from utils.database import bump_manager, quest_manager, achievement_manager, xp_manager, voice_manager

        guild = message.guild

        # Sync member into user_voice_data — required by the FK on user_bump_stats
        try:
            member = guild.get_member(bumper_id) or await guild.fetch_member(bumper_id)
        except discord.NotFound:
            logger.warning("BumpTracker: membre %s introuvable dans le serveur", bumper_id)
            return
        except Exception as e:
            logger.error("BumpTracker: fetch_member %s échoué: %s", bumper_id, e)
            return

        try:
            await voice_manager.sync_member(
                bumper_id,
                member.name,
                member.display_name,
                str(member.display_avatar.url) if member.display_avatar else None,
            )
        except Exception as e:
            logger.error("BumpTracker: sync_member %s échoué: %s", bumper_id, e)
            return

        # Increment bump count and related systems
        try:
            await bump_manager.increment(bumper_id)
            completed_quests = await quest_manager.update_progress(bumper_id, 'bumps', 1)
            await xp_manager.add_xp(bumper_id, xp_manager.XP_BUMP)
            coins = await shop.bump_reward(bumper_id)
        except Exception as e:
            logger.error("BumpTracker: incrément bump %s échoué: %s", bumper_id, e)
            return

        new_count = await bump_manager.get_count(bumper_id)

        # Rôle de bump : règle automatique « bumps ≥ seuil » appliquée par le moteur
        role_just_given = False
        role_label = "Bumper Fou"
        progression = None
        engine = self.bot.get_cog('RoleEngine')
        if engine:
            try:
                added, _removed = await engine.evaluate_member(member)
                rule = await engine.bump_rule()
                if rule:
                    threshold = int(rule.condition_value)
                    role = guild.get_role(rule.role_id)
                    role_label = role.name if role else "Bumper Fou"
                    role_just_given = rule.role_id in added
                    if new_count >= threshold:
                        progression = f"Rôle **{role_label}** obtenu 🎉 ({new_count} bumps au total)"
                    else:
                        progression = f"{new_count}/{threshold} vers le rôle **{role_label}**"
            except Exception as e:
                logger.warning("BumpTracker: règles de rôles échouées pour %s: %s", bumper_id, e)
        if progression is None:
            progression = f"{new_count} bumps au total"

        source = "carl.gg" if message.author.id == CARLGG_ID else "DISBOARD"
        embed = bump_log_embed(member.mention, message.channel.mention, message.created_at, new_count, progression,
                               coins, role_label if role_just_given else None, f"Message {source} ID : {message.id}")
        try:
            log_channel = await settings.configured_channel(message.guild, 'bump_log_channel')
            if log_channel:
                await log_channel.send(embed=embed)
            else:
                logger.warning("BumpTracker: canal log %s introuvable", settings.get('bump_log_channel'))
        except Exception as e:
            logger.warning("BumpTracker: envoi embed échoué: %s", e)

        # Quest notifications
        if completed_quests:
            quest_cog = self.bot.get_cog('WeeklyQuestsCog')
            if quest_cog:
                for q in completed_quests:
                    await quest_cog.notify(bumper_id, q)

        # Achievements
        try:
            unlocked = await achievement_manager.check_and_unlock(bumper_id, 'bumps', new_count)
            if unlocked:
                notifier = self.bot.get_cog('AchievementsNotifier')
                if notifier:
                    for a in unlocked:
                        await notifier.notify(bumper_id, a['id'])
        except Exception as e:
            logger.warning("BumpTracker: achievements check échoué pour %s: %s", bumper_id, e)


async def setup(bot: commands.Bot):
    await bot.add_cog(BumpTrackerCog(bot))
