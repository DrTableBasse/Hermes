"""Règles pures de l'automod : mots, mentions, invitations, spam, raid."""
import dataclasses
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.moderation.automod_rules import (  # noqa: E402
    AutomodConfig, RaidTracker, SpamTracker, check_message, invite_codes,
)


def cfg(**kw) -> AutomodConfig:
    return dataclasses.replace(AutomodConfig.default(), **kw)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_defaults_match_spec():
    c = AutomodConfig.default()
    assert (c.strike_threshold, c.strike_window_days) == (5, 7)
    assert (c.spam_threshold, c.spam_window_seconds, c.max_mentions) == (6, 2, 10)
    assert (c.raid_threshold, c.raid_window_seconds, c.raid_account_age_days) == (8, 60, 7)
    assert c.reminder_hours == 24
    assert c.mute_role_id == 777129457227923456


def test_from_row_none_gives_defaults_and_row_overrides():
    assert AutomodConfig.from_row(None) == AutomodConfig.default()
    c = AutomodConfig.from_row({"strike_threshold": 3, "blocked_words": ["a", "b"], "exempt_role_ids": [1]})
    assert c.strike_threshold == 3
    assert c.blocked_words == ("a", "b")
    assert c.exempt_role_ids == (1,)


def test_blocked_word_whole_word_only():
    c = cfg(blocked_words=("ass",))
    assert check_message(c, "la classe est finie", 0) is None
    v = check_message(c, "espèce d'ass !", 0)
    assert v is not None and v.rule == "mot"


def test_blocked_word_ignores_case_and_accents():
    c = cfg(blocked_words=("ecole",))
    assert check_message(c, "Je déteste l'ÉCOLE", 0).rule == "mot"


def test_mentions_over_limit():
    c = cfg()
    assert check_message(c, "salut", 10) is None
    assert check_message(c, "salut", 11).rule == "mentions"


def test_invite_external_flagged_whitelist_ok():
    c = cfg(invite_whitelist=("saucisse",))
    assert check_message(c, "viens https://discord.gg/abc123", 0).rule == "invitation"
    assert check_message(c, "viens https://discord.gg/saucisse", 0) is None
    assert invite_codes("discord.com/invite/XyZ et discordapp.com/invite/Q") == ["XyZ", "Q"]


def test_disabled_detection_skipped():
    c = cfg(blocked_words=("bad",), words_enabled=False, mentions_enabled=False, invites_enabled=False)
    assert check_message(c, "bad discord.gg/x", 99) is None
    assert check_message(cfg(blocked_words=("bad",), enabled=False), "bad", 0) is None


def test_spam_six_in_two_seconds():
    clock = Clock()
    t = SpamTracker(clock)
    c = cfg()
    assert [t.hit(1, c) for _ in range(5)] == [False] * 5
    assert t.hit(1, c) is True


def test_spam_spread_out_is_fine():
    clock = Clock()
    t = SpamTracker(clock)
    c = cfg()
    for _ in range(6):
        assert t.hit(1, c) is False
        clock.t += 3


def test_spam_disabled_never_flags_and_users_are_independent():
    t = SpamTracker(Clock())
    assert all(not t.hit(1, cfg(spam_enabled=False)) for _ in range(10))
    c = cfg()
    for _ in range(5):
        t.hit(2, c)
    assert t.hit(3, c) is False


def test_raid_fires_once_per_window():
    clock = Clock()
    r = RaidTracker(clock)
    c = cfg()
    results = [r.record(1.0, c) for _ in range(8)]
    assert results == [False] * 7 + [True]
    assert r.record(1.0, c) is False
    clock.t += 61
    assert [r.record(1.0, c) for _ in range(8)][-1] is True


def test_raid_old_accounts_ignored():
    r = RaidTracker(Clock())
    c = cfg()
    assert not any(r.record(400.0, c) for _ in range(20))


def test_audit_excluded_categories_default_empty_and_read_from_row():
    assert AutomodConfig.default().audit_excluded_category_ids == ()
    c = AutomodConfig.from_row({"audit_excluded_category_ids": [900, 800]})
    assert c.audit_excluded_category_ids == (900, 800)


def test_zero_width_characters_do_not_hide_a_blocked_word():
    c = cfg(blocked_words=("merde",))
    assert check_message(c, "mer​de", 0).rule == "mot"
    assert check_message(c, "m­eSrde".replace("S", ""), 0).rule == "mot"  # trait d'union conditionnel
