"""Synchronisation des membres au démarrage (table user_voice_data)."""


async def sync_members(guild, voice_manager) -> int:
    """Marque les absents puis resynchronise les membres présents ; renvoie leur nombre.

    La date de départ (`left_at`, purge RGPD) n'est posée qu'une fois la synchronisation
    complète et réussie : si elle échoue en route, des présents resteraient marqués absents
    et recevraient une fausse date de départ. L'exception remonte alors à l'appelant.
    """
    await guild.chunk(cache=True)
    await voice_manager.db.execute("UPDATE user_voice_data SET is_member = FALSE")
    synced = 0
    for member in guild.members:
        if not member.bot:
            avatar = str(member.avatar.url) if member.avatar else None
            nick = member.nick if member.nick != member.name else None
            await voice_manager.sync_member(member.id, member.name, nick, avatar)
            synced += 1
    await voice_manager.db.execute(
        "UPDATE user_voice_data SET left_at = COALESCE(last_seen, updated_at, NOW()) "
        "WHERE is_member = FALSE AND left_at IS NULL"
    )
    return synced
