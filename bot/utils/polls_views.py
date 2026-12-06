"""Boutons persistants des sondages (``custom_id`` ``poll:<sondage>:<option>``)."""
import discord


class OptionButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:(?P<id>\d+):(?P<idx>\d)"):
    def __init__(self, poll_id: int, index: int, label: str = ""):
        super().__init__(discord.ui.Button(label=f"{index + 1}. {label}"[:80] if label else f"Option {index + 1}",
                                           style=discord.ButtonStyle.secondary, custom_id=f"poll:{poll_id}:{index}"))
        self.poll_id, self.index = poll_id, index

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), int(match["idx"]))

    async def callback(self, interaction: discord.Interaction):
        from utils import polls
        await interaction.response.defer(ephemeral=True)
        message = await polls.vote(interaction.guild, interaction.user, self.poll_id, self.index)
        await interaction.followup.send(message, ephemeral=True)
