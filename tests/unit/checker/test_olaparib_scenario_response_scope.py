from rdflib import URIRef

from pipeline.cpg_checker import (
    CPG_NS,
    MATCH,
    NO_MATCH,
    MISSING_PRIOR_PLATINUM_BEVACIZUMAB,
    get_condition_requirements,
    load_ontology,
    match_requirements,
)


def _requirements(graph, condition_id):
    return get_condition_requirements(graph, CPG_NS + condition_id)


def test_first_line_olaparib_branches_require_first_line_response_only():
    graph = load_ontology()
    for condition_id in (
        "Condition_OC_FirstLine_BRCA_Olaparib",
        "Condition_OC_FirstLine_HRD_Olaparib",
    ):
        req = _requirements(graph, condition_id)
        assert req["response_first"] == "ObjectiveResponse"
        assert req["response"] is None


def test_brca_recurrence_branch_requires_response_to_last_platinum():
    graph = load_ontology()
    req = _requirements(graph, "Condition_OC_PlatSens_BRCA_Relapse")
    assert req["response"] == "ObjectiveResponse"
    assert req["response_first"] is None
    assert req["min_pfi"] == 6
    assert req["relapse_type"] == "PlatinumSensitiveRelapse"


def test_brca_independent_recurrence_branch_does_not_add_unstated_recist_gate():
    graph = load_ontology()
    req = _requirements(graph, "Condition_OC_PlatSens_NoBRCA_Olaparib")
    assert req["response"] is None
    assert req["response_first"] is None
    assert req["min_pfi"] == 6
    assert req["tumor_grade"] == "HighGrade"


def test_universal_olaparib_maintenance_response_rule_is_not_active():
    graph = load_ontology()
    obsolete = URIRef(CPG_NS + "Condition_OC_Olaparib_Maintenance_RequiresResponse")
    assert (obsolete, None, None) not in graph


def _minimal_requirements(**overrides):
    req = {
        "icd10": "C56", "regimen": "Regimen_Olaparib_maintenance",
        "applies_to_line": None, "is_maintenance_condition": False,
        "biomarkers": [], "biomarker_status": None,
        "requires_hrd_positive": False,
        "requires_prior_platinum_with_bevacizumab": False,
        "histology": [], "histology_mappings": [], "tumor_grade": None,
        "response": None, "response_first": None, "relapse_type": None,
        "min_pfi": None, "max_pfi": None, "strictly_more_than_pfi": None,
        "min_stage": None,
    }
    req.update(overrides)
    return req


def test_brca_wildtype_requires_negative_result_for_both_genes():
    graph = load_ontology()
    req = _minimal_requirements(
        biomarkers=["BRCA1", "BRCA2"],
        biomarker_status="BiomarkerWildType",
    )
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "biomarkers": [{"gene": "BRCA1", "status": "WildType"}]},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == ["biomarkers (не подтверждён WildType для BRCA2)"]


def test_brca_wildtype_is_confirmed_only_when_both_genes_are_negative():
    graph = load_ontology()
    req = _minimal_requirements(
        biomarkers=["BRCA1", "BRCA2"],
        biomarker_status="BiomarkerWildType",
    )
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"}, "biomarkers": [
            {"gene": "BRCA1", "status": "WildType"},
            {"gene": "BRCA2", "status": "WildType"},
        ]},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == []


def test_registry_combined_brca_result_can_satisfy_brca1_2_group_rule():
    graph = load_ontology()
    for status_value in ("Mutated", "WildType"):
        req = _minimal_requirements(
            biomarkers=["BRCA1", "BRCA2"],
            biomarker_status=("BiomarkerMutated" if status_value == "Mutated"
                              else "BiomarkerWildType"),
        )
        status, missing = match_requirements(
            req,
            {"diagnosis": {"icd10": "C56"},
             "biomarkers": [{"gene": "BRCA", "status": status_value}]},
            scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
        )
        assert status == MATCH
        assert missing == []


def test_strictly_more_than_pfi_threshold_excludes_exact_boundary():
    graph = load_ontology()
    req = _minimal_requirements(strictly_more_than_pfi=24)
    at_boundary, missing_at_boundary = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "relapse": {"platinumFreeInterval": 24}},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    above_boundary, missing_above_boundary = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "relapse": {"platinumFreeInterval": 25}},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert at_boundary == NO_MATCH and missing_at_boundary == []
    assert above_boundary == MATCH and missing_above_boundary == []


def test_hrd_branch_requires_prior_first_line_platinum_bevacizumab_combo():
    graph = load_ontology()
    req = _requirements(graph, "Condition_OC_FirstLine_HRD_Olaparib")
    assert req["requires_prior_platinum_with_bevacizumab"] is True
    req = _minimal_requirements(requires_prior_platinum_with_bevacizumab=True)
    data = {
        "diagnosis": {"icd10": "C56"},
        "_current_scheme_start": "2022-01-01",
        "_meta": {"schemes": [{
            "start": "2021-01-01", "line": [1], "has_platinum": True,
            "mnn": ["Карбоплатин", "Бевацизумаб"],
        }]},
    }
    status, missing = match_requirements(
        req, data, scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == []


def test_missing_prior_platinum_bevacizumab_is_unknown_not_negative():
    graph = load_ontology()
    req = _minimal_requirements(requires_prior_platinum_with_bevacizumab=True)
    data = {
        "diagnosis": {"icd10": "C56"},
        "_current_scheme_start": "2022-01-01",
        "_meta": {"schemes": [{
            "start": "2021-01-01", "line": [1], "has_platinum": True,
            "mnn": ["Карбоплатин"],
        }]},
    }
    status, missing = match_requirements(
        req, data, scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == [MISSING_PRIOR_PLATINUM_BEVACIZUMAB]


def test_future_or_non_first_line_bevacizumab_does_not_satisfy_hrd_branch():
    graph = load_ontology()
    req = _minimal_requirements(requires_prior_platinum_with_bevacizumab=True)
    data = {
        "diagnosis": {"icd10": "C56"},
        "_current_scheme_start": "2022-01-01",
        "_meta": {"schemes": [{
            "start": "2023-01-01", "line": [2], "has_platinum": True,
            "mnn": ["Карбоплатин", "Бевацизумаб"],
        }]},
    }
    status, missing = match_requirements(
        req, data, scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == [MISSING_PRIOR_PLATINUM_BEVACIZUMAB]


def test_first_line_brca_rule_uses_first_line_response_not_last_platinum_response():
    graph = load_ontology()
    req = _requirements(graph, "Condition_OC_FirstLine_BRCA_Olaparib")
    status, missing = match_requirements(
        req,
        {
            "diagnosis": {"icd10": "C56"},
            "currentStage": {"code": "III"},
            "histology": {"code": "8441/3", "grade": "G3"},
            "biomarkers": [{"gene": "BRCA1", "status": "Mutated"}],
            "response_to_last_platinum": "CompleteResponse",
            "response_to_first_line": None,
        },
        scheme_line=[1], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == ["response_to_first_line"]


def test_hrd_first_line_rule_uses_first_line_response_and_prior_combo():
    graph = load_ontology()
    req = _requirements(graph, "Condition_OC_FirstLine_HRD_Olaparib")
    status, missing = match_requirements(
        req,
        {
            "diagnosis": {"icd10": "C56"},
            "histology": {"grade": "G3"},
            "biomarkers": [
                {"gene": "BRCA1", "status": "WildType"},
                {"gene": "BRCA2", "status": "WildType"},
                {"gene": "HRD", "status": "Mutated"},
            ],
            "response_to_last_platinum": "CompleteResponse",
            "response_to_first_line": None,
            "_current_scheme_start": "2022-01-01",
            "_meta": {"schemes": [{
                "start": "2021-01-01", "line": [1], "has_platinum": True,
                "mnn": ["Карбоплатин", "Бевацизумаб"],
            }]},
        },
        scheme_line=[1], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == ["response_to_first_line"]


def test_brca_mutation_requirement_is_unknown_when_second_gene_not_tested():
    graph = load_ontology()
    req = _minimal_requirements(
        biomarkers=["BRCA1", "BRCA2"],
        biomarker_status="BiomarkerMutated",
    )
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "biomarkers": [{"gene": "BRCA1", "status": "WildType"}]},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == MATCH
    assert missing == ["biomarkers (не установлен статус мутации для BRCA2)"]


def test_brca_mutation_requirement_is_no_match_when_both_genes_are_wild_type():
    graph = load_ontology()
    req = _minimal_requirements(
        biomarkers=["BRCA1", "BRCA2"],
        biomarker_status="BiomarkerMutated",
    )
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"}, "biomarkers": [
            {"gene": "BRCA1", "status": "WildType"},
            {"gene": "BRCA2", "status": "WildType"},
        ]},
        scheme_line=[], given_mnn_set={"олапариб"}, g=graph,
    )
    assert status == NO_MATCH
    assert missing == []


def test_hrd_unknown_result_is_insufficient_not_negative():
    req = _minimal_requirements(requires_hrd_positive=True)
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "biomarkers": [{"gene": "HRD", "status": "Unknown"}]},
        scheme_line=[], given_mnn_set={"олапариб"},
    )
    assert status == MATCH
    assert missing == ["HRD (результат не интерпретирован)"]


def test_hrd_confirmed_negative_result_is_no_match():
    req = _minimal_requirements(requires_hrd_positive=True)
    status, missing = match_requirements(
        req,
        {"diagnosis": {"icd10": "C56"},
         "biomarkers": [{"gene": "HRD", "status": "WildType"}]},
        scheme_line=[], given_mnn_set={"олапариб"},
    )
    assert status == NO_MATCH
    assert missing == []
