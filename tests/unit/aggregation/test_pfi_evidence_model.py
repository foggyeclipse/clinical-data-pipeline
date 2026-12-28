from copy import deepcopy

import pytest

from pipeline.pfi_evidence import (
    build_pfi_evidence,
    transition_pfi_status,
    validate_pfi_evidence,
)


def _events():
    return [
        {
            "event_id": "rss|lek_pr|11",
            "event_type": "PLATINUM_ADMINISTRATION",
            "event_date": "2021-04-26",
            "source": {"system": "RSS", "table": "lek_pr", "field": "date_inj", "source_record_id": 11},
        },
        {
            "event_id": "prr|status|22",
            "event_type": "TUMOR_STATUS_DETECTION",
            "event_date": "2022-11-15",
            "candidate_classification": "progression_candidate",
            "source": {"system": "PRR", "table": "T_SOST_OPUH_PROC", "field": "D_REGIS", "record_id": 22},
            "linkage": {"status": "linked_to_c56_diagnosis"},
        },
    ]


def test_pfi_candidate_keeps_both_endpoints_as_evidence_not_numeric_interval():
    result = build_pfi_evidence(_events())
    assert result["status"] == "CANDIDATE"
    assert result["start_endpoint"]["date"] == "2021-04-26"
    assert result["start_endpoint"]["source"]["source_record_id"] == 11
    assert result["progression_endpoint"] is None
    assert result["progression_candidates"][0]["date"] == "2022-11-15"
    assert result["progression_candidates"][0]["diagnosis_link"]["status"] == "UNKNOWN"
    assert result["interval_days"] is None
    assert result["interval_months"] is None
    assert result["rule_engine_eligible"] is False
    assert "same_diagnosis_episode_crosswalk" in result["missing_requirements"]
    assert validate_pfi_evidence(result) == []


def test_pfi_unknown_when_no_platinum_anchor_even_if_progression_candidate_exists():
    events = _events()[1:]
    result = build_pfi_evidence(events)
    assert result["status"] == "UNKNOWN"
    assert result["start_endpoint"] is None
    assert result["progression_candidates"] == []
    assert "last_platinum_administration_date" in result["missing_requirements"]
    assert "same_diagnosis_episode_crosswalk" not in result["missing_requirements"]
    assert validate_pfi_evidence(result) == []


def test_non_progression_tumor_status_is_not_promoted_to_pfi_candidate():
    events = _events()
    events[1]["candidate_classification"] = "recurrence_candidate"
    result = build_pfi_evidence(events)
    assert result["status"] == "UNKNOWN"
    assert result["progression_candidates"] == []
    assert "same_diagnosis_episode_crosswalk" not in result["missing_requirements"]


def test_candidate_rejection_requires_expert_review_reference_and_is_auditable():
    original = build_pfi_evidence(_events())
    with pytest.raises(ValueError):
        transition_pfi_status(original, "REJECTED")
    rejected = transition_pfi_status(original, "REJECTED", review_reference="EXPERT-REVIEW-001")
    assert rejected["status"] == "REJECTED"
    assert rejected["expert_review"]["review_reference"] == "EXPERT-REVIEW-001"
    assert rejected["interval_months"] is None
    assert rejected["rule_engine_eligible"] is False
    assert original["status"] == "CANDIDATE"


def test_confirmation_is_blocked_without_approved_endpoint_and_calculation_contract():
    candidate = build_pfi_evidence(_events())
    with pytest.raises(ValueError, match="blocked"):
        transition_pfi_status(candidate, "CONFIRMED")


def test_validator_rejects_numeric_pfi_for_candidate_status():
    candidate = build_pfi_evidence(_events())
    invalid = deepcopy(candidate)
    invalid["interval_months"] = 18
    assert "non_confirmed_status_has_numeric_interval" in validate_pfi_evidence(invalid)


def test_aggregate_cases_uses_last_platinum_drug_administration_not_last_combo_visit():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [
        {
            "npolis": "SYNTHETIC-PFI-01", "onk_sl_id": "visit-1",
            "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
            "date_inj": "2024-01-10", "mnn": "Карбоплатин",
            "code_sh": "SH001", "lek_tip_l": "1", "lek_pr_id": 101,
        },
        {
            "npolis": "SYNTHETIC-PFI-01", "onk_sl_id": "visit-1",
            "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
            "date_inj": "2024-01-17", "mnn": "Паклитаксел",
            "code_sh": "SH001", "lek_tip_l": "1", "lek_pr_id": 102,
        },
    ]
    result = aggregate_cases(rows)
    assert result is not None
    evidence = result["_meta"]["pfi_evidence"]
    assert evidence["status"] == "UNKNOWN"
    assert evidence["start_endpoint"]["date"] == "2024-01-10"
    assert evidence["start_endpoint"]["source"]["source_record_id"] == 101
    assert result["_meta"]["pfi_calculation"]["start_date"] == "2024-01-10"
    assert result["_meta"]["schemes"][0]["pfi_at_scheme"] is None
    assert result["_meta"]["schemes"][0]["pfi_evidence_ref"] == "_meta.pfi_evidence"


def test_aggregate_cases_exposes_prr_progression_as_candidate_only():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [{
        "npolis": "SYNTHETIC-PFI-02", "onk_sl_id": "visit-1",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": "2024-01-10", "mnn": "Карбоплатин",
        "code_sh": "SH001", "lek_tip_l": "1", "lek_pr_id": 201,
    }]
    prr_data = {
        "SYNTHETIC-PFI-02": {
            "matched": True,
            "histology": {},
            "stage_at_diagnosis": {},
            "sost_opuh_proc": [{
                "source_record_id": 301,
                "id_diagnoz": 401,
                "date_detected": "2024-06-01",
                "event_category_candidate": "progression_candidate",
                "c56_diagnosis_linkage": {"status": "linked_to_c56_diagnosis"},
            }],
        }
    }
    result = aggregate_cases(rows, prr_data=prr_data)
    assert result is not None
    evidence = result["_meta"]["pfi_evidence"]
    assert evidence["status"] == "CANDIDATE"
    assert evidence["progression_endpoint"] is None
    assert evidence["progression_candidates"][0]["date"] == "2024-06-01"
    assert evidence["progression_candidates"][0]["source"]["record_id"] == 301
    assert evidence["progression_candidates"][0]["diagnosis_link"]["status"] == "UNKNOWN"
    assert result["relapse"]["platinumFreeInterval"] is None
    assert result["relapse"]["type"] is None
    assert result["_meta"]["schemes"][0]["pfi_at_scheme"] is None
    inventory = result["_meta"]["inference_candidates"]
    assert inventory["rule_engine_input"] is False
    assert any(c["candidate_type"] == "PRR_RSS_EPISODE_LINK" for c in inventory["candidates"])
    assert result["_meta"]["schemes"][0]["grouping_evidence"]["heuristically_grouped"] is False


def test_each_progression_candidate_pairs_with_latest_preceding_platinum_not_latest_overall():
    events = [
        {
            "event_id": "rss-platinum-early", "event_type": "PLATINUM_ADMINISTRATION",
            "event_date": "2021-04-02", "source": {"record_id": "P1"},
        },
        {
            "event_id": "prr-progression-early", "event_type": "TUMOR_STATUS_DETECTION",
            "event_date": "2021-09-13", "candidate_classification": "progression_candidate",
            "source": {"record_id": "E1"},
        },
        {
            "event_id": "rss-platinum-later", "event_type": "PLATINUM_ADMINISTRATION",
            "event_date": "2021-12-03", "source": {"record_id": "P2"},
        },
    ]
    result = build_pfi_evidence(events)
    assert result["status"] == "CANDIDATE"
    assert result["start_endpoint"]["date"] == "2021-12-03"
    assert len(result["progression_candidates"]) == 1
    assert result["progression_candidates"][0]["paired_platinum_endpoint"]["date"] == "2021-04-02"
    assert result["progression_candidates"][0]["paired_platinum_endpoint"]["source"]["record_id"] == "P1"
