"""WafiPiece : /portefeuille, /boutique, /acheter, /pieces, et retrait des rôles temporaires."""
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.economy import shop
from utils.access.command_manager import command_enabled
from utils.core.decorators import administration_only
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

REFUSALS = {
    "funds": "Tu n'as pas assez de WafiPièces.",
    "owned": "Tu as déjà cet article.",
    "unavailable": "Cet article n'est plus en vente.",
    "not_member": "Membre introuvable sur le serveur.",
    "role_unavailable": "Ce rôle n'est pas disponible pour le moment.",
    "failed": "Discord a refusé : tu as été remboursé.",
    "muted": "Impossible tant que tu es mute.",
    "banned": "La location de salon t'est interdite.",
    "full": "Tous les salons sont loués pour le moment.",
    "no_category": "La location de salons n'est pas encore ouverte.",
}


GIFT_REFUSALS = {
    "self": "Tu ne peux pas te donner des pièces.",
    "bot": "Les bots n'ont pas de portefeuille.",
    "too_new": f"Il faut un compte de {shop.GIFT_ACCOUNT_DAYS} jours et {shop.GIFT_MEMBER_DAYS} jours sur le serveur.",
    "funds": "Tu n'as pas assez de WafiPièces.",
    "send_cap": f"Tu ne peux donner que {shop.GIFT_CAP} pièces par jour.",
    "receive_cap": f"Ce membre ne peut recevoir que {shop.GIFT_CAP} pièces par jour.",
}


def describe(item) -> str:
    days = item["duration_days"]
    length = f" · {days} j" if days else ""
    return f"**{item['name']}** — {item['price']} 🪙{length}\n{item['description']}".rstrip()


class ShopCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.expire_loop.start()

    def cog_unload(self):
        self.expire_loop.cancel()

    @tasks.loop(minutes=5)
    async def expire_loop(self):
        # Un seul serveur : ailleurs, les membres « absents » seraient remboursés ou expirés à tort.
        guild = self.bot.get_guild(int(os.getenv("GUILD_ID", "0")))
        if guild is None or not guild.chunked:
            return
        try:
            await shop.sync_infinite(guild)
            await shop.repair_ungranted(guild)
            await shop.expire_due(guild)
            await shop.remind_expiring(guild)
        except Exception as e:
            logger.error("Expiration de la boutique : %s", e)

    @expire_loop.before_loop
    async def before_expire(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.roles != after.roles and after.guild.id == int(os.getenv("GUILD_ID", "0")):
            await shop.mark_infinite(after)

    @app_commands.command(name="portefeuille", description="Ton solde de WafiPièces")
    @command_enabled()
    async def portefeuille(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        amount = await shop.balance(interaction.user.id)
        infinite = isinstance(interaction.user, discord.Member) and await shop.mark_infinite(interaction.user)
        await interaction.followup.send(
            f"🪙 Tu as {shop.shown(amount, infinite)} WafiPièces. On en gagne surtout avec les /quests et /bump, "
            f"un peu en vocal et en parlant ({shop.DAILY_CAP} par jour au plus, quêtes non comprises).", ephemeral=True)

    @app_commands.command(name="boutique", description="Les articles en vente")
    @command_enabled()
    async def boutique(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        items = await shop.enabled_items()
        text = "\n\n".join(describe(i) for i in items)[:4000] if items else "La boutique est vide pour l'instant."
        embed = hermes_embed(title="🛒  Boutique", description=text, color=Colors.GOLD)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="acheter", description="Acheter un article de la boutique")
    @app_commands.guild_only()
    @command_enabled()
    async def acheter(self, interaction: discord.Interaction, article: int):
        await interaction.response.defer(ephemeral=True)
        result = await shop.buy(interaction.guild, interaction.user.id, article)
        if result["status"] == "bought":
            message = f"✅ Acheté ! Il te reste {shop.shown(result['balance'], result.get('infinite', False))} WafiPièces."
        else:
            message = REFUSALS.get(result["status"], "Achat impossible.")
        await interaction.followup.send(message, ephemeral=True)

    @acheter.autocomplete("article")
    async def article_choices(self, interaction: discord.Interaction, current: str):
        needle = current.lower()
        return [app_commands.Choice(name=f"{i['name']} ({i['price']} pièces)"[:100], value=i["id"])
                for i in await shop.enabled_items() if needle in i["name"].lower()][:25]

    @app_commands.command(name="donner", description="Donner des WafiPièces à un membre")
    @app_commands.guild_only()
    @command_enabled()
    async def donner(self, interaction: discord.Interaction, membre: discord.Member,
                     montant: app_commands.Range[int, 1, shop.GIFT_CAP]):
        try:
            result = await shop.give(interaction.user, membre, montant)
        except Exception as e:
            logger.error("Don de %s à %s : %s", interaction.user.id, membre.id, e)
            await interaction.response.send_message(
                "Don impossible pour le moment. Vérifie ton /portefeuille avant de réessayer.", ephemeral=True)
            return
        if result["status"] == "sent":
            await interaction.response.send_message(
                f"🎁 {interaction.user.mention} donne **{montant}** WafiPièces à {membre.mention}.",
                allowed_mentions=discord.AllowedMentions(users=[membre]))
            return
        message = GIFT_REFUSALS.get(result["status"], "Don impossible.")
        if result["status"] == "funds" and any(r.id == shop.INFINITE_ROLE_ID for r in interaction.user.roles):
            message = (f"Ton solde infini ne vaut que pour la boutique. Pièces réellement possédées : "
                       f"{result['balance']}.")
        await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(name="pieces", description="Staff : ajouter ou retirer des WafiPièces")
    @app_commands.describe(montant="Négatif pour retirer", motif="Obligatoire, conservé au registre")
    @command_enabled()
    @administration_only()
    async def pieces(self, interaction: discord.Interaction, membre: discord.Member,
                     montant: app_commands.Range[int, -100000, 100000],
                     motif: app_commands.Range[str, 1, 200]):
        if montant == 0 or not motif.strip():
            await interaction.response.send_message("Montant et motif obligatoires.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        result = await shop.staff_move(membre.id, montant, motif.strip(), interaction.user.display_name)
        if not result["applied"]:
            message = f"Impossible : {membre.display_name} n'a que {result['balance']} WafiPièces."
        else:
            message = f"✅ {montant:+} pour {membre.display_name}. Solde : {result['balance']}."
        await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="role-definitif", description="Staff : Super-Membre loué rendu définitif (don)")
    @app_commands.guild_only()
    @command_enabled()
    @administration_only()
    async def role_definitif(self, interaction: discord.Interaction, membre: discord.Member):
        await interaction.response.defer(ephemeral=True)
        names = await shop.make_permanent(membre.id)
        if names:
            logger.info("Rôle rendu définitif pour %s par %s", membre.id, interaction.user.id)
        message = (f"✅ Définitif pour {membre.display_name} : {', '.join(names)}. Les pièces ne sont pas rendues."
                   if names else f"Aucun Super-Membre loué en cours pour {membre.display_name}.")
        await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    await bot.add_cog(ShopCog(bot))
