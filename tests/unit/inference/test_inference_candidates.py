from pipeline.cpg_inference import (
    build_inference_candidates,
    build_pfi_proxy_candidate,
    build_platinum_history_candidate,
    build_unlinked_response_candidates,
)


def test_pfi_legacy_proxy_is_retained_but_not_promoted_to_clinical_pfi():
    candidate = build_pfi_proxy_candidate([
        {"has_platinum": True, "last_administration_date": "2020-01-01", "start": "2019-12-01"},
        {"has_platinum": False, "start": "2020-07-01"},
    ])
    assert candidate is not None
    assert candidate["value_months"] == 6
    assert candidate["end_anchor_type"] == "NEXT_SCHEME_START_PROXY"
    assert candidate["clinical_fact"] is False
    assert candidate["rule_engine_eligible"] is False
    assert "next_scheme_start_is_not_confirmed_progression_date" in candidate["limitations"]


def test_pfi_proxy_is_incomplete_without_next_scheme_start():
    candidate = build_pfi_proxy_candidate([
        {"has_platinum": True, "last_administration_date": "2020-01-01"},
    ])
    assert candidate is not None
    assert candidate["status"] == "INCOMPLETE_CANDIDATE"
    assert candidate["value_months"] is None
    assert candidate["rule_engine_eligible"] is False


def test_unlinked_response_is_preserved_as_candidate_not_fact():
    candidates = build_unlinked_response_candidates([
        {"response": "PartialResponse", "diag_date": "2020-03-01"},
        {"response": "CompleteResponse", "response_platinum_scheme_start": "2020-01-01",
         "response_assessment_date": "2020-02-01"},
    ])
    assert len(candidates) == 1
    assert candidates[0]["raw_value"] == "PartialResponse"
    assert candidates[0]["clinical_fact"] is False
    assert candidates[0]["rule_engine_eligible"] is False


def test_no_observed_platinum_does_not_assert_lifetime_absence():
    candidate = build_platinum_history_candidate([])
    assert candidate["status"] == "SOURCE_NON_OBSERVATION"
    assert candidate["source_scope"] == "ACCESSIBLE_RSS_TREATMENT_HISTORY"
    assert candidate["clinical_fact"] is False
    assert "does_not_prove_no_platinum_in_lifetime_history" in candidate["limitations"]


def test_candidate_inventory_is_separate_from_rule_engine_input():
    inventory = build_inference_candidates(
        rows=[{"response": "PartialResponse"}],
        schemes=[{"has_platinum": True, "last_administration_date": "2020-01-01"},
                 {"has_platinum": False, "start": "2020-07-01"}],
    )
    assert inventory["status"] == "CANDIDATES_FOR_EXPERT_REVIEW"
    assert inventory["rule_engine_input"] is False
    assert inventory["candidate_count"] == 2


def test_response_with_scheme_id_only_remains_a_candidate_until_crosswalk():
    candidates = build_unlinked_response_candidates([
        {"response": "PartialResponse", "response_platinum_scheme_id": "course-7",
         "response_assessment_date": "2020-03-01"},
    ])
    assert len(candidates) == 1
    assert candidates[0]["scheme_id_present"] is True
    assert candidates[0]["scheme_start_present"] is False
