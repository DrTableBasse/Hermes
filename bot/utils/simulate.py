"""« Simuler » : ce qui se passerait pour un membre, sans rien modifier.

Les vraies règles tournent dans ``db_manager.sandbox()`` (transaction toujours annulée) et rien n'est demandé à
Discord hors lecture. Un refus simulé est un résultat, jamais une erreur.
"""
from __future__ import annotations

from datetime import datetime, timezone

import discord

from utils import ads, suggestions, automod_store, checks, command_permissions, community_events as ce, \
    community_events_flow as flow, shop, ticket_types, voice_rooms
from utils.command_manager import CommandStatusManager, toggleable_names
from utils.database import db_manager, quest_manager
from utils.tenure import PARIS

REFUSALS = {
    "funds": "Refusé : pas assez de WafiPièces.",
    "owned": "Refusé : ce membre a déjà cet article.",
    "unavailable": "Refusé : article indisponible.",
    "role_unavailable": "Refusé : ce rôle ne peut pas être vendu.",
    "banned": "Refusé : ce membre ne peut pas louer de salon.",
    "full": "Refusé : le nombre maximum de salons loués est atteint.",
    "muted": "Refusé : ce membre est muté.",
    "no_category": "Refusé : la catégorie des salons loués n'est pas réglée.",
}


def _is_id(target: str) -> bool:
    """Identifiant SERIAL écrit en chiffres ordinaires (``isdigit`` seul accepte « ² »)."""
    return target.isascii() and target.isdigit() and int(target) < 2**31


def _line(ok: bool | None, text: str) -> dict:
    return {"ok": ok, "text": text}


def _result(allowed: bool, *lines: dict) -> dict:
    return {"allowed": allowed, "lines": list(lines)}


def _refused(status: str, *lines: dict) -> dict:
    return _result(False, *lines, _line(False, REFUSALS.get(status, f"Refusé ({status}).")))


async def _purchase(bot, guild, member, target: str) -> dict:
    item = await db_manager.fetchrow("SELECT * FROM shop_items WHERE id = $1", int(target)) \
        if _is_id(target) else None
    if item is None:
        return _result(False, _line(False, "Cet article n'existe plus."))
    if not item["enabled"]:
        return _result(False, _line(False, "Article désactivé : il n'apparaît pas dans la boutique."))
    lines = []
    if item["kind"] == "role":
        problem = await shop.role_problem(guild, item["role_id"])
        lines.append(_line(False, problem) if problem else _line(True, "Hermes peut donner ce rôle."))
    async with db_manager.sandbox():
        if item["kind"] == "voice_room":
            if await voice_rooms.is_muted(member):
                return _refused("muted", *lines)
            category = await voice_rooms._category(guild)
            if category is None:
                return _refused("no_category", *lines)
            # Même ordre de verrous que la vraie location (voice_rent, puis portefeuille) : pas d'interblocage.
            await db_manager.fetchval("SELECT pg_advisory_xact_lock(hashtext('voice_rent'))")
        else:
            refusal, _ = await shop.check_role(guild, member, item)
            if refusal:
                return _refused(refusal, *lines)
        infinite = await shop.mark_infinite(member)
        balance = await shop.balance(member.id)
        if item["kind"] == "voice_room":
            row = await db_manager.fetchrow("SELECT * FROM voice_rent($1, $2, $3)", member.id, item["id"], 1)
        else:
            row = await db_manager.fetchrow("SELECT * FROM wafi_buy($1, $2)", member.id, item["id"])
    lines.append(_line(None, "Solde infini : l'achat serait gratuit." if infinite
                       else f"Solde actuel : {balance}, prix : {item['price']}."))
    if row["status"] not in ("bought", "rented"):
        return _refused(row["status"], *lines)
    # La base accepte ; reste ce que Discord refuserait au moment de livrer (le vrai achat rembourse alors).
    if item["kind"] == "role" and not guild.me.guild_permissions.manage_roles:
        return _result(False, *lines, _line(False, "Hermes n'a pas « Gérer les rôles » : l'achat échouerait "
                                                   "et serait remboursé."))
    if item["kind"] == "voice_room":
        have = category.permissions_for(guild.me)
        if not (have.manage_channels and have.manage_roles):
            return _result(False, *lines, _line(False, "Hermes ne peut pas créer de salon dans la catégorie des "
                                                       "locations : la location échouerait et serait remboursée."))
    after = "" if infinite else f" Il resterait {row['new_balance']}."
    return _result(True, *lines, _line(True, f"Achat accepté.{after}"))


async def _quest(bot, guild, member, target: str) -> dict:
    quest = await db_manager.fetchrow("SELECT * FROM weekly_quests WHERE id = $1", int(target)) \
        if _is_id(target) else None
    if quest is None:
        return _result(False, _line(False, "Cette quête n'existe plus."))
    if not quest["is_active"] or quest["week_end"] < datetime.now(PARIS).date():
        return _result(False, _line(False, "Cette quête n'est plus en cours."))
    if not await db_manager.fetchval("SELECT 1 FROM user_voice_data WHERE user_id = $1", member.id):
        return _result(False, _line(False, "Hermes ne connaît pas encore ce membre."))
    from cogs.gamification.xp import boosted_xp
    async with db_manager.sandbox():
        await db_manager.execute(
            "INSERT INTO user_quest_progress (user_id, quest_id, progress_value, completed, completed_at) "
            "VALUES ($1, $2, $3, TRUE, NOW()) ON CONFLICT (user_id, quest_id) "
            "DO UPDATE SET completed = TRUE", member.id, quest["id"], quest["target_value"])
        before = await shop.balance(member.id)
        xp = await quest_manager.claim_xp(member.id, quest["id"])
        coins = await shop.balance(member.id) - before
        gained = await boosted_xp(member.id, xp) if xp else 0
    if xp is None:
        return _result(False, _line(False, "Déjà récompensée : terminer cette quête ne paierait rien."))
    bonus = f" ({xp} avant bonus de série et boost)" if gained != xp else ""
    return _result(True, _line(True, f"XP versée : {gained}{bonus}."), _line(True, f"WafiPièces versées : {coins}."))


def find_command(bot, guild, name: str):
    """La commande désactivable de ce nom complet, globale ou du serveur."""
    for root in [*bot.tree.get_commands(), *bot.tree.get_commands(guild=discord.Object(id=guild.id))]:
        for command in [root, *getattr(root, "walk_commands", lambda: [])()]:
            if command.qualified_name == name and name in toggleable_names([root]):
                return command
    return None


async def _command(bot, guild, member, target: str) -> dict:
    command = find_command(bot, guild, target)
    if command is None:
        return _result(False, _line(False, "Commande inconnue."))
    await command_permissions.ensure_loaded()
    async with db_manager.sandbox():
        enabled = await CommandStatusManager.get(target, guild.id, use_cache=False)
    allowed = command_permissions.member_allowed(
        guild, member, command_permissions.command_key(command), command_permissions.is_admin_only(command))
    lines = [
        _line(enabled, "Commande activée." if enabled else "Commande désactivée pour tout le monde."),
        _line(allowed, "Les rôles de ce membre l'autorisent." if allowed
              else "Ses rôles ne l'autorisent pas (Commandes et Accès)."),
    ]
    needed = getattr(command.root_parent or command, "default_permissions", None)
    if needed is not None and not member.guild_permissions.is_superset(needed):
        lines.append(_line(None, "Par défaut, Discord la masque à ce membre (permissions du serveur)."))
    lines.append(_line(None, "Les conditions propres à la commande (salon, délai, solde…) ne sont pas simulées."))
    return _result(enabled and allowed, *lines)


async def _ticket(bot, guild, member, target: str) -> dict:
    ticket_type = await ticket_types.get_type(int(target)) if _is_id(target) else None
    if ticket_type is None:
        return _result(False, _line(False, "Ce type de ticket n'existe plus."))
    if not ticket_type.enabled:
        return _result(False, _line(False, "Type désactivé : il n'apparaît pas dans le panneau."))
    lines = []
    if await ticket_types.has_open_panel_ticket(guild.id, member.id):
        return _result(False, _line(False, "Ce membre a déjà un ticket de panneau ouvert : il doit le fermer d'abord."))
    lines.append(_line(True, "Aucun ticket de panneau ouvert pour ce membre."))
    problems = (await checks._channel_setting(guild, "ticket_category"))["problems"]
    for problem in problems:
        lines.append(_line(False, problem))
    if not problems:
        lines.append(_line(True, "Hermes peut créer le salon dans la catégorie des tickets."))
    return _result(not problems, *lines)


async def _event(bot, guild, member, target: str) -> dict:
    date, _, hour = target.strip().partition(" ")
    now = datetime.now(timezone.utc)
    starts_at = ce.parse_when(date, hour, now)
    if starts_at is None:
        return _result(False, _line(False, "Date illisible : écris « JJ/MM/AAAA HH:MM » (heure de Paris)."))
    config, announce, category = await flow._settings(guild)
    lines = [_line(None, f"Début : {ce.paris_text(starts_at)}.")]
    if announce is None or category is None:
        return _result(False, *lines, _line(False, flow.NOT_CONFIGURED))
    if member.bot:
        return _result(False, *lines, _line(False, "Un bot ne crée pas d'événement."))
    staff = await ce.has_events_right(member)
    if not staff and await flow.is_muted(member):
        return _result(False, *lines, _line(False, "Ce membre est muté : il ne peut pas créer d'événement."))
    problem = ce.validate(title="x", description="", starts_at=starts_at, minutes=ce.MIN_MINUTES, capacity=None,
                          now=now, max_minutes=config["max_minutes"])
    if problem:
        return _result(False, *lines, _line(False, problem))
    if staff:
        return _result(True, *lines, _line(True, "Staff : aucune limite ni filtre."))
    problem = await flow._quota_problem(config, member.id, starts_at)
    if problem:
        return _result(False, *lines, _line(False, problem))
    return _result(True, *lines, _line(True, "Dans les limites : il pourrait créer cet événement."),
                   _line(None, "Le titre et la description sont filtrés (liens, mots bloqués) à la création."))


async def _automod(bot, guild, member, target: str) -> dict:
    cfg = await automod_store.load_config(guild.id)
    strikes = await automod_store.count_strikes(guild.id, member.id, cfg.strike_window_days)
    case = await automod_store.get_open_case(guild.id, member.id)
    muted = any(r.id == cfg.mute_role_id for r in member.roles)
    lines = [_line(None, f"Infractions sur {cfg.strike_window_days} jours : {strikes} sur {cfg.strike_threshold}."),
             _line(not muted, "Ce membre est muté par l'automod." if muted else "Ce membre n'est pas muté."),
             _line(not case, "Un cas est ouvert : le staff doit trancher."
                   if case else "Aucun cas ouvert.")]
    exempt = [r for r in member.roles if r.id in cfg.exempt_role_ids]
    if not cfg.enabled:
        lines.append(_line(None, "L'automod est désactivé : plus rien n'est compté."))
    elif exempt:
        lines.append(_line(None, "Ce membre a un rôle exempté : l'automod ne le sanctionne pas."))
    elif strikes + 1 >= cfg.strike_threshold:
        lines.append(_line(None, "Une infraction de plus le muterait et ouvrirait un cas."))
    return _result(not muted and not case, *lines)


_AD_REFUSALS = {
    "invalid": "Texte refusé : 10 à 500 caractères, sans adresse masquée ni invitation Discord.",
    "blocked": "Texte refusé : il contient un mot bloqué par l'automod.",
    "closed": "Les publicités sont fermées : le salon de publication n'est pas réglé ou a disparu.",
    "pending": "Ce membre a déjà une demande en attente.",
    "cooldown": "Ce membre a été publié il y a moins de 14 jours.",
    "funds": "Solde insuffisant.",
}


async def _ad(bot, guild, member, target: str) -> dict:
    text = target.strip()
    refused = await ads.refusal(guild, text, None)
    if refused:
        return _result(False, _line(False, _AD_REFUSALS[refused]))
    async with db_manager.sandbox():
        infinite = await shop.mark_infinite(member)
        balance = await shop.balance(member.id)
        row = await db_manager.fetchrow("SELECT * FROM ad_submit($1, $2, $3, $4)", member.id, text, None, ads.PRICE)
    lines = [_line(None, "Solde infini : le dépôt serait gratuit." if infinite
                   else f"Solde actuel : {balance}, prix : {ads.PRICE}.")]
    if row["status"] != "ok":
        return _result(False, *lines, _line(False, _AD_REFUSALS[row["status"]]))
    problem = ads.channel_problem(guild, (await ads.config())["channel_id"])
    if problem:
        lines.append(_line(None, f"La publication échouerait ensuite : {problem}"))
    after = "" if infinite else f" Il resterait {row['new_balance']}."
    return _result(True, *lines, _line(True, f"Demande acceptée : un ticket s'ouvrirait pour le staff.{after}"))


async def _suggestion(bot, guild, member, target: str) -> dict:
    refused = await suggestions.refusal(guild, member, target.strip())
    if refused:
        # Les messages de la commande tutoient le membre : ici c'est le staff qui lit.
        return _result(False, _line(False, f"Il lirait : « {refused['error']} »"))
    used = await suggestions.recent_count(member.id)
    lines = [_line(None, f"{used} suggestion(s) sur {suggestions.DAILY_LIMIT} ces dernières 24 h.")]
    channel = guild.get_channel(suggestions.settings.get_int("suggestion_channel"))
    have = channel.permissions_for(guild.me)
    if not (have.view_channel and have.send_messages and have.embed_links):
        return _result(False, *lines, _line(False, "Discord refuserait la publication : il me manque des droits "
                                                   "dans le salon des suggestions."))
    return _result(True, *lines, _line(True, "La suggestion serait publiée."))


KINDS = {"purchase": _purchase, "quest": _quest, "command": _command, "ticket": _ticket, "event": _event,
         "automod": _automod, "ad": _ad, "suggestion": _suggestion}


async def run(bot, guild, kind: str, member_id: int, target: str) -> dict | None:
    """``{"allowed": bool, "lines": [{"ok": bool|None, "text": str}]}`` ; ``None`` pour un genre inconnu."""
    simulation = KINDS.get(kind)
    if simulation is None:
        return None
    member = guild.get_member(member_id)
    if member is None:
        return _result(False, _line(False, "Ce membre n'est pas sur le serveur."))
    return await simulation(bot, guild, member, target)
