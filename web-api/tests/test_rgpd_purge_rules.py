"""Règles de purge RGPD : cohérence des données (le cas sur base réelle est dans test_rgpd_schema.py)."""
from rgpd import purge_rules, registry


def test_table_inconnue_signalee():
    assert purge_rules.unclassified_purge({"nouvelle": {"id"}}) == ["nouvelle"]


def test_colonne_designante_sans_regle():
    columns = {"warn": {"user_id", "moderator_id", "reviewer_id"}}
    assert purge_rules.unclassified_purge(columns) == ["warn.reviewer_id"]


def test_colonne_neutre_ignoree():
    assert purge_rules.unclassified_purge({"warn": {"reason"}}) == []


def test_colonne_en_name_sur_liste_blanche_ignoree():
    assert purge_rules.unclassified_purge({"user_command_stats": {"command_name"}}) == []


def test_kinds_valides():
    for table, rules in purge_rules.PURGE.items():
        assert rules, table
        for column, rule in rules.items():
            if rule.startswith("custom:"):
                assert rule.split(":", 1)[1] in purge_rules.HANDLERS, (table, column, rule)
            else:
                assert rule in purge_rules.KINDS - {"custom"}, (table, column, rule)


def test_registre_et_purge_coherents():
    for source in registry.SOURCES:
        assert source.table in purge_rules.PURGE, source.table


def test_tables_exclues_de_l_export_classees_pour_la_purge():
    for table in registry.EXCLUDED_TABLES:
        assert table in purge_rules.PURGE or table in purge_rules.NO_MEMBER, table


def test_purge_et_no_member_disjoints():
    assert not set(purge_rules.PURGE) & set(purge_rules.NO_MEMBER)


def test_colonne_designante_dans_table_sans_membre_signalee():
    columns = {"ad_config": {"guild_id", "updated_by"}}
    assert purge_rules.unclassified_purge(columns) == ["ad_config.updated_by"]


def test_pseudos_classes_en_name():
    for table, column in (("wafi_ledger", "actor"), ("voice_rental_bans", "banned_by"),
                          ("automod_cases", "decided_by"), ("appeals", "decided_by"),
                          ("member_checks", "decided_by"), ("admin_logs", "actor_name")):
        assert purge_rules.PURGE[table][column] == "name", (table, column)
