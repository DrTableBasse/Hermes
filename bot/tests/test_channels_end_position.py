"""Position « à la fin » d'un salon déplacé dans une catégorie (déplacement depuis le site)."""
import asyncio
from types import SimpleNamespace as NS

import discord

from utils.server import channels_api


def _ch(cid, kind, category_id=None, position=0):
    return NS(id=cid, type=kind, category_id=category_id, position=position)


def _guild():
    cat_a, cat_b = _ch(1, discord.ChannelType.category), _ch(2, discord.ChannelType.category)
    chans = [
        cat_a, cat_b,
        _ch(10, discord.ChannelType.text, 1, position=30), _ch(11, discord.ChannelType.voice, 1, position=4),
        _ch(12, discord.ChannelType.text, 2, position=41),
        _ch(13, discord.ChannelType.text, None, position=2),         # hors catégorie
    ]
    return NS(channels=chans, id=9), {c.id: c for c in chans}


def test_fin_de_categorie_suit_le_dernier_salon_de_meme_nature():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[12], by_id[1]) == 31   # texte : après 30 (pas le vocal 4)
    assert channels_api.end_position(guild, by_id[11], by_id[2]) is None  # aucun vocal dans la cible
    assert channels_api.end_position(guild, by_id[10], by_id[2]) == 42


def test_le_salon_deplace_ne_se_compte_pas_lui_meme():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[10], by_id[1]) is None  # seul texte de la catégorie


def test_sortie_de_categorie_suit_les_salons_libres():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[10], None) == 3         # après « 13 » (position 2)


def test_place_last_envoie_la_position_absolue_a_l_api():
    guild, by_id = _guild()
    calls = []

    class Http:
        async def bulk_channel_update(self, guild_id, data, reason=None):
            calls.append((guild_id, data, reason))

    guild._state = NS(http=Http())
    asyncio.run(channels_api.place_last(guild, by_id[12], by_id[1], "Via le site"))
    assert calls == [(9, [{"id": 12, "position": 31, "parent_id": 1, "lock_permissions": False}], "Via le site")]


def test_place_last_ne_fait_rien_si_la_categorie_cible_est_vide():
    guild, by_id = _guild()
    calls = []

    class Http:
        async def bulk_channel_update(self, *a, **k):
            calls.append(a)

    guild._state = NS(http=Http())
    asyncio.run(channels_api.place_last(guild, by_id[11], by_id[2]))
    assert calls == []


def test_place_last_ne_remonte_jamais_une_erreur_discord():
    guild, by_id = _guild()

    class Http:
        async def bulk_channel_update(self, *a, **k):
            raise RuntimeError("Discord indisponible")

    guild._state = NS(http=Http())
    asyncio.run(channels_api.place_last(guild, by_id[12], by_id[1]))   # ne lève pas
