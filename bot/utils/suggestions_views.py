"""Boutons persistants des suggestions (``custom_id`` ``sugg:up:<id>`` / ``sugg:down:<id>``)."""
import discord

from utils.crash_notice import guard


class VoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"sugg:(?P<way>up|down):(?P<id>\d+)"):
    def __init__(self, suggestion_id: int, value: int):
        way = "up" if value == 1 else "down"
        super().__init__(discord.ui.Button(
            emoji="👍" if value == 1 else "👎",
            style=discord.ButtonStyle.success if value == 1 else discord.ButtonStyle.danger,
            custom_id=f"sugg:{way}:{suggestion_id}"))
        self.suggestion_id, self.value = suggestion_id, value

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), 1 if match["way"] == "up" else -1)

    @guard
    async def callback(self, interaction: discord.Interaction):
        from utils import suggestions
        await interaction.response.defer(ephemeral=True)
        message = await suggestions.vote(interaction.guild, interaction.user, self.suggestion_id, self.value)
        await interaction.followup.send(message, ephemeral=True)
