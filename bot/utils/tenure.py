"""Ancienneté des membres : années pleines comptées au jour de Paris.

Fonctions pures (pas d'I/O) : la base et Discord sont gérés ailleurs.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")

# Paliers d'années pleines annoncés aux membres.
MILESTONES: tuple[int, ...] = (1, 2, 3, 5, 10)


def paris_today() -> date:
    """Date du jour à Paris."""
    return datetime.now(PARIS).date()


def _anniversary(join_day: date, year: int) -> date:
    """Anniversaire de l'arrivée dans `year`. Le 29 février tombe le 1er mars les années non bissextiles."""
    try:
        return join_day.replace(year=year)
    except ValueError:
        return date(year, 3, 1)


def full_years(joined_at: datetime, today: date) -> int:
    """Années pleines entre la date de Paris de `joined_at` et `today` (jamais négatif)."""
    join_day = joined_at.astimezone(PARIS).date()
    years = today.year - join_day.year
    if today < _anniversary(join_day, today.year):
        years -= 1
    return max(0, years)


def reached_milestones(years: int) -> list[int]:
    """Paliers de MILESTONES atteints, du plus petit au plus grand."""
    return [m for m in MILESTONES if m <= years]


def tenure_label(years: int) -> str:
    """Libellé court de l'ancienneté."""
    if years < 1:
        return "moins d'un an"
    if years == 1:
        return "1 an"
    return f"{years} ans"


def member_since_text(joined_at: datetime, today: date) -> str:
    """« Membre depuis le 12/03/2022 (2 ans) »."""
    join_day = joined_at.astimezone(PARIS).date()
    years = full_years(joined_at, today)
    return f"Membre depuis le {join_day:%d/%m/%Y} ({tenure_label(years)})"
