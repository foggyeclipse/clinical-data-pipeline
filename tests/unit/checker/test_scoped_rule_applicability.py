from pipeline import cpg_checker
from pipeline.cpg_checker import APPLICABILITY_UNKNOWN, MATCH


def test_ontology_declared_maintenance_regimen_does_not_need_patient_flag():
    graph = cpg_checker.load_ontology()
    result = cpg_checker._ontology_maintenance_for_scheme(
        graph, {"олапариб"}
    )
    assert result is True


def test_unknown_line_is_unknown_applicability_not_missing_clinical_fact():
    requirements = {
        "icd10": "C56",
        "regimen": "Regimen_Paclitaxel_Carboplatin",
        "applies_to_line": "FirstLine",
        "is_maintenance_condition": False,
        "biomarkers": [],
        "biomarker_status": None,
        "requires_hrd_positive": False,
        "histology": [],
        "histology_mappings": [],
        "tumor_grade": None,
        "response": None,
        "response_first": None,
        "relapse_type": None,
        "min_pfi": None,
        "max_pfi": None,
        "min_stage": None,
    }
    status, missing = cpg_checker.match_requirements(
        requirements,
        {"diagnosis": {"icd10": "C56"}},
        scheme_line=[],
        given_mnn_set={"паклитаксел", "карбоплатин"},
    )
    assert status == APPLICABILITY_UNKNOWN
    assert missing == [cpg_checker.MISSING_LINE]


def test_unknown_alternative_positive_rule_does_not_block_matched_rule(monkeypatch):
    graph = cpg_checker.load_ontology()
    regimen = "Regimen_Paclitaxel_Carboplatin"
    catalog = {
        "contraindications": [],
        "conditions": [
            ({"id": "C_MATCH", "label": "matched", "regimen_label": "Platinum", "regimen": regimen},
             {"regimen": regimen, "test_result": MATCH}),
            ({"id": "C_UNKNOWN", "label": "unknown", "regimen_label": "Platinum", "regimen": regimen},
             {"regimen": regimen, "test_result": APPLICABILITY_UNKNOWN}),
        ],
    }

    def fake_match(req, *args, **kwargs):
        if req["test_result"] == APPLICABILITY_UNKNOWN:
            return APPLICABILITY_UNKNOWN, [cpg_checker.MISSING_MAINTENANCE]
        return MATCH, []

    monkeypatch.setattr(cpg_checker, "match_requirements", fake_match)
    monkeypatch.setattr(
        cpg_checker, "resolve_maintenance_evidence",
        lambda *args, **kwargs: {"value": False, "status": "NOT_APPLICABLE",
                                 "evidence_level": "DERIVED", "source_field": None,
                                 "source_value": None, "method": "test"},
    )
    result = cpg_checker.evaluate_single_scheme(
        {"diagnosis": {"icd10": "C56"}, "_meta": {"schemes": []}},
        {"mnn": ["Паклитаксел", "Карбоплатин"], "line": ["FirstLine"]},
        1, graph, is_last=True, catalog=catalog,
    )
    assert result["verdict"] == cpg_checker.VERDICT_COMPLIANT
    assert result["condition"] == "C_MATCH"
    assert any(x["result"] == APPLICABILITY_UNKNOWN for x in result["all_checks"])


def test_unresolved_applicable_contraindication_still_blocks_positive_match(monkeypatch):
    graph = cpg_checker.load_ontology()
    regimen = "Regimen_Paclitaxel_Carboplatin"
    catalog = {
        "contraindications": [
            ({"id": "CONTRA", "label": "contra"},
             {"icd10": "C56", "contraindicated_regimen": regimen,
              "requires_no_platinum_in_history": True}),
        ],
        "conditions": [
            ({"id": "C_MATCH", "label": "matched", "regimen_label": "Platinum", "regimen": regimen},
             {"regimen": regimen, "test_result": MATCH}),
        ],
    }

    def fake_match(req, *args, **kwargs):
        return MATCH, []

    def fake_contra(*args, **kwargs):
        return False, None, [cpg_checker.MISSING_PLATINUM_HISTORY]

    monkeypatch.setattr(cpg_checker, "match_requirements", fake_match)
    monkeypatch.setattr(cpg_checker, "match_contraindication", fake_contra)
    monkeypatch.setattr(
        cpg_checker, "resolve_maintenance_evidence",
        lambda *args, **kwargs: {"value": False, "status": "NOT_APPLICABLE",
                                 "evidence_level": "DERIVED", "source_field": None,
                                 "source_value": None, "method": "test"},
    )
    result = cpg_checker.evaluate_single_scheme(
        {"diagnosis": {"icd10": "C56"}, "_meta": {"schemes": []}},
        {"mnn": ["Паклитаксел", "Карбоплатин"], "line": ["FirstLine"]},
        1, graph, is_last=True, catalog=catalog,
    )
    assert result["verdict"] == cpg_checker.VERDICT_INSUFFICIENT
    assert result["condition"] == "CONTRA"


def test_ambiguous_line_intersection_is_unknown_not_match():
    assert cpg_checker._line_matches("FirstLine", [1, 8]) is None
    assert cpg_checker._line_matches("FirstLine", [1]) is True
    assert cpg_checker._line_matches("FirstLine", [2]) is False


def test_ambiguous_line_makes_positive_rule_applicability_unknown():
    requirements = {
        "icd10": "C56",
        "regimen": "Regimen_Paclitaxel_Carboplatin",
        "applies_to_line": "FirstLine",
        "is_maintenance_condition": False,
        "biomarkers": [],
        "biomarker_status": None,
        "requires_hrd_positive": False,
        "histology": [],
        "histology_mappings": [],
        "tumor_grade": None,
        "response": None,
        "response_first": None,
        "relapse_type": None,
        "min_pfi": None,
        "max_pfi": None,
        "min_stage": None,
    }
    status, missing = cpg_checker.match_requirements(
        requirements,
        {"diagnosis": {"icd10": "C56"}},
        scheme_line=[1, 8],
        given_mnn_set={"паклитаксел", "карбоплатин"},
    )
    assert status == APPLICABILITY_UNKNOWN
    assert missing == [cpg_checker.MISSING_LINE]


def test_ambiguous_line_does_not_silently_skip_line_scoped_contraindication():
    matched, reason, missing = cpg_checker.match_contraindication(
        {
            "icd10": "C56",
            "contraindicated_regimen": "Regimen_Paclitaxel_Carboplatin",
            "checks_line": True,
            "applies_to_line": "FirstLine",
        },
        {"diagnosis": {"icd10": "C56"}},
        {"паклитаксел", "карбоплатин"},
        scheme={"line": [1, 8]},
    )
    assert matched is False
    assert reason is None
    assert missing == [cpg_checker.MISSING_LINE]


def test_ambiguous_line_scoped_contraindication_is_reported_as_unknown_applicability():
    graph = cpg_checker.load_ontology()
    result = cpg_checker.evaluate_single_scheme(
        {
            "diagnosis": {"icd10": "C56"},
            "relapse": {"type": "PlatinumResistantRelapse", "platinumFreeInterval": 3},
            "currentStage": {"code": "III"},
            "_meta": {"schemes": []},
        },
        {
            "mnn": ["олапариб"], "line": [2, 3],
            "start": "2024-01-01", "end": "2024-01-01",
            "pfi_at_scheme": 3, "has_platinum": False,
            "cycles_count": 0, "sh": [],
        },
        1, graph, is_last=True,
    )
    check = next(
        item for item in result["all_checks"]
        if item["condition_id"] == "Condition_OC_PlatResistant_Olaparib_Contraindicated"
    )
    assert check["result"] == APPLICABILITY_UNKNOWN
    assert check["applicability_status"] == "UNKNOWN"
    assert check["applicability_missing_fields"] == [cpg_checker.MISSING_LINE]
    assert check["missing_fields"] == []
