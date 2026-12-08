"""Annonce d'un événement et boutons persistants (``custom_id`` préfixés ``cevent:``)."""
from __future__ import annotations

import discord

from utils.crash_notice import guard
from utils import community_events as ce
from utils.embed_style import Colors, hermes_embed, user_mention, voice_time

REFUSALS = {
    "full": "L'événement est complet.",
    "started": "L'événement a commencé : les inscriptions sont closes.",
    "ended": "Cet événement est terminé.",
    "cancelled": "Cet événement est annulé.",
    "not_found": "Cet événement n'existe plus.",
    "not_member": "Rejoins d'abord le serveur Discord.",
    "invalid": "Réponse inconnue.",
}
CONFIRMATIONS = {"yes": "✅ Tu viens, je te préviendrai.", "maybe": "🤔 Noté : peut-être.",
                 "no": "👋 Tu n'es plus inscrit."}
LABELS = {"yes": ("Je viens", discord.ButtonStyle.success),
          "maybe": ("Peut-être", discord.ButtonStyle.secondary),
          "no": ("Je ne viens plus", discord.ButtonStyle.danger)}


def render(event, signups) -> discord.Embed:
    yes = sum(1 for s in signups if s["answer"] == "yes")
    maybe = len(signups) - yes
    stamp = int(event["starts_at"].timestamp())
    minutes = int((event["ends_at"] - event["starts_at"]).total_seconds() // 60)
    lines = [event["description"], ""] if event["description"] else []
    lines.append(f"🗓️ {ce.paris_text(event['starts_at'])} (heure de Paris) · <t:{stamp}:R>")
    lines.append(f"⏱️ {voice_time(minutes * 60)}")
    if event.get("game_name"):
        lines.append(f"🎮 {event['game_name']}")
    lines.append(f"Organisé par {user_mention(event['organizer_id'])}")
    title = event["title"]
    if event["status"] == "cancelled":
        title = f"Annulé · {title}"
        lines.append("\n**Annulé**")
    elif event["status"] == "done":
        lines += ["", "**Compte rendu**", ce.report_text(event["report"])]
    else:
        places = f" / {event['capacity']}" if event["capacity"] else ""
        lines.append(f"\n✅ Je viens : **{yes}{places}** · 🤔 Peut-être : **{maybe}**")
    return hermes_embed(title=f"📅 {title}"[:256], description="\n".join(lines)[:4096], color=Colors.PURPLE,
                        footer_extra=f"Événement n° {event['id']}")


def signup_view(event, now) -> discord.ui.View | None:
    if event["status"] != "scheduled" or now >= event["starts_at"]:
        return None
    view = discord.ui.View(timeout=None)
    for answer in LABELS:
        view.add_item(SignupButton(event["id"], answer))
    return view


def extend_view(event_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(ExtendButton(event_id))
    return view


class SignupButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"cevent:(?P<answer>yes|maybe|no):(?P<event>\d+)"):
    def __init__(self, event_id: int, answer: str):
        label, style = LABELS[answer]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"cevent:{answer}:{event_id}"))
        self.event_id, self.answer = event_id, answer

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["event"]), match["answer"])

    @guard
    async def callback(self, interaction: discord.Interaction):
        from utils import community_events_flow as flow
        await interaction.response.defer(ephemeral=True)
        status = await flow.signup(interaction.guild, self.event_id, interaction.user.id, self.answer)
        message = CONFIRMATIONS[self.answer] if status == "ok" else REFUSALS.get(status, "Impossible.")
        await interaction.followup.send(message, ephemeral=True)


class ExtendButton(discord.ui.DynamicItem[discord.ui.Button], template=r"cevent:extend:(?P<event>\d+)"):
    def __init__(self, event_id: int):
        super().__init__(discord.ui.Button(label="Prolonger de 30 min", style=discord.ButtonStyle.primary,
                                           custom_id=f"cevent:extend:{event_id}"))
        self.event_id = event_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["event"]))

    @guard
    async def callback(self, interaction: discord.Interaction):
        from utils import community_events_flow as flow
        await interaction.response.defer(ephemeral=True)
        result = await flow.extend(interaction.guild, self.event_id, interaction.user)
        await interaction.followup.send(result, ephemeral=True)
