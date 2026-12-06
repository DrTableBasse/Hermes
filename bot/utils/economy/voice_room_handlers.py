"""Ce que font les boutons d'un salon loué. Chaque étape revérifie le droit d'agir."""
from __future__ import annotations

import logging

import discord

from utils.moderation import automod_store
from utils.economy import voice_room_perms as perms, voice_rooms as rooms
from utils.economy.voice_room_controls import PICKS, renewal_message

logger = logging.getLogger(__name__)
renames = perms.RenameLimiter()
FAILED = "Discord a refusé l'action. Réessaie dans un moment."


async def _say(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def _checked(interaction, rental_id: int, action: str):
    """(location, salon) si le membre peut agir ; sinon répond le refus et rend (None, None)."""
    rental = await rooms.get(rental_id)
    problem = await rooms.refusal(interaction.user, rental, action)
    channel = None if problem else interaction.guild.get_channel(rental["channel_id"])
    if problem or channel is None:
        await _say(interaction, problem or "Salon introuvable.")
        return None, None
    return rental, channel


async def on_control(interaction, rental_id: int, action: str) -> None:
    rental, channel = await _checked(interaction, rental_id, action)
    if rental is None:
        return
    if action in ("rename", "limit"):
        await interaction.response.send_modal(ValueModal(rental_id, action))
        return
    if action in PICKS:
        view = discord.ui.View(timeout=120)
        view.add_item(MemberPick(rental_id, action))
        await interaction.response.send_message(PICKS[action], view=view, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        if action == "renew":
            await _say(interaction, renewal_message(await rooms.renew(interaction.guild, interaction.user.id)))
        elif action == "lock":
            mute_role = interaction.guild.get_role(await rooms.mute_role_id(interaction.guild.id) or 0)
            if perms.is_locked(channel, interaction.user):
                await perms.unlock(interaction.guild, channel, interaction.user, mute_role)
                await _say(interaction, "🔓 Salon ouvert.")
            else:
                await perms.lock(interaction.guild, channel, interaction.user)
                await _say(interaction, "🔒 Salon verrouillé : invite qui tu veux.")
    except discord.HTTPException as e:
        logger.warning("Action %s sur le salon %s : %s", action, channel.id, e)
        await _say(interaction, FAILED)


class ValueModal(discord.ui.Modal):
    def __init__(self, rental_id: int, action: str):
        super().__init__(title="Renommer le salon" if action == "rename" else "Nombre de places")
        self.rental_id, self.action = rental_id, action
        self.value = discord.ui.TextInput(
            label="Nouveau nom" if action == "rename" else "0 à 99 (0 : illimité)",
            max_length=80 if action == "rename" else 2)
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        rental, channel = await _checked(interaction, self.rental_id, self.action)
        if rental is None:
            return
        await interaction.response.defer(ephemeral=True)
        text = self.value.value.strip()
        try:
            if self.action == "limit":
                if not (text.isascii() and text.isdigit()):
                    await _say(interaction, "Indique un nombre entre 0 et 99.")
                    return
                await channel.edit(user_limit=int(text), reason="Réglé par le locataire")
            else:
                problem = perms.rename_problem(await automod_store.load_config(interaction.guild.id), text)
                if problem or not renames.allow(channel.id):
                    await _say(interaction, problem or "Deux renommages par 10 minutes au plus.")
                    return
                await channel.edit(name=text, reason="Renommé par le locataire")
        except discord.HTTPException as e:
            logger.warning("Réglage du salon %s : %s", channel.id, e)
            await _say(interaction, FAILED)
            return
        await _say(interaction, "✅ C'est fait.")


class MemberPick(discord.ui.UserSelect):
    def __init__(self, rental_id: int, action: str):
        super().__init__(placeholder=PICKS[action])
        self.rental_id, self.action = rental_id, action

    async def callback(self, interaction: discord.Interaction):
        rental, channel = await _checked(interaction, self.rental_id, self.action)
        if rental is None:
            return
        await interaction.response.defer(ephemeral=True)
        target = self.values[0]
        if not isinstance(target, discord.Member):
            await _say(interaction, "Ce membre n'est pas sur le serveur.")
            return
        done = True
        try:
            if self.action == "invite":
                done = not target.bot and not await rooms.is_muted(target)
                if done:
                    await perms.invite(channel, target)
            elif self.action == "unblock":
                await perms.unblock(channel, target)
            else:
                act = perms.block if self.action == "block" else perms.expel
                done = await act(channel, interaction.user, target)
        except discord.HTTPException as e:
            logger.warning("Action %s sur le salon %s : %s", self.action, channel.id, e)
            await _say(interaction, FAILED)
            return
        await _say(interaction, "✅ C'est fait." if done else "Impossible pour ce membre.")


async def on_dm(interaction, guild, rental_id: int, action: str) -> None:
    if guild is None:
        await _say(interaction, "Serveur indisponible.")
        return
    await interaction.response.defer(ephemeral=True)
    member = guild.get_member(interaction.user.id)  # en MP, `interaction.user` n'a ni rôles ni serveur
    rental = await rooms.get(rental_id)
    problem = "Tu n'es plus sur le serveur." if member is None else await rooms.refusal(member, rental, action)
    if problem:
        await _say(interaction, problem)
        return
    if action == "renew":
        await _say(interaction, renewal_message(await rooms.renew(guild, member.id)))
        return
    await rooms.abandon(member.id)
    when = int(rental["expires_at"].timestamp())
    await _say(interaction, f"C'est noté : plus de rappel, le salon sera supprimé <t:{when}:R>.")
