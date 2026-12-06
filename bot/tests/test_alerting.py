"""Logique d'alerte partagée avec web-api (module pur, copié à l'identique)."""
from pathlib import Path

from utils.core.alerting import DownTracker, RateWindow, Transition


def test_deux_echecs_ne_declenchent_rien():
    t = DownTracker(threshold=3)
    assert [t.record(False, 0), t.record(False, 60)] == [Transition.NONE, Transition.NONE]


def test_troisieme_echec_declenche_la_panne_une_seule_fois():
    t = DownTracker(threshold=3)
    out = [t.record(False, s) for s in (0, 60, 120, 180, 240)]
    assert out == [Transition.NONE, Transition.NONE, Transition.DOWN, Transition.NONE, Transition.NONE]


def test_un_succes_intercale_remet_le_compteur_a_zero():
    t = DownTracker(threshold=3)
    out = [t.record(ok, s) for ok, s in ((False, 0), (False, 60), (True, 120), (False, 180), (False, 240))]
    assert Transition.DOWN not in out


def test_panne_continue_renotifie_apres_30_minutes():
    t = DownTracker(threshold=3, renotify_s=1800)
    for s in (0, 60, 120):
        t.record(False, s)
    assert t.record(False, 120 + 1799) == Transition.NONE
    assert t.record(False, 120 + 1800) == Transition.STILL_DOWN
    assert t.record(False, 120 + 1801) == Transition.NONE


def test_retablissement_signale_une_seule_fois():
    t = DownTracker(threshold=3)
    for s in (0, 60, 120):
        t.record(False, s)
    assert t.record(True, 180) == Transition.RECOVERED
    assert t.record(True, 240) == Transition.NONE


def test_succes_sans_panne_ne_dit_rien():
    assert DownTracker().record(True, 0) == Transition.NONE


def test_fenetre_d_erreurs_alerte_a_la_dixieme_puis_se_tait():
    w = RateWindow(limit=10, window_s=300, renotify_s=1800)
    out = [w.hit(i) for i in range(12)]
    assert out == [False] * 9 + [True, False, False]


def test_fenetre_d_erreurs_ignore_les_evenements_trop_vieux():
    w = RateWindow(limit=10, window_s=300)
    out = [w.hit(i * 100) for i in range(12)]   # un événement toutes les 100 s : jamais 10 dans 300 s
    assert True not in out


def test_fenetre_d_erreurs_realerte_apres_30_minutes_si_ca_continue():
    w = RateWindow(limit=10, window_s=300, renotify_s=1800)
    for i in range(10):
        w.hit(i)
    assert any(w.hit(1800 + i) for i in range(10))


def test_copie_identique_dans_web_api():
    bot = Path(__file__).resolve().parents[1] / "utils" / "core" / "alerting.py"
    api = Path(__file__).resolve().parents[2] / "web-api" / "alerting.py"
    assert bot.read_text(encoding="utf-8") == api.read_text(encoding="utf-8")
