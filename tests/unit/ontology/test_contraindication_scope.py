from pipeline.cpg_checker import build_catalog, load_ontology


def test_unvalidated_stage_and_first_line_rules_are_not_active_contraindications():
    catalog = build_catalog(load_ontology())
    active_ids = {condition["id"] for condition, _ in catalog["contraindications"]}

    assert "Condition_OC_StageI_II_Olaparib_Contraindicated" not in active_ids
    assert "Condition_OC_FirstLine_NonPlatinumMono_Contraindicated" not in active_ids


def test_platinum_resistant_olaparib_contraindication_is_scoped_to_relapse_line():
    catalog = build_catalog(load_ontology())
    item = next(
        (condition, requirements)
        for condition, requirements in catalog["contraindications"]
        if condition["id"] == "Condition_OC_PlatResistant_Olaparib_Contraindicated"
    )
    assert item[1]["checks_line"] is True


def test_platinum_resistant_olaparib_rule_applies_to_maintenance_regimen():
    catalog = build_catalog(load_ontology())
    item = next(
        (condition, requirements)
        for condition, requirements in catalog["contraindications"]
        if condition["id"] == "Condition_OC_PlatResistant_Olaparib_Contraindicated"
    )
    assert item[1]["checks_line"] is True
    assert item[1]["excludes_maintenance_therapy"] is not True
