"""Envoi des push : livraison, nettoyage des abonnements expirés, déclencheurs (annonces, cloche, admins)."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException

import push_jobs
import push_sender


def run(coro):
    return asyncio.run(coro)


SUBS = [
    {"id": 1, "endpoint": "https://fcm.googleapis.com/a", "p256dh": "k1", "auth": "a1"},
    {"id": 2, "endpoint": "https://updates.push.services.mozilla.com/b", "p256dh": "k2", "auth": "a2"},
]


@pytest.fixture
def sender(fake_db, monkeypatch):
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "secret-private")
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "pub")
    sent = []

    def fake_webpush(subscription_info, data, **kw):
        sent.append((subscription_info["endpoint"], json.loads(data), kw))

    monkeypatch.setattr(push_sender, "_webpush", fake_webpush)
    fake_db.on("from push_subscriptions", SUBS)
    return SimpleNamespace(sent=sent, db=fake_db, monkeypatch=monkeypatch)


# ── send_to_user ─────────────────────────────────────────────────────────────

def test_envoie_a_chaque_appareil_et_compte_les_livraisons(sender):
    n = run(push_sender.send_to_user(100, {"title": "T", "body": "B", "url": "/jouer"}))
    assert n == 2
    assert [s[0] for s in sender.sent] == [s["endpoint"] for s in SUBS]
    assert sender.sent[0][2]["vapid_private_key"] == "secret-private"


def test_la_charge_utile_est_limitee_a_titre_texte_et_lien_du_site(sender):
    run(push_sender.send_to_user(100, {"title": "T" * 500, "body": "B" * 500, "url": "https://evil.example/x",
                                       "secret": "ne-doit-pas-partir"}))
    payload = sender.sent[0][1]
    assert set(payload) == {"title", "body", "url"}
    assert len(payload["title"]) <= 100 and len(payload["body"]) <= 200
    assert payload["url"] == "/"


def test_lien_relatif_du_site_conserve(sender):
    run(push_sender.send_to_user(100, {"title": "T", "body": "B", "url": "/jouer#7"}))
    assert sender.sent[0][1]["url"] == "/jouer#7"


def test_abonnement_expire_410_supprime_et_les_autres_recoivent(sender):
    def flaky(subscription_info, data, **kw):
        if subscription_info["endpoint"].endswith("/a"):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))
        sender.sent.append(subscription_info["endpoint"])

    sender.monkeypatch.setattr(push_sender, "_webpush", flaky)
    n = run(push_sender.send_to_user(100, {"title": "T", "body": "B", "url": "/"}))
    assert n == 1
    assert sender.sent == [SUBS[1]["endpoint"]]
    deleted = [c for c in sender.db.calls if "delete from push_subscriptions" in c[1].lower()]
    assert deleted and deleted[0][2] == (1,)


def test_404_supprime_aussi_mais_une_erreur_reseau_conserve(sender):
    def mixed(subscription_info, data, **kw):
        if subscription_info["endpoint"].endswith("/a"):
            raise WebPushException("absent", response=SimpleNamespace(status_code=404))
        raise ConnectionError("réseau")

    sender.monkeypatch.setattr(push_sender, "_webpush", mixed)
    n = run(push_sender.send_to_user(100, {"title": "T", "body": "B", "url": "/"}))
    assert n == 0
    ids = [c[2][0] for c in sender.db.calls if "delete from push_subscriptions" in c[1].lower()]
    assert ids == [1]                       # seul l'abonnement 404 part ; l'erreur réseau est temporaire


def test_sans_cle_privee_rien_n_est_envoye(sender):
    sender.monkeypatch.delenv("VAPID_PRIVATE_KEY")
    assert run(push_sender.send_to_user(100, {"title": "T", "body": "B", "url": "/"})) == 0
    assert sender.sent == []


# ── Déclencheurs ─────────────────────────────────────────────────────────────

@pytest.fixture
def jobs(fake_db, monkeypatch):
    calls = []

    async def fake_send(user_id, payload):
        calls.append((user_id, payload))
        return 1

    monkeypatch.setattr(push_jobs, "send_to_user", fake_send)
    return SimpleNamespace(calls=calls, db=fake_db)


POST = {"id": 7, "game_key": "dbd", "user_id": 100, "username": "Chipolata", "slots": 2,
        "starts_at": "2026-12-01T20:30:00+00:00"}


def test_annonce_prevenue_les_abonnes_du_jeu_hors_auteur(jobs):
    jobs.db.on("from site_games", {"name": "Dead by Daylight"})
    jobs.db.on("from push_preferences", [{"user_id": 1}, {"user_id": 2}])
    run(push_jobs.notify_lfg(POST))
    assert [c[0] for c in jobs.calls] == [1, 2]
    sql, args = next((c[1], c[2]) for c in jobs.db.calls if "from push_preferences" in c[1].lower())
    assert "= ANY(p.lfg_games)" in sql and "p.lfg" in sql and "p.user_id <> $2" in sql
    assert args == ("dbd", 100)
    payload = jobs.calls[0][1]
    assert set(payload) == {"title", "body", "url"} and payload["url"] == "/jouer"
    assert "Dead by Daylight" in payload["title"] and "Chipolata" in payload["body"]


def test_annonce_sans_abonne_n_envoie_rien(jobs):
    jobs.db.on("from site_games", {"name": "Dead by Daylight"})
    jobs.db.on("from push_preferences", [])
    run(push_jobs.notify_lfg(POST))
    assert jobs.calls == []


def test_cloche_premier_passage_fixe_le_curseur_sans_rien_envoyer(jobs):
    jobs.db.on("from push_state", None)
    jobs.db.on("max(id) from user_notifications", 55)
    assert run(push_jobs.poll_bell_once()) == 0
    assert jobs.calls == []
    upsert = next(c for c in jobs.db.calls if "insert into push_state" in c[1].lower())
    assert upsert[2] == ("bell", 55)


def test_cloche_n_envoie_que_les_nouvelles_aux_membres_qui_l_ont_choisie(jobs):
    jobs.db.on("from push_state", 55)
    jobs.db.on("from user_notifications n", [
        {"id": 56, "user_id": 1, "title": "Niveau 12", "description": "Bravo"},
        {"id": 57, "user_id": 2, "title": "Succès", "description": None},
    ])
    assert run(push_jobs.poll_bell_once()) == 2
    assert [c[0] for c in jobs.calls] == [1, 2]
    sql, args = next((c[1], c[2]) for c in jobs.db.calls if "from user_notifications n" in c[1].lower())
    assert "p.bell" in sql and args[0] == 55
    cursor = [c for c in jobs.db.calls if "insert into push_state" in c[1].lower()]
    assert cursor[-1][2] == ("bell", 57)


def test_cloche_curseur_avance_meme_si_personne_n_est_abonne(jobs):
    jobs.db.on("from push_state", 55)
    jobs.db.on("from user_notifications n", [])
    jobs.db.on("max(id) from user_notifications", 60)
    assert run(push_jobs.poll_bell_once()) == 0
    cursor = [c for c in jobs.db.calls if "insert into push_state" in c[1].lower()]
    assert cursor[-1][2] == ("bell", 60)


def test_alertes_admin_seulement_aux_admins_abonnes_aux_alertes(jobs):
    jobs.db.on("from push_preferences", [{"user_id": 1}])
    run(push_jobs.notify_admins("Hermes", "Le bot ne répond plus"))
    sql = next(c[1] for c in jobs.db.calls if "from push_preferences" in c[1].lower())
    assert "p.alerts" in sql and '"isAdmin"' in sql
    assert jobs.calls[0][0] == 1 and jobs.calls[0][1]["body"] == "Le bot ne répond plus"


def test_un_echec_d_envoi_ne_fait_jamais_echouer_le_declencheur(jobs, monkeypatch):
    async def boom(user_id, payload):
        raise RuntimeError("push indisponible")

    monkeypatch.setattr(push_jobs, "send_to_user", boom)
    jobs.db.on("from site_games", {"name": "DBD"})
    jobs.db.on("from push_preferences", [{"user_id": 1}])
    run(push_jobs.notify_lfg(POST))        # ne lève pas


def test_cloche_une_reponse_de_ticket_ouvre_le_ticket(jobs):
    jobs.db.on("from push_state", 55)
    jobs.db.on("from user_notifications n", [
        {"id": 56, "user_id": 1, "title": "Réponse sur ton ticket #0023", "description": "Salut",
         "type": "ticket_reply", "related_id": 23},
        {"id": 57, "user_id": 2, "title": "Succès", "description": None, "type": "achievement", "related_id": None},
    ])
    run(push_jobs.poll_bell_once())
    assert jobs.calls[0][1]["url"] == "/tickets/23"
    assert jobs.calls[1][1]["url"] == "/profil"
