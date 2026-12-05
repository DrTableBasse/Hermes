"""/publicite : un membre paie une annonce, le staff la valide, Hermes la publie sans mention."""
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import ads, automod_actions, shop
from utils.command_manager import command_enabled
from utils.decorators import administration_only

logger = logging.getLogger(__name__)

ANSWERS = {
    "invalid": ("Texte de 10 à 500 caractères, sans adresse web ni invitation ; le lien, facultatif, "
                "va dans le champ « lien » et commence par https://."),
    "blocked": "Ton texte contient un mot ou une invitation interdits : rien n'a été débité.",
    "closed": "Les publicités ne sont pas encore ouvertes.",
    "pending": "Tu as déjà une publicité en attente du staff.",
    "cooldown": "Une seule publicité publiée toutes les 2 semaines.",
    "funds": f"Il faut {ads.PRICE} WafiPièces.",
    "failed": "Impossible de la transmettre au staff : tu as été remboursé.",
}


def review_view(ad_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(DecisionButton(ad_id, "ok"))
    view.add_item(DecisionButton(ad_id, "no"))
    return view


class DecisionButton(discord.ui.DynamicItem[discord.ui.Button], template=r"pub:(?P<ad>\d+):(?P<action>ok|no)"):
    def __init__(self, ad_id: int, action: str):
        label, style = (("Publier", discord.ButtonStyle.success) if action == "ok"
                        else ("Refuser et rembourser", discord.ButtonStyle.danger))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"pub:{ad_id}:{action}"))
        self.ad_id, self.action = ad_id, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["ad"]), match["action"])

    async def callback(self, interaction: discord.Interaction):
        if not automod_actions.is_staff(interaction.user):
            await interaction.response.send_message("Réservé au staff.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        author = await ads.author(self.ad_id)
        if self.action == "ok":
            status = await ads.approve(interaction.guild, self.ad_id, interaction.user.id)
            done = status == "published"
            answer = {"published": "✅ Publiée.", "failed": "Publication impossible : vérifie le salon, puis réessaie.",
                      "unavailable": "Déjà traitée, ou c'est la tienne."}[status]
            verdict = f"✅ Publiée par {interaction.user.display_name}."
            notice = "📣 Ta publicité a été publiée."
        else:
            done = await ads.reject(self.ad_id, interaction.user.id)
            answer = "Refusée et remboursée." if done else "Déjà traitée."
            verdict = f"❌ Refusée par {interaction.user.display_name}, remboursée."
            notice = "📣 Ta publicité a été refusée : tes pièces sont rendues."
        await interaction.followup.send(answer, ephemeral=True)
        if not done:
            return
        try:
            await interaction.message.edit(content=verdict, view=None,
                                           allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            logger.warning("Message de validation %s non mis à jour : %s", self.ad_id, e)
        member = interaction.guild.get_member(author)
        if member is not None:
            try:
                await member.send(notice)
            except discord.HTTPException as e:
                logger.info("MP publicité impossible à %s : %s", author, e)


class AdsCog(commands.Cog):
    publicite = app_commands.Group(name="publicite", description="Publicités en WafiPièces", guild_only=True)

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(DecisionButton)
        self.expire_loop.start()

    async def cog_unload(self):
        self.expire_loop.cancel()

    @tasks.loop(hours=1)
    async def expire_loop(self):
        try:
            await ads.expire_old()
        except Exception as e:
            logger.error("Expiration des publicités : %s", e)

    @expire_loop.before_loop
    async def before_expire(self):
        await self.bot.wait_until_ready()

    @publicite.command(name="proposer", description=f"Payer une annonce ({ads.PRICE} pièces), validée par le staff")
    @app_commands.describe(texte="10 à 500 caractères", lien="Facultatif, en https://")
    @command_enabled()
    async def propose(self, interaction: discord.Interaction, texte: app_commands.Range[str, 10, 500],
                      lien: app_commands.Range[str, 1, 200] | None = None):
        await interaction.response.defer(ephemeral=True)
        result = await ads.submit(interaction.guild, interaction.user, texte, lien, view=review_view)
        infinite = any(r.id == shop.INFINITE_ROLE_ID for r in interaction.user.roles)
        message = (f"✅ Envoyée au staff. Il te reste {shop.shown(result.get('balance', 0), infinite)} WafiPièces ; sans réponse sous "
                   f"{ads.EXPIRY_DAYS} jours, tu es remboursé." if result["status"] == "sent"
                   else ANSWERS.get(result["status"], "Impossible."))
        await interaction.followup.send(message, ephemeral=True)

    @publicite.command(name="salons", description="Staff : salon des publicités et salon de validation")
    @command_enabled()
    @administration_only()
    async def channels(self, interaction: discord.Interaction, annonces: discord.TextChannel,
                       validation: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        if validation.permissions_for(interaction.guild.default_role).view_channel:
            await interaction.followup.send("Le salon de validation doit être réservé au staff.", ephemeral=True)
            return
        for channel in (annonces, validation):
            rights = channel.permissions_for(interaction.guild.me)
            if not (rights.view_channel and rights.send_messages and rights.embed_links):
                await interaction.followup.send(f"Je ne peux pas écrire dans {channel.mention}.", ephemeral=True)
                return
        await ads.set_channels(annonces.id, validation.id)
        await interaction.followup.send(
            f"✅ Publicités dans {annonces.mention}, validation dans {validation.mention}.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(AdsCog(bot))
