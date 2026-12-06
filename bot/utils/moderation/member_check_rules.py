"""Critères de la vérification des nouveaux (fonction pure)."""
from __future__ import annotations

from datetime import datetime


def assess(created_at: datetime, now: datetime, *, default_avatar: bool, is_bot: bool,
           max_age_days: int) -> list[str]:
    """Raisons de signaler un compte ; liste vide = pas suspect.

    Seul l'âge du compte rend suspect ; l'avatar par défaut s'ajoute comme indice, jamais seul.
    """
    if is_bot:
        return []
    age = now - created_at
    if age.days >= max_age_days:
        return []
    reasons = [f"compte créé il y a {age.days} jour(s)" if age.days else "compte créé aujourd'hui"]
    if default_avatar:
        reasons.append("avatar par défaut")
    return reasons
