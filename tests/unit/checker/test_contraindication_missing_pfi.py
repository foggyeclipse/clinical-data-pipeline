from pipeline.cpg_checker import (
    MISSING_MAINTENANCE,
    MISSING_PFI,
    MISSING_PLATINUM_HISTORY,
    MISSING_RELAPSE_TYPE,
    VERDICT_INSUFFICIENT,
    build_catalog,
    evaluate_single_scheme,
    load_ontology,
)


def test_unknown_pfi_is_not_silently_treated_as_no_contraindication():
    graph = load_ontology()
    catalog = build_catalog(graph)
    patient = {
        "diagnosis": {"icd10": "C56"},
        "relapse": {"type": None, "platinumFreeInterval": None},
        "currentStage": {"code": "III"},
        "histology": {"code": "8461/3", "grade": "G3"},
        "biomarkers": [{"gene": "BRCA1", "status": "Mutated"}],
        "_biomarkers_meta": {"brca_state": "PerformedPositive"},
        "response_to_last_platinum": None,
        "_meta": {"schemes": [{"has_platinum": True, "start": "2023-01-01"}]},
    }
    scheme = {
        "mnn": ["олапариб"],
        "start": "2024-01-01",
        "end": "2024-01-01",
        "line": [2],
        "pfi_at_scheme": None,
        "has_platinum": False,
        "cycles_count": 0,
        "sh": [],
    }
    # The ontology declares Regimen_Olaparib_maintenance as maintenance;
    # this regimen semantics is sufficient and does not require a duplicate
    # patient-level maintenance flag.
    result = evaluate_single_scheme(
        patient,
        scheme,
        2,
        graph,
        is_last=True,
        prev_scheme={"has_platinum": True, "line": [1]},
        catalog=catalog,
    )

    assert result["verdict"] == VERDICT_INSUFFICIENT
    assert result["is_maintenance"] is True
    assert result["maintenance_evidence"]["evidence_level"] == "ONTOLOGY"
    assert MISSING_PFI in result["missing_fields"]
    assert MISSING_RELAPSE_TYPE in result["missing_fields"]
    assert MISSING_MAINTENANCE not in result["missing_fields"]
    check = next(
        item for item in result["all_checks"]
        if item["condition_id"] == "Condition_OC_PlatResistant_Olaparib_Contraindicated"
    )
    # The relapse contraindication applies to maintenance olaparib too:
    # missing PFI/relapse facts must remain unresolved, not be skipped.
    assert check["result"] == "INSUFFICIENT"
    assert check["applicability_status"] == "CONFIRMED"
    assert check["applicability_missing_fields"] == []
    assert MISSING_PFI in check["missing_fields"]
    assert MISSING_RELAPSE_TYPE in check["missing_fields"]


def test_maintenance_status_is_not_inferred_from_matching_line_numbers():
    from pipeline.cpg_checker import _is_maintenance_scheme

    scheme = {"mnn": ["олапариб"], "line": [1]}
    previous = {"has_platinum": True, "line": [1]}
    assert _is_maintenance_scheme(scheme, previous) is None


def test_maintenance_status_uses_only_explicit_source_flag():
    from pipeline.cpg_checker import _is_maintenance_scheme

    previous = {"has_platinum": True, "line": [1]}
    assert _is_maintenance_scheme(
        {"mnn": ["олапариб"], "is_maintenance": True}, previous
    ) is True
    assert _is_maintenance_scheme(
        {"mnn": ["олапариб"], "is_maintenance": False}, previous
    ) is False
    assert _is_maintenance_scheme(
        {"mnn": ["карбоплатин"], "line": [1]}, previous
    ) is False


def test_no_platinum_history_rule_requires_explicit_absence_evidence():
    from pipeline.cpg_checker import (
        MISSING_PLATINUM_HISTORY,
        match_contraindication,
    )

    req = {
        "requires_no_platinum_in_history": True,
        "contraindicated_regimen": "Regimen_Olaparib_maintenance",
    }
    data = {"diagnosis": {"icd10": "C56"}}
    drugs = {"олапариб"}

    matched, reason, missing = match_contraindication(
        req, data, drugs, prior_platinum_status="UNKNOWN"
    )
    assert matched is False and reason is None
    assert missing == [MISSING_PLATINUM_HISTORY]

    matched, reason, missing = match_contraindication(
        req, data, drugs, prior_platinum_status="PRESENT"
    )
    assert matched is False and reason is None and missing == []

    matched, reason, missing = match_contraindication(
        req, data, drugs, prior_platinum_status="ABSENT"
    )
    assert matched is True and reason and missing == []


def test_legacy_false_has_prior_platinum_does_not_prove_absence():
    from pipeline.cpg_checker import MISSING_PLATINUM_HISTORY, match_contraindication

    req = {
        "requires_no_platinum_in_history": True,
        "contraindicated_regimen": "Regimen_Olaparib_maintenance",
    }
    matched, reason, missing = match_contraindication(
        req, {"diagnosis": {"icd10": "C56"}}, {"олапариб"},
        has_prior_platinum=False,
    )
    assert not matched and reason is None
    assert missing == [MISSING_PLATINUM_HISTORY]


def test_unknown_platinum_history_is_reported_in_scheme_check():
    graph = load_ontology()
    catalog = build_catalog(graph)
    patient = {
        "diagnosis": {"icd10": "C56"},
        "relapse": {"type": None, "platinumFreeInterval": None},
        "currentStage": {"code": "III"},
        "histology": {"code": "8461/3", "grade": "G3"},
        "biomarkers": [{"gene": "BRCA1", "status": "Mutated"}],
        "_biomarkers_meta": {"brca_state": "PerformedPositive"},
        "response_to_last_platinum": None,
        "_meta": {"schemes": [], "platinum_history": {"status": "UNKNOWN"}},
    }
    scheme = {
        "mnn": ["олапариб"], "start": "2024-01-01", "end": "2024-01-01",
        "line": [1], "pfi_at_scheme": None, "has_platinum": False,
        "cycles_count": 0, "sh": [],
    }
    result = evaluate_single_scheme(
        patient, scheme, 1, graph, is_last=True, catalog=catalog,
    )
    check = next(
        item for item in result["all_checks"]
        if item["condition_id"] == "Condition_OC_Olaparib_NoPlatinum_Contraindicated"
    )
    assert check["result"] == "INSUFFICIENT"
    assert MISSING_PLATINUM_HISTORY in check["missing_fields"]


def test_unknown_maintenance_does_not_block_non_matching_regimen():
    """Unknown maintenance is irrelevant when the rule's regimen is absent."""
    from pipeline.cpg_checker import match_contraindication

    req = {
        "excludes_maintenance_therapy": True,
        "contraindicated_regimen": "Regimen_Olaparib_maintenance",
        "icd10": "C56",
    }
    matched, reason, missing = match_contraindication(
        req,
        {"diagnosis": {"icd10": "C56"}},
        {"карбоплатин"},
        is_maintenance=None,
    )
    assert matched is False
    assert reason is None
    assert missing == []


def test_unknown_maintenance_does_not_block_non_matching_diagnosis():
    """Diagnosis scope is checked before requesting maintenance evidence."""
    from pipeline.cpg_checker import match_contraindication

    req = {
        "excludes_maintenance_therapy": True,
        "contraindicated_regimen": "Regimen_Olaparib_maintenance",
        "icd10": "C56",
    }
    matched, reason, missing = match_contraindication(
        req,
        {"diagnosis": {"icd10": "C50"}},
        {"олапариб"},
        is_maintenance=None,
    )
    assert matched is False
    assert reason is None
    assert missing == []




def test_platinum_resistant_relapse_contraindication_is_not_skipped_for_maintenance_olaparib():
    graph = load_ontology()
    result = evaluate_single_scheme(
        {
            "diagnosis": {"icd10": "C56"},
            "relapse": {"type": "PlatinumResistantRelapse", "platinumFreeInterval": 3},
            "currentStage": {"code": "III"},
            "_meta": {"schemes": []},
        },
        {
            "mnn": ["олапариб"], "line": [2],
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
    assert result["is_maintenance"] is True
    assert check["result"] == "MATCH"
    assert result["verdict"] == "NON_COMPLIANT"
