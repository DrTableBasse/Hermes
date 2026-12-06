"""Tombolas et paris tenus par le staff : annonces à boutons, tirage et résultats.

Les pièces ne s'achètent pas et ne valent rien hors du serveur ; les lots restent internes."""
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.economy import events, shop
from utils.access.command_manager import command_enabled
from utils.core.decorators import administration_only
from utils.core.embed_style import Colors, hermes_embed

logger = logging.getLogger(__name__)

NONE = discord.AllowedMentions.none()
STAKE_REFUSALS = {
    "closed": "Les participations sont closes.",
    "funds": "Tu n'as pas assez de WafiPièces (le solde infini ne compte pas ici).",
    "creator": "Tu as créé ce pari : tu ne peux pas y miser.",
    "other_choice": "Tu as déjà misé sur un autre choix.",
    "max": "Tu dépasses le maximum par membre.",
    "invalid": "Quantité invalide.",
}


def render(event, totals: dict) -> discord.Embed:
    """Annonce d'un événement, ouvert ou terminé."""
    raffle = event["kind"] == "raffle"
    lines = []
    if raffle:
        prize = event["item_name"] or "le pot de pièces"
        lines.append(f"Lot : **{prize}**")
        lines.append(f"Billet : **{event['ticket_price']}** 🪙 · {event['max_per_user']} au plus par membre")
        if event["item_name"]:
            lines.append(f"Billets vendus : **{totals.get(0, 0)}** · les pièces des billets sont retirées du jeu")
        else:
            lines.append(f"Billets vendus : **{totals.get(0, 0)}** · pot pour le gagnant : **{event['pot']}** 🪙")
    else:
        total = sum(totals.values())
        for i, option in enumerate(event["options"]):
            staked = totals.get(i, 0)
            share = f" ({round(100 * staked / total)} %)" if total else ""
            mark = "✅ " if event["status"] == "done" and event["winning"] == i else ""
            lines.append(f"{mark}**{i + 1}. {option}** — {staked} 🪙{share}")
        lines.append(f"\nPot : **{event['pot']}** 🪙 · mise de {event['max_per_user']} au plus par membre")
    if event["status"] == "open":
        stamp = int(event["closes_at"].timestamp())
        if event["expired"]:
            lines.append("Participations closes, en attente du résultat.")
        else:
            lines.append(f"Clôture <t:{stamp}:R>")
    elif event["status"] == "cancelled":
        lines.append("**Annulé** : les mises sont rendues.")
    elif raffle:
        lines.append(f"🎉 Gagnant : <@{event['winner_id']}>")
    elif not totals.get(event["winning"]):
        lines.append("Personne n'avait le bon choix : les mises sont rendues.")
    else:
        lines.append("Le pot est partagé entre les gagnants, au prorata de leur mise.")
    title = f"{'🎟️' if raffle else '🎲'}  {event['title']}"
    return hermes_embed(title=title[:256], description="\n".join(lines), color=Colors.GOLD,
                        footer_extra=f"{'Tombola' if raffle else 'Pari'} n° {event['id']}")


def view_for(event) -> discord.ui.View | None:
    if event["status"] != "open" or event["expired"]:
        return None
    view = discord.ui.View(timeout=None)
    if event["kind"] == "raffle":
        view.add_item(JoinButton(event["id"], 0, "Prendre des billets"))
    else:
        for i, option in enumerate(event["options"]):
            view.add_item(JoinButton(event["id"], i, f"{i + 1}. {option}"[:80]))
    return view


async def refresh(bot, event_id: int) -> None:
    """Met l'annonce à jour ; un message supprimé n'empêche rien."""
    event = await events.get(event_id)
    if event is None or not event["message_id"]:
        return
    try:
        # Fil archivé ou cache incomplet : on va chercher le salon.
        channel = bot.get_channel(event["channel_id"]) or await bot.fetch_channel(event["channel_id"])
        message = channel.get_partial_message(event["message_id"])
        await message.edit(embed=render(event, await events.totals(event_id)), view=view_for(event))
    except discord.HTTPException as e:
        logger.warning("Annonce %s non mise à jour : %s", event_id, e)


async def announce(bot, event_id: int) -> None:
    """Publie une seule fois l'issue d'un événement.

    Une erreur passagère est retentée par la boucle ; un salon supprimé ou interdit fait abandonner."""
    if not await events.claim_announcement(event_id):
        return
    try:
        event = await events.get(event_id)
        await refresh(bot, event_id)
        channel = bot.get_channel(event["channel_id"]) or await bot.fetch_channel(event["channel_id"])
        mention = discord.AllowedMentions(users=True, everyone=False, roles=False)
        text = f"<@{event['winner_id']}> remporte la tombola !" if event["winner_id"] else None
        try:
            await channel.send(content=text, embed=render(event, await events.totals(event_id)),
                               allowed_mentions=mention)
        except discord.NotFound:
            await bot.fetch_channel(event["channel_id"])  # lève NotFound si le salon n'existe vraiment plus
            raise RuntimeError("envoi refusé alors que le salon existe")
    except (discord.Forbidden, discord.NotFound) as e:
        # Reste marqué « annoncé » : la boucle n'y revient plus.
        logger.warning("Résultat %s abandonné, salon introuvable ou interdit : %s", event_id, e)
    except Exception as e:
        logger.warning("Résultat %s non publié, nouvel essai à venir : %s", event_id, e)
        await events.release_announcement(event_id)


class AmountModal(discord.ui.Modal):
    def __init__(self, event, choice: int):
        raffle = event["kind"] == "raffle"
        super().__init__(title="Billets" if raffle else "Ta mise")
        self.event_id, self.choice = event["id"], choice
        price = event["ticket_price"] if raffle else 0
        label = f"Nombre de billets ({price} pièce{'s' if price > 1 else ''} l'un)" if raffle else "Pièces à miser"
        self.amount = discord.ui.TextInput(label=label[:45], placeholder=f"De 1 à {event['max_per_user']}",
                                           max_length=3)
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        value = self.amount.value.strip()
        if not value.isdecimal():
            await interaction.response.send_message("Entre un nombre entier.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            result = await events.stake(interaction.user.id, self.event_id, self.choice, int(value))
        except Exception as e:
            logger.error("Participation de %s à %s : %s", interaction.user.id, self.event_id, e)
            await interaction.followup.send("Impossible pour le moment. Vérifie ton /portefeuille.", ephemeral=True)
            return
        if result["status"] != "ok":
            await interaction.followup.send(STAKE_REFUSALS.get(result["status"], "Impossible."), ephemeral=True)
            return
        await interaction.followup.send(f"✅ C'est noté. Il te reste {result['balance']} WafiPièces.", ephemeral=True)
        await refresh(interaction.client, self.event_id)


class JoinButton(discord.ui.DynamicItem[discord.ui.Button], template=r"wafi:(?P<event>\d+):(?P<choice>\d)"):
    """Bouton d'annonce : l'identifiant porte l'événement, il survit donc aux redémarrages."""

    def __init__(self, event_id: int, choice: int, label: str = "Participer"):
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.primary,
                                           custom_id=f"wafi:{event_id}:{choice}"))
        self.event_id, self.choice = event_id, choice

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["event"]), int(match["choice"]), item.label)

    async def callback(self, interaction: discord.Interaction):
        event = await events.get(self.event_id)
        if event is None or event["status"] != "open" or event["expired"]:
            await interaction.response.send_message(STAKE_REFUSALS["closed"], ephemeral=True)
            return
        await interaction.response.send_modal(AmountModal(event, self.choice))


class GamblingCog(commands.Cog):
    tombola = app_commands.Group(name="tombola", description="Tombolas en WafiPièces (staff)", guild_only=True)
    pari = app_commands.Group(name="pari", description="Paris en WafiPièces (staff)", guild_only=True)

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(JoinButton)
        self.close_loop.start()

    async def cog_unload(self):
        self.close_loop.cancel()

    @tasks.loop(minutes=1)
    async def close_loop(self):
        jobs = (
            (events.raffles_to_draw, events.settle),
            (events.abandoned_bets, events.cancel),
            (events.newly_closed_bets, lambda i: refresh(self.bot, i)),
            (events.unannounced, lambda i: announce(self.bot, i)),
        )
        for pending, action in jobs:
            try:
                rows = await pending()
            except Exception as e:
                logger.error("Clôture des tombolas et paris : %s", e)
                continue
            for row in rows:
                try:  # un événement en échec ne bloque pas les autres
                    await action(row["id"])
                except Exception as e:
                    logger.error("Événement %s : %s", row["id"], e)

    @close_loop.before_loop
    async def before_close(self):
        await self.bot.wait_until_ready()

    async def _publish(self, interaction: discord.Interaction, event_id: int):
        event = await events.get(event_id)
        try:
            message = await interaction.channel.send(embed=render(event, {}), view=view_for(event),
                                                     allowed_mentions=NONE)
        except discord.HTTPException:
            await events.cancel(event_id)
            await events.claim_announcement(event_id)
            await interaction.followup.send("Je ne peux pas écrire dans ce salon : rien n'a été créé.",
                                            ephemeral=True)
            return
        await events.set_message(event_id, message.id)
        await interaction.followup.send(f"✅ Publié (n° {event_id}).", ephemeral=True)

    @tombola.command(name="creer", description="Lancer une tombola dans ce salon")
    @app_commands.describe(titre="Nom de la tombola", prix="Prix d'un billet", heures="Durée avant le tirage",
                           billets="Billets au plus par membre", article="Lot : sans article, le pot de pièces")
    @command_enabled()
    @administration_only()
    async def raffle_create(self, interaction: discord.Interaction, titre: app_commands.Range[str, 1, 150],
                            prix: app_commands.Range[int, 1, 100], heures: app_commands.Range[int, 1, 168],
                            billets: app_commands.Range[int, 1, 20] = 5, article: int | None = None):
        await interaction.response.defer(ephemeral=True)
        if article is not None:
            item = next((i for i in await shop.enabled_items() if i["id"] == article and i["kind"] != "voice_room"), None)
            if item is None:
                await interaction.followup.send("Cet article n'est pas en vente.", ephemeral=True)
                return
            if item["kind"] == "role":
                row = await shop.role_of(article)
                problem = await shop.role_problem(interaction.guild, row)
                if problem:
                    await interaction.followup.send(f"Ce lot ne peut pas être attribué : {problem}", ephemeral=True)
                    return
        event_id = await events.create("raffle", titre, heures, billets, interaction.user.id,
                                       interaction.channel_id, ticket_price=prix, item_id=article)
        await self._publish(interaction, event_id)

    @raffle_create.autocomplete("article")
    async def prize_choices(self, interaction: discord.Interaction, current: str):
        needle = current.lower()
        return [app_commands.Choice(name=i["name"][:100], value=i["id"])
                for i in await shop.enabled_items() if i["kind"] != "voice_room" and needle in i["name"].lower()][:25]

    @pari.command(name="creer", description="Ouvrir un pari dans ce salon (tu ne pourras pas y miser)")
    @app_commands.describe(question="La question du pari", choix1="Premier choix", choix2="Deuxième choix",
                           heures="Durée pendant laquelle on peut miser", mise_max="Mise maximale par membre")
    @command_enabled()
    @administration_only()
    async def bet_create(self, interaction: discord.Interaction, question: app_commands.Range[str, 1, 150],
                         choix1: app_commands.Range[str, 1, 60], choix2: app_commands.Range[str, 1, 60],
                         heures: app_commands.Range[int, 1, 168], mise_max: app_commands.Range[int, 1, 100] = 20,
                         choix3: app_commands.Range[str, 1, 60] | None = None,
                         choix4: app_commands.Range[str, 1, 60] | None = None):
        await interaction.response.defer(ephemeral=True)
        options = [c for c in (choix1, choix2, choix3, choix4) if c]
        event_id = await events.create("bet", question, heures, mise_max, interaction.user.id,
                                       interaction.channel_id, options=options)
        await self._publish(interaction, event_id)

    async def _finish(self, interaction: discord.Interaction, event_id: int, kind: str, action):
        await interaction.response.defer(ephemeral=True)
        event = await events.get(event_id)
        if event is None or event["kind"] != kind:
            await interaction.followup.send("Introuvable : choisis dans la liste proposée.", ephemeral=True)
            return
        status = await action()
        messages = {
            "done": "✅ Terminé.", "refunded": "Aucun gagnant : les mises sont rendues.",
            "empty": "Personne n'a participé : annulé.", "cancelled": "✅ Annulé, les mises sont rendues.",
            "closed": "C'est déjà terminé.", "invalid": "Ce numéro de choix n'existe pas.",
            "staked": "Tu participes : un autre membre du staff doit s'en charger"
                      + (" (ou attends le tirage automatique)." if kind == "raffle" else "."),
        }
        await interaction.followup.send(messages.get(status, "Impossible."), ephemeral=True)
        await announce(self.bot, event_id)

    @tombola.command(name="tirer", description="Tirer le gagnant maintenant")
    @command_enabled()
    @administration_only()
    async def raffle_draw(self, interaction: discord.Interaction, tombola: int):
        await self._finish(interaction, tombola, "raffle",
                           lambda: events.settle(tombola, interaction.user.id))

    @tombola.command(name="annuler", description="Annuler une tombola et rembourser")
    @command_enabled()
    @administration_only()
    async def raffle_cancel(self, interaction: discord.Interaction, tombola: int):
        await self._finish(interaction, tombola, "raffle", lambda: events.cancel(tombola, interaction.user.id))

    @pari.command(name="resultat", description="Donner le bon choix et payer les gagnants")
    @app_commands.describe(choix="Numéro du bon choix, comme dans l'annonce")
    @command_enabled()
    @administration_only()
    async def bet_result(self, interaction: discord.Interaction, pari: int, choix: app_commands.Range[int, 1, 4]):
        await self._finish(interaction, pari, "bet",
                           lambda: events.settle(pari, interaction.user.id, choix - 1))

    @pari.command(name="annuler", description="Annuler un pari et rembourser")
    @command_enabled()
    @administration_only()
    async def bet_cancel(self, interaction: discord.Interaction, pari: int):
        await self._finish(interaction, pari, "bet", lambda: events.cancel(pari, interaction.user.id))

    @raffle_draw.autocomplete("tombola")
    @raffle_cancel.autocomplete("tombola")
    async def raffle_choices(self, interaction: discord.Interaction, current: str):
        return await self._choices("raffle", current)

    @bet_result.autocomplete("pari")
    @bet_cancel.autocomplete("pari")
    async def bet_choices(self, interaction: discord.Interaction, current: str):
        return await self._choices("bet", current)

    async def _choices(self, kind: str, current: str):
        needle = current.lower()
        return [app_commands.Choice(name=f"n° {e['id']} · {e['title']}"[:100], value=e["id"])
                for e in await events.open_events(kind) if needle in e["title"].lower()][:25]


async def setup(bot):
    await bot.add_cog(GamblingCog(bot))
