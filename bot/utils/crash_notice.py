"""Ce que lit la personne quand le bot plante.

La trace part dans le salon d'alertes par la capture des journaux (``utils.error_reports``) : ici, on
journalise en ``ERROR`` et on dit à la personne quoi faire. Rien dans ce module ne doit lever.
"""
import asyncio
import functools
import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.database import db_manager

logger = logging.getLogger(__name__)

_TEXT = "Le bot s'est viandé, ouvre un ticket sur le salon {salon} pour contacter le staff !"
_DEFAULT_CHANNEL = "#nous-contacter"
_LOOKUP_TIMEOUT = 1.0  # Discord n'attend que 3 s la première réponse
# Refus normaux : droits, délai d'attente entre deux commandes, commande retirée, saisie invalide.
_REFUSALS = (app_commands.CheckFailure, app_commands.CommandNotFound, app_commands.TransformerError)


def is_crash(error: app_commands.AppCommandError) -> bool:
    return not isinstance(error, _REFUSALS)


async def crash_text(guild) -> str:
    salon = _DEFAULT_CHANNEL
    try:
        row = await asyncio.wait_for(db_manager.fetchrow(
            "SELECT channel_id FROM ticket_panels WHERE guild_id = $1 ORDER BY id LIMIT 1", guild.id),
            _LOOKUP_TIMEOUT)
        if row and row["channel_id"]:
            salon = f"<#{row['channel_id']}>"
    except Exception:  # la base peut être la cause de la panne
        logger.warning("Salon des tickets illisible", exc_info=True)
    return _TEXT.format(salon=salon)


async def tell(interaction: discord.Interaction, detail: str = "") -> None:
    """Répond à la personne seule ; ``detail`` (conseil propre à l'action) est gardé devant."""
    try:
        text = await crash_text(interaction.guild)
        if detail:
            text = f"{detail}\n{text}"
        if interaction.response.is_done():
            if interaction.response.type is discord.InteractionResponseType.deferred_channel_message:
                # Le premier suivi reprend la visibilité du defer(), public ou non : on le consomme d'abord.
                try:
                    await (await interaction.followup.send("…", ephemeral=True, wait=True)).delete()
                except discord.HTTPException:  # le message de panne part quand même
                    logger.warning("Attente non retirée", exc_info=True)
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except Exception:  # interaction expirée, droits : pas de seconde alerte pour cela
        logger.warning("Message de panne non envoyé", exc_info=True)


def guard(callback):
    """Pour ``DynamicItem.callback`` : discord.py n'offre aucun gestionnaire d'erreur à ces boutons."""
    @functools.wraps(callback)
    async def wrapped(self, interaction: discord.Interaction):
        try:
            await callback(self, interaction)
        except Exception:
            logger.exception("Bouton en échec : %s", type(self).__name__)
            await tell(interaction)

    wrapped.__crash_guarded__ = True
    return wrapped


async def _view_error(self, interaction, error, item):
    logger.error("Erreur dans la vue %s", type(self).__name__, exc_info=error)
    await tell(interaction)


async def _modal_error(self, interaction, error):
    logger.error("Erreur dans le formulaire %s", type(self).__name__, exc_info=error)
    await tell(interaction)


async def on_command_error(ctx, error) -> None:
    """Commandes « ! » : le bot n'en a pas, et un message commençant par « ! » n'est pas une erreur."""
    if isinstance(error, (commands.CommandNotFound, commands.UserInputError, commands.CheckFailure)):
        return
    logger.error("Commande préfixée en échec", exc_info=error)


def install() -> None:
    """Remplace le gestionnaire d'erreur par défaut de toutes les vues et de tous les formulaires."""
    discord.ui.View.on_error = _view_error
    discord.ui.Modal.on_error = _modal_error
