"""Calculs d'ancienneté : années pleines au jour de Paris, paliers, libellés."""
from datetime import UTC, date, datetime

from utils.tenure import (
    MILESTONES,
    full_years,
    member_since_text,
    paris_today,
    reached_milestones,
    tenure_label,
)


def test_milestones_are_fixed():
    assert MILESTONES == (1, 2, 3, 5, 10)


def test_full_years_counts_only_completed_years():
    joined = datetime(2022, 3, 12, 10, tzinfo=UTC)
    assert full_years(joined, date(2024, 3, 11)) == 1
    assert full_years(joined, date(2024, 3, 12)) == 2


def test_full_years_uses_the_paris_day_of_the_join():
    # 2022-03-11 23:30 UTC = 2022-03-12 00:30 à Paris : l'ancienneté part du 12.
    joined = datetime(2022, 3, 11, 23, 30, tzinfo=UTC)
    assert full_years(joined, date(2023, 3, 11)) == 0
    assert full_years(joined, date(2023, 3, 12)) == 1


def test_full_years_leap_day_anniversary_falls_on_march_first():
    joined = datetime(2020, 2, 29, 12, tzinfo=UTC)
    assert full_years(joined, date(2021, 2, 28)) == 0
    assert full_years(joined, date(2021, 3, 1)) == 1


def test_full_years_is_never_negative():
    assert full_years(datetime(2030, 1, 1, tzinfo=UTC), date(2026, 1, 1)) == 0


def test_reached_milestones():
    assert reached_milestones(0) == []
    assert reached_milestones(4) == [1, 2, 3]
    assert reached_milestones(9) == [1, 2, 3, 5]
    assert reached_milestones(10) == [1, 2, 3, 5, 10]


def test_tenure_label():
    assert tenure_label(0) == "moins d'un an"
    assert tenure_label(1) == "1 an"
    assert tenure_label(2) == "2 ans"


def test_member_since_text():
    joined = datetime(2022, 3, 12, 10, tzinfo=UTC)
    assert member_since_text(joined, date(2024, 6, 1)) == "Membre depuis le 12/03/2022 (2 ans)"


def test_paris_today_is_a_date():
    today = paris_today()
    assert isinstance(today, date)
    assert not isinstance(today, datetime)
