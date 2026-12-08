"""Export RGPD : les filtres qui retirent les autres personnes (rgpd/mask.py)."""
import pytest

from rgpd.mask import TRANSFORMS, Others, designates_other

ME = 1111111111111111111
OTHER = 2222222222222222222
others = Others(me=ME, names=frozenset({"bob", "pizza"}))


def _row(**kwargs):
    return {"occurred_at": "d", "kind": "command", "action": "/x", "source": "hermes", "channel_name": "général",
            "success": True, "target_id": None, "details": {}, **kwargs}


def _actor(**kwargs):
    [out] = TRANSFORMS["audit_actor"](_row(**kwargs), others)
    assert "target_id" not in out
    return out


def test_warn_d_autrui_sans_detail():
    out = _actor(action="/warn", details={"options": {"user": f"bob ({OTHER})", "reason": "insultes"}})
    assert "details" not in out and "salon" not in out
    assert out["action"] == "/warn" and out["date"] == "d"


def test_changement_de_pseudo_d_autrui_sans_detail():
    out = _actor(kind="member", action="update", target_id=OTHER, details={"nick": "x"}, channel_name="ticket-bob")
    assert "details" not in out and "salon" not in out


def test_action_sur_soi_gardee():
    out = _actor(target_id=ME, details={"options": {"user": f"moi ({ME})"}})
    assert out["details"] == {"options": {"user": f"moi ({ME})"}}
    assert out["salon"] == "général"


@pytest.mark.parametrize("value", [str(OTHER), f"<@{OTHER}>", f"<@!{OTHER}>", "Bob", OTHER])
def test_option_qui_designe_un_autre(value):
    assert designates_other({"options": {"x": value}}, others)


def test_bouton_dont_l_identifiant_designe_un_autre():
    out = _actor(kind="interaction", action="bouton", details={"custom_id": f"warn:{OTHER}"})
    assert "details" not in out


def test_confession_et_formulaire_intacts():
    details = {"options": {"message": "j'aime la pizza avec bob"}}
    assert _actor(action="/confess", details=details)["details"] == details
    details = {"custom_id": "abc", "champs": {"Membre concerné": "bob", "Détail": str(OTHER)}}
    assert _actor(kind="interaction", action="formulaire", details=details)["details"] == details


def test_menu_sans_choix():
    out = _actor(kind="interaction", action="menu",
                 details={"custom_id": "f3a9c0", "libellé": "Choisis", "choix": ["Nom Affiché"]})
    assert out["details"] == {"custom_id": "f3a9c0", "libellé": "Choisis"}


def test_menu_du_panneau():
    details = {"custom_id": "ticket_panel_select", "choix": ["Signalement"]}
    assert _actor(kind="interaction", action="menu", details=details)["details"] == details


def test_identifiant_inconnu():
    out = _actor(details={"options": {"salon": "x (3333333333333333333)"}})
    assert "details" not in out


def test_genre_hors_liste_ou_action_du_site_sans_detail():
    assert "details" not in _actor(kind="setting", source="site", details={"avant": "a"})
    assert "details" not in _actor(kind="sanction", details={"reason": "x"})
    assert "details" not in _actor(kind="member", source="site", details={"nom": "x"})


def test_message_supprime_sans_deleted_by():
    out = _actor(kind="message", action="delete",
                 details={"content": "x", "deleted_by": {"id": OTHER, "name": "Mod"}, "deleted_by_name": "Mod"})
    assert out["details"] == {"content": "x"}


def test_arrivee_sans_inviteur_ni_code():
    out = _actor(kind="member", action="join",
                 details={"invite_code": "abc", "inviter_id": OTHER, "inviter_name": "Bob"})
    assert out.get("details", {}) == {}


def test_cible_ne_garde_que_le_motif():
    row = _row(kind="sanction", action="timeout", details={"reason": "spam", "duration_minutes": 5, "nom": "Mod"})
    row["actor_name"] = "Mod"
    assert TRANSFORMS["audit_target"](row, others) == [
        {"date": "d", "action": "timeout", "reussi": True, "motif": "spam"}]
    assert TRANSFORMS["audit_target"](_row(details={}), others) == [{"date": "d", "action": "/x", "reussi": True}]


def test_suppression_groupee_ne_garde_que_les_siens():
    row = {"occurred_at": "d", "channel_name": "général", "details": {"count": 2, "messages": [
        {"author_id": ME, "author_name": "moi", "content": "à moi", "attachments": [], "embeds": 0},
        {"author_id": OTHER, "author_name": "Bob", "content": "à bob", "attachments": [], "embeds": 0},
    ]}}
    assert TRANSFORMS["bulk_delete"](row, others) == [
        {"date": "d", "salon": "général", "contenu": "à moi", "pieces_jointes": [], "embeds": 0}]


def test_transcription_ne_garde_que_les_siens():
    row = {"evenement": "Soirée", "transcript": [
        {"at": "t1", "author_id": str(ME), "author": "moi", "content": "oui", "attachments": ["a.png"]},
        {"at": "t2", "author_id": str(OTHER), "author": "Bob", "content": "non", "attachments": []},
    ]}
    assert TRANSFORMS["event_transcript"](row, others) == [
        {"evenement": "Soirée", "date": "t1", "contenu": "oui", "pieces_jointes": ["a.png"]}]


def _request(path, query=None):
    row = {"occurred_at": "d", "method": "GET", "path": path, "route": "r", "query": query, "status": 200,
           "duration_ms": 3, "ip": "1.2.3.4", "user_agent": "ua"}
    [out] = TRANSFORMS["site_request"](row, others)
    return out


def test_chemin_masque():
    assert _request(f"/admin/users/{OTHER}")["chemin"] == "/admin/users/[membre]"
    assert _request(f"/users/{ME}")["chemin"] == f"/users/{ME}"
    assert _request("/x", f"user_id={OTHER}&q=Bob&page=2")["parametres"] == "user_id=[membre]&q=[membre]&page=2"
    assert _request("/x", "q=bob+et+moi")["parametres"] == "q=bob+et+moi"
    assert _request("/x")["parametres"] is None


@pytest.mark.parametrize("details", [None, "texte", [], 3, {"options": "x"}, {"choix": 4}, {"messages": "x"}])
def test_details_nuls_ou_inattendus(details):
    _actor(details=details)
    assert TRANSFORMS["audit_target"](_row(details=details), others)[0].get("motif") is None
    assert TRANSFORMS["bulk_delete"](_row(details=details), others) == []
    assert TRANSFORMS["event_transcript"]({"evenement": "e", "transcript": details}, others) == []


@pytest.mark.parametrize("reason", ["via le site par Alice", "Automod : décision de Alice",
                                    "Vérification des nouveaux (Alice)"])
def test_motif_technique_qui_nomme_l_equipe(reason):
    [out] = TRANSFORMS["audit_target"](_row(kind="sanction", action="kick", details={"reason": reason}), others)
    assert "motif" not in out


def test_motif_reserve_aux_sanctions():
    [out] = TRANSFORMS["audit_target"](_row(kind="role", details={"reason": "demandé par Alice"}), others)
    assert "motif" not in out


def test_commentaire_supprime_rend_son_texte():
    row = _row(kind="content", action="comment_delete", details={"article": 3, "texte": "mon avis"})
    [out] = TRANSFORMS["audit_target"](row, others)
    assert out["texte"] == "mon avis" and "article" not in out


def test_salon_du_ticket_d_autrui_retire():
    ctx = Others(me=ME, names=frozenset(), ticket_channels=frozenset({55}))
    [out] = TRANSFORMS["audit_actor"](_row(channel_id=55, channel_name="signalement-bob"), ctx)
    assert "salon" not in out and out["details"] == {}
    [out] = TRANSFORMS["audit_actor"](_row(channel_id=56), ctx)
    assert out["salon"] == "général"
    row = {"occurred_at": "d", "channel_id": 55, "channel_name": "signalement-bob",
           "details": {"messages": [{"author_id": ME, "content": "x"}]}}
    [out] = TRANSFORMS["bulk_delete"](row, ctx)
    assert out["salon"] is None


def test_deplacement_depuis_le_salon_d_autrui():
    ctx = Others(me=ME, names=frozenset(), ticket_channels=frozenset({55}))
    row = _row(kind="voice", action="move", channel_id=56,
               details={"from_channel": "Salon de Bob", "from_channel_id": 55})
    [out] = TRANSFORMS["audit_actor"](row, ctx)
    assert out["details"] == {} and out["salon"] == "général"
