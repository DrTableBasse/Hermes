"""Message de démarrage (réglage « Salon du message de démarrage »)."""
import discord

from utils.embed_style import Colors, hermes_embed


def startup_embed(avatar_url: str) -> discord.Embed:
    embed = hermes_embed(
        title="Hermes au pied ! 🐾",
        description="Bark Bark ! Je suis prêt à servir ! 🐶",
        color=Colors.GOLD,
        thumbnail_url=avatar_url,
        footer_extra="Développé avec ❤️ par Dr.TableBasse",
    )
    embed.add_field(name="Nom du Bot", value="Hermes", inline=False)
    embed.add_field(name="Github du Bot", value="[Github](https://github.com/drtablebasse/Hermes)", inline=False)
    return embed
