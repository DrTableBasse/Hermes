"""Module alert_format : nettoyage des secrets, logs joints, embed et ping.

Copié à l'identique dans ``web-api/alert_format.py`` (le premier test le vérifie).
"""
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from utils import alert_format as af

PING = "279205522970902528"
NOW = datetime(2026, 12, 2, 1, 7, tzinfo=timezone.utc)


def test_les_copies_sont_identiques():
    bot = Path(__file__).resolve().parents[1] / "utils" / "alert_format.py"
    api = Path(__file__).resolve().parents[2] / "web-api" / "alert_format.py"
    assert bot.read_text(encoding="utf-8") == api.read_text(encoding="utf-8")


# --- Nettoyage -------------------------------------------------------------------------

@pytest.mark.parametrize("canari, ligne", [
    ("AbCdEf-ghIJ_klMN0pqrstuvwx", "POST https://discord.com/api/webhooks/123456789012345678/AbCdEf-ghIJ_klMN0pqrstuvwx échoué"),
    ("GabcDe.abcdefghijklmnopqrstuvwxyz1", "login avec MTIzNDU2Nzg5MDEy" "MzQ1Njc4.GabcDe.abcdefghijklmnopqrstuvwxyz1 refusé"),
    ("abc.def.ghi", "Authorization: Bearer abc.def.ghi"),
    ("zzz", "Set-Cookie: sid=zzz; Path=/"),
    ("S3cr3t", "connexion postgresql://hermes:S3cr3t!@db:5432/x refusée"),
    ("hunter2", "password=hunter2"),
    ("abc123xyz", '{"token": "abc123xyz"}'),
    ("foo-bar-baz", "PGPASSWORD=foo-bar-baz"),
    ("s3ss10n", "session: s3ss10n"),
    ("jean.dupont@gmail.com", "compte jean.dupont@gmail.com introuvable"),
    ("203.0.113.7", "429 pour 203.0.113.7"),
    ("2001:db8:85a3:8d3:1319:8a2e:370:7348", "client 2001:db8:85a3:8d3:1319:8a2e:370:7348 bloqué"),
])
def test_les_canaris_ne_ressortent_pas(canari, ligne):
    sortie = af.redact(ligne, env={})
    assert canari not in sortie, sortie
    assert sortie.strip() != ""


def test_le_sens_de_la_ligne_est_conserve():
    assert "db:5432/x" in af.redact("connexion postgresql://hermes:S3cr3t!@db:5432/x refusée", env={})
    assert "429 pour" in af.redact("429 pour 203.0.113.7", env={})


def test_ip_privees_et_horodatages_conserves():
    for texte in ("10.0.0.5", "172.19.0.4", "192.168.1.2", "127.0.0.1", "12:34:56", "2026-12-02 02:16:29"):
        assert af.redact(f"vu {texte} ok", env={}) == f"vu {texte} ok"


def test_snowflake_conserve():
    assert PING in af.redact(f"membre {PING} sanctionné", env={})


def test_valeur_litterale_d_env_masquee_meme_sans_motif():
    secret = "zx9/unique-valeur"
    env = {"BETTER_AUTH_SECRET": secret}
    for forme in (secret, quote(secret, safe="")):
        sortie = af.redact(f"echec avec {forme} dans la trace", env=env)
        assert "unique-valeur" not in sortie and "unique%2Dvaleur" not in sortie, sortie


def test_valeur_trop_courte_ignoree():
    assert af.redact("ok abc ok", env={"BOT_API_TOKEN": "abc"}) == "ok abc ok"


def test_secret_a_cheval_sur_la_limite_de_ligne(tmp_path):
    f = tmp_path / "bot.log"
    f.write_text("x" * 1990 + " token=SECRETCOUPE1234\nfin\n", encoding="utf-8")
    sortie = af.prepare_logs([str(f)], env={})
    assert "SECRET" not in sortie and "1234" not in sortie
    assert "fin" in sortie


def test_read_tail_jette_la_ligne_partielle(tmp_path):
    f = tmp_path / "x.log"
    f.write_text("x" * 300 + " password=ABCDEFGHIJKLMNOP\nfin ok\n", encoding="utf-8")
    sortie = af.read_tail(str(f), max_bytes=len("MNOP\nfin ok\n"))
    assert "MNOP" not in sortie and "fin ok" in sortie


def test_read_tail_fichier_absent(tmp_path):
    assert af.read_tail(str(tmp_path / "absent.log")) == ""


def test_tail_lines_respecte_les_plafonds():
    texte = "\n".join(f"ligne {i}" for i in range(1000))
    sortie = af.tail_lines(texte)
    lignes = sortie.splitlines()
    assert len(lignes) == 300 and lignes[-1] == "ligne 999" and lignes[0] == "ligne 700"
    long = af.tail_lines("y" * 5000)
    assert len(long.rstrip("\n")) <= 2000
    gros = af.tail_lines("\n".join("z" * 1000 for _ in range(1000)))
    assert len(gros.encode("utf-8")) <= 262144


def test_prepare_logs_nettoie_les_fichiers_et_les_nomme(tmp_path):
    a = tmp_path / "bot.log"
    a.write_text("ok\nDISCORD_TOKEN ressorti: tok-super-secret-123\n", encoding="utf-8")
    sortie = af.prepare_logs([str(a), str(tmp_path / "web-api.log")], env={"DISCORD_TOKEN": "tok-super-secret-123"})
    assert "===== bot.log =====" in sortie and "super-secret" not in sortie and "ok" in sortie


def test_prepare_logs_sans_fichier(tmp_path):
    assert af.prepare_logs([str(tmp_path / "rien.log")], env={}) == ""


def test_prepare_logs_ferme_en_cas_d_echec(tmp_path, monkeypatch):
    f = tmp_path / "bot.log"
    f.write_text("quelque chose\n", encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("panne du nettoyage")
    monkeypatch.setattr(af, "redact", boom)
    assert af.prepare_logs([str(f)], env={}) is None


# --- Embed, ping, nom de fichier ---------------------------------------------------------

def test_embed_respecte_les_limites_discord():
    e = af.build_embed("T", "d" * 10000, af.KIND_STYLE["bot_down"][0], [("n" * 400, "v" * 2000)] * 30, NOW)
    assert len(e["description"]) <= 4096 and len(e["fields"]) == 25
    assert len(e["fields"][0]["name"]) <= 256 and len(e["fields"][0]["value"]) <= 1024
    assert e["footer"] == {"text": "Hermes"} and e["timestamp"].startswith("2026-12-02T01:07")


def test_embed_valeur_vide_et_canari():
    e = af.build_embed("T", "d", 1, [("a", ""), ("b", "token=CANARI123456")], NOW)
    assert e["fields"][0]["value"] == "—"
    assert "CANARI123456" not in str(e)


def test_embed_logs_omis():
    e = af.build_embed("T", "d", 1, [], NOW, logs_omitted=True)
    assert any(f["name"] == "Logs" and "omis" in f["value"] for f in e["fields"])


def test_ping_selon_le_type():
    assert af.mention_for("bot_down", PING) == (f"<@{PING}>", {"parse": [], "users": [PING]})
    for kind in ("bot_recovered", "web_api_recovered", "backup_ok"):
        assert af.mention_for(kind, PING) == ("", {"parse": []})
    for kind in ("bot_down", "bot_still_down", "web_api_down", "web_api_still_down",
                 "crash", "crash_overflow", "backup_failed", "backup_stale"):
        assert af.mention_for(kind, PING)[0] == f"<@{PING}>"


@pytest.mark.parametrize("valeur", [None, "", "abc", "1; rm", f"{PING} 1"])
def test_ping_id_invalide(valeur):
    assert af.mention_for("bot_down", valeur) == ("", {"parse": []})


def test_aucune_mention_dans_les_logs_ni_la_description():
    assert "@everyone" in af.redact("alerte @everyone <@&123>", env={})
    _, allowed = af.mention_for("bot_down", PING)
    assert allowed["parse"] == [] and "roles" not in allowed and "everyone" not in allowed


def test_styles_complets():
    assert set(af.KIND_STYLE) == {"bot_down", "bot_still_down", "bot_recovered", "web_api_down",
                                  "web_api_still_down", "web_api_recovered", "journal", "rgpd_purge",
                                  "crash", "crash_repeat", "crash_overflow",
                                  "backup_failed", "backup_stale", "backup_ok"}


def test_log_filename():
    assert af.log_filename("bot", NOW) == "logs-bot-20261202-0207.txt"


# --- Logs fichier (volume partagé) ---------------------------------------------------------

import io
import logging
import subprocess
import sys
import time

UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture
def propre():
    """Retire les handlers posés par ``setup_file_logging`` et rétablit le niveau du logger racine."""
    root = logging.getLogger()
    niveau = root.level
    propagations = {n: logging.getLogger(n).propagate for n in UVICORN}
    yield
    for lg in [root] + [logging.getLogger(n) for n in UVICORN]:
        for h in list(lg.handlers):
            if (h.get_name() or "").startswith("alert-"):
                lg.removeHandler(h)
                h.close()
    root.setLevel(niveau)
    for n, p in propagations.items():
        logging.getLogger(n).propagate = p


def _contenu(dossier, nom):
    for h in logging.getLogger().handlers:
        h.flush()
    return (dossier / nom).read_text(encoding="utf-8")


def test_les_logs_vont_dans_le_fichier_du_service(tmp_path, propre):
    chemin = af.setup_file_logging("t", str(tmp_path))
    assert chemin == str(tmp_path / "t.log")
    logging.getLogger("t.x").info("bonjour le fichier")
    assert "bonjour le fichier" in _contenu(tmp_path, "t.log")


def test_idempotent(tmp_path, propre):
    af.setup_file_logging("t", str(tmp_path))
    af.setup_file_logging("t", str(tmp_path))
    logging.getLogger("t.x").warning("une seule fois")
    assert _contenu(tmp_path, "t.log").count("une seule fois") == 1


def test_les_loggers_uvicorn_sont_ecrits_et_les_sondes_de_sante_filtrees(tmp_path, propre):
    for n in UVICORN:
        logging.getLogger(n).propagate = False  # comme la configuration par défaut d'uvicorn
    af.setup_file_logging("t", str(tmp_path))
    logging.getLogger("uvicorn.error").error("erreur uvicorn")
    logging.getLogger("uvicorn.access").info('172.19.0.5:1 - "GET /health HTTP/1.1" 200')
    logging.getLogger("uvicorn.access").info('172.19.0.5:1 - "GET /api/proxy/x HTTP/1.1" 500')
    texte = _contenu(tmp_path, "t.log")
    assert "erreur uvicorn" in texte and "GET /api/proxy/x" in texte
    assert "GET /health" not in texte


def test_dossier_inscriptible_refuse_ne_leve_pas(tmp_path, propre):
    fichier = tmp_path / "fichier"
    fichier.write_text("x")
    assert af.setup_file_logging("t", str(fichier / "sous")) is None


def test_sans_dossier_configure_rien_n_est_cree(monkeypatch, propre):
    monkeypatch.delenv("LOG_DIR", raising=False)
    assert af.setup_file_logging("t") is None


def test_la_console_garde_les_avertissements(tmp_path):
    """Ajouter un handler au logger racine supprime la sortie par défaut de Python : on la remplace."""
    code = (
        "import sys, logging; sys.path.insert(0, sys.argv[1]); import alert_format as af;"
        "af.setup_file_logging('t', sys.argv[2]); logging.getLogger('a').warning('visible en console')"
    )
    utils = str(Path(af.__file__).resolve().parent)
    r = subprocess.run([sys.executable, "-c", code, utils, str(tmp_path)], capture_output=True, text=True)
    assert "visible en console" in r.stderr
    assert "visible en console" in (tmp_path / "t.log").read_text(encoding="utf-8")


def test_the_attached_log_file_announces_utf8_to_discord():
    # Sans marque, Discord annonce le fichier en ISO-8859-1 et l'aperçu affiche « rÃ©pondu ».
    from utils.alert_format import log_bytes

    data = log_bytes("pas répondu")
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig") == "pas répondu"


# --- Aucun secret dans les fichiers de logs --------------------------------------------------

FAUX_WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/faux_jeton-ABCdef0123456789"


def test_httpx_n_ecrit_pas_l_adresse_du_webhook(tmp_path, propre):
    """httpx journalise en INFO l'adresse complète de chaque requête, jeton compris."""
    import httpx

    af.setup_file_logging("t", str(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(204))) as client:
        client.post(FAUX_WEBHOOK, json={})
    logging.getLogger("t.x").info("temoin")
    texte = _contenu(tmp_path, "t.log")
    assert "temoin" in texte and "faux_jeton" not in texte


def test_un_secret_journalise_est_masque_dans_le_fichier_trace_comprise(tmp_path, propre, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "jeton-interne-factice")
    af.setup_file_logging("t", str(tmp_path))
    log = logging.getLogger("t.x")
    log.info("envoi vers %s", FAUX_WEBHOOK)
    try:
        raise RuntimeError("refus pour jeton-interne-factice")
    except RuntimeError:
        log.exception("echec")
    texte = _contenu(tmp_path, "t.log")
    assert "faux_jeton" not in texte and "jeton-interne-factice" not in texte
    assert "RuntimeError" in texte


def test_les_ip_restent_dans_le_fichier(tmp_path, propre):
    """Le fichier sert au diagnostic : seuls les secrets en sortent, le reste est nettoyé à l'envoi."""
    af.setup_file_logging("t", str(tmp_path))
    logging.getLogger("t.x").info("requete de 203.0.113.7")
    assert "203.0.113.7" in _contenu(tmp_path, "t.log")


@pytest.mark.parametrize("texte", [
    "a" * 15000, "a." * 7500, "token" * 400, "a://" * 4000, "\n" * 15000, "bearer " * 2000,
])
def test_le_masquage_reste_rapide_sur_un_texte_piege(texte):
    """Il tourne sur chaque ligne écrite, dans la boucle asyncio : un long texte ne doit rien figer."""
    debut = time.perf_counter()
    af.redact_secrets(texte, env={})
    assert time.perf_counter() - debut < 0.5


def test_la_console_posee_par_uvicorn_est_masquee(tmp_path, propre):
    """``uvicorn.Config`` pose ses handlers après le démarrage du fichier de logs (bot/main.py)."""
    af.setup_file_logging("t", str(tmp_path))
    sortie = io.StringIO()
    log = logging.getLogger("uvicorn.error")
    console = logging.StreamHandler(sortie)
    avant = list(log.handlers)
    log.handlers, log.propagate = [console], False
    try:
        af.secure_uvicorn_logging()
        af.secure_uvicorn_logging()
        log.error("envoi vers %s", FAUX_WEBHOOK)
    finally:
        log.handlers = avant
    assert "envoi vers" in sortie.getvalue() and "faux_jeton" not in sortie.getvalue()
    assert _contenu(tmp_path, "t.log").count("envoi vers") == 1
    assert "faux_jeton" not in _contenu(tmp_path, "t.log")
