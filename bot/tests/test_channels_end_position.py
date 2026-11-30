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
