"""Rang « à la fin » d'un salon déplacé dans une catégorie (déplacement depuis le site)."""
from types import SimpleNamespace as NS

import discord

from utils import channels_api


def _ch(cid, kind, category_id=None):
    return NS(id=cid, type=kind, category_id=category_id)


def _guild():
    cat_a, cat_b = _ch(1, discord.ChannelType.category), _ch(2, discord.ChannelType.category)
    chans = [
        cat_a, cat_b,
        _ch(10, discord.ChannelType.text, 1), _ch(11, discord.ChannelType.voice, 1),
        _ch(12, discord.ChannelType.text, 2),
        _ch(13, discord.ChannelType.text),                       # hors catégorie
    ]
    return NS(channels=chans), {c.id: c for c in chans}


def test_fin_de_categorie_compte_les_salons_du_parent_cible():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[12], by_id[1]) == 2   # texte + vocal déjà dedans
    assert channels_api.end_position(guild, by_id[10], by_id[2]) == 1


def test_le_salon_deplace_ne_se_compte_pas_lui_meme():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[10], by_id[1]) == 1


def test_sortie_de_categorie_donne_la_fin_des_salons_libres():
    guild, by_id = _guild()
    assert channels_api.end_position(guild, by_id[10], None) == 1       # seul « 13 » est libre


def test_place_last_envoie_le_rang_par_categorie_a_l_api():
    import asyncio
    guild, by_id = _guild()
    calls = []

    class Http:
        async def bulk_channel_update(self, guild_id, data, reason=None):
            calls.append((guild_id, data, reason))

    guild.id, guild._state = 9, NS(http=Http())
    asyncio.run(channels_api.place_last(guild, by_id[12], by_id[1], "Via le site"))
    assert calls == [(9, [{"id": 12, "position": 2, "parent_id": 1, "lock_permissions": False}], "Via le site")]


def test_place_last_ne_remonte_jamais_une_erreur_discord():
    import asyncio
    guild, by_id = _guild()

    class Http:
        async def bulk_channel_update(self, *a, **k):
            raise RuntimeError("Discord indisponible")

    guild.id, guild._state = 9, NS(http=Http())
    asyncio.run(channels_api.place_last(guild, by_id[12], by_id[1]))   # ne lève pas
