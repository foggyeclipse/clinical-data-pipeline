from datetime import date

from pipeline.cpg_aggregator import (
    _count_cycles, _normalize_sh, _parse_date, _scheme_key,
    compute_pfi_from_schemes, compute_pfi_per_scheme,
    extract_stage_per_visit, extract_biomarkers, extract_biomarkers_meta,
    extract_histology, extract_response_to_last_platinum,
    extract_response_to_first_line,
    build_clinical_timeline,
)


def test_parse_date_supported_formats_and_missing():
    assert _parse_date("2024-01-31") == date(2024, 1, 31)
    assert _parse_date("31.01.2024") == date(2024, 1, 31)
    assert _parse_date(None) is None
    assert _parse_date("not-a-date") is None


def test_normalize_sh_and_scheme_key():
    assert _normalize_sh('"SH0672"') == "sh672"
    assert _normalize_sh("other") is None
    visit = {"code_sh": ["SH0672"], "mnn": ["Карбоплатин"]}
    assert _scheme_key(visit) == (frozenset({"sh672"}), frozenset({"Карбоплатин"}))


def test_count_cycles_merges_nearby_dates():
    visits = [{"onk_sl_id": "a", "inj_dates": {date(2024,1,1), date(2024,1,8)}},
              {"onk_sl_id": "b", "inj_dates": {date(2024,2,1)}}]
    assert _count_cycles(["a", "b"], visits) == 2
    assert _count_cycles(["missing"], visits) == 0


def test_pfi_no_schemes_is_unknown_not_zero():
    assert compute_pfi_from_schemes([]) == (None, None)
    assert compute_pfi_per_scheme([]) == []


def test_confirmed_pfi_remains_unknown_but_source_proxy_is_available():
    schemes = [
        {"start": date(2024, 1, 1), "end": date(2024, 3, 1), "has_platinum": True},
        {"start": date(2024, 3, 15), "end": date(2024, 5, 1), "has_platinum": False},
    ]
    pfi, source = compute_pfi_from_schemes(schemes)
    assert pfi is None
    assert source is schemes[0]
    assert compute_pfi_per_scheme(schemes) == [None, 0]


def test_pfi_proxy_uses_last_recorded_platinum_administration():
    schemes = [
        {"start": date(2024, 1, 1), "end": date(2024, 3, 1),
         "last_administration_date": date(2024, 1, 26), "has_platinum": True},
        {"start": date(2024, 3, 15), "end": date(2024, 5, 1), "has_platinum": False},
    ]
    assert compute_pfi_per_scheme(schemes) == [None, 1]


def test_pfi_is_unknown_even_if_unverified_progression_date_is_passed():
    schemes = [{"start": date(2024, 1, 1), "end": date(2024, 3, 1), "has_platinum": True}]
    pfi, source = compute_pfi_from_schemes(schemes)
    assert pfi is None
    assert source is schemes[0]


def test_extractors_empty_input_are_explicitly_empty():
    assert extract_stage_per_visit([]) == {}
    assert extract_biomarkers([]) == []
    assert extract_biomarkers_meta([])["brca_state"] == "NoRecord"
    assert extract_biomarkers_meta([])["tested_markers"] == []
    assert extract_histology([])["code"] is None
    assert extract_response_to_last_platinum([]) is None


def test_cycle_count_uses_unique_injection_dates():
    visits = [{"onk_sl_id": 1, "inj_dates": {date(2024,1,1)}},
              {"onk_sl_id": 2, "inj_dates": {date(2024,1,1), date(2024,1,12)}}]
    assert _count_cycles([1,2], visits) == 2


def test_morphology_crosscheck_is_informational_only():
    rows = [{"morphology_code": "8382/3"}]
    result = extract_histology(rows)
    assert result["code"] == "8382/3"
    assert result["classification_crosscheck"]["system"] == "WHO"
    assert result["classification_crosscheck"]["informational_only"] is True


def test_aggregate_cases_does_not_substitute_next_scheme_start_for_progression():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [
        {
            "npolis": "SYNTHETIC-001", "onk_sl_id": "visit-platinum",
            "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
            "date_inj": "2024-01-26", "mnn": "Карбоплатин",
            "code_sh": "SH001", "lek_tip_l": "1",
        },
        {
            "npolis": "SYNTHETIC-001", "onk_sl_id": "visit-nonplatinum",
            "date_z_1": "2024-02-15", "date_z_2": "2024-03-15",
            "date_inj": "2024-02-15", "mnn": "Паклитаксел",
            "code_sh": "SH002", "lek_tip_l": "2",
        },
    ]
    result = aggregate_cases(rows)
    assert result is not None
    assert result["relapse"]["platinumFreeInterval"] is None
    assert result["relapse"]["platinumFreeIntervalProxy"] == 0
    assert result["relapse"]["typeProxy"] == "PlatinumResistant"
    assert result["relapse"]["type"] is None
    assert result["_meta"]["pfi_diagnosis"] == "pfi_endpoints_not_verified"
    assert result["_meta"]["pfi_calculation"]["start_date"] == "2024-01-26"
    assert result["_meta"]["pfi_calculation"]["progression_date"] is None
    assert result["_meta"]["pfi_calculation"]["status"] == "UNKNOWN"
    assert result["_meta"]["response_assessment"]["status"] == "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT"
    assert "progression_date" in result["_meta"]["missing_fields"]
    assert "last_platinum_administration_date" not in result["_meta"]["missing_fields"]
    assert result["relapse"]["platinumFreeInterval"] is None


def test_pfi_start_date_remains_missing_when_platinum_has_no_administration_date():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [{
        "npolis": "SYNTHETIC-003", "onk_sl_id": "visit-platinum-no-date",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": None, "mnn": "Карбоплатин",
        "code_sh": "SH001", "lek_tip_l": "1",
    }]
    result = aggregate_cases(rows)
    assert result is not None
    calculation = result["_meta"]["pfi_calculation"]
    assert calculation["start_date"] is None
    assert calculation["progression_date"] is None
    assert calculation["status"] == "UNKNOWN"
    assert "last_platinum_administration_date" in calculation["missing_fields"]
    assert "progression_date" in calculation["missing_fields"]


def test_prr_enrichment_preserves_unknown_pfi_fields():
    from pipeline.cpg_aggregator import enrich_pipeline

    pipeline = {
        "patientId": "SYNTHETIC-002",
        "histology": {"code": None, "grade": None},
        "response_to_last_platinum": None,
        "_meta": {
            "pfi_calculation": {
                "status": "UNKNOWN",
                "missing_fields": ["progression_date"],
            }
        },
    }
    prr_data = {
        "SYNTHETIC-002": {
            "matched": True,
            "histology": {},
            "stage_at_diagnosis": {},
        }
    }
    enrich_pipeline(pipeline, prr_data)
    assert "progression_date" in pipeline["_meta"]["missing_fields"]
    assert "last_platinum_administration_date" not in pipeline["_meta"]["missing_fields"]


def test_platinum_history_is_unknown_when_no_platinum_is_observed_without_coverage_proof():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [{
        "npolis": "SYNTHETIC-HISTORY-UNKNOWN", "onk_sl_id": "visit-1",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": "2024-01-10", "mnn": "Паклитаксел",
        "code_sh": "SH001", "lek_tip_l": "1",
    }]
    result = aggregate_cases(rows)
    assert result is not None
    assert result["_meta"]["platinum_history"]["status"] == "UNKNOWN"


def test_platinum_history_is_present_when_platinum_scheme_is_observed():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [{
        "npolis": "SYNTHETIC-HISTORY-PRESENT", "onk_sl_id": "visit-1",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": "2024-01-10", "mnn": "Карбоплатин",
        "code_sh": "SH001", "lek_tip_l": "1",
    }]
    result = aggregate_cases(rows)
    assert result is not None
    assert result["_meta"]["platinum_history"]["status"] == "PRESENT"


def test_platinum_history_absent_requires_verified_lifetime_coverage():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [{
        "npolis": "SYNTHETIC-HISTORY-ABSENT", "onk_sl_id": "visit-1",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": "2024-01-10", "mnn": "Паклитаксел",
        "code_sh": "SH001", "lek_tip_l": "1",
    }]
    incomplete = aggregate_cases(rows, history_completeness={
        "verified": True, "status": "COMPLETE", "scope": "episode",
        "source": "synthetic",
    })
    assert incomplete is not None
    assert incomplete["_meta"]["platinum_history"]["status"] == "UNKNOWN"

    complete = aggregate_cases(rows, history_completeness={
        "verified": True, "status": "COMPLETE", "scope": "lifetime",
        "source": "экспертно подтверждённая полная история",
    })
    assert complete is not None
    assert complete["_meta"]["platinum_history"]["status"] == "ABSENT"


def test_pfi_diagnosis_does_not_claim_no_platinum_when_history_is_unknown():
    from pipeline.cpg_aggregator import _pfi_diagnosis

    schemes = [{"has_platinum": False}]
    assert _pfi_diagnosis(
        schemes, {"status": "UNKNOWN"}
    ) == "platinum_history_not_verified"
    assert _pfi_diagnosis(
        schemes, {"status": "ABSENT"}
    ) == "no_platinum_in_history"
    assert _pfi_diagnosis(
        [{"has_platinum": True}], {"status": "PRESENT"}
    ) == "pfi_endpoints_not_verified"


def test_response_is_not_taken_from_unlinked_generic_fields():
    from pipeline.cpg_aggregator import extract_response_to_last_platinum

    schemes = [{"start": date(2024, 1, 1), "has_platinum": True}]
    rows = [
        {"response": "CompleteResponse"},
        {"recist_response": "PartialResponse"},
        {"response_to_last_platinum": "CompleteResponse"},
    ]
    assert extract_response_to_last_platinum(rows, schemes) is None


def test_response_requires_explicit_link_to_latest_platinum_scheme():
    from pipeline.cpg_aggregator import extract_response_to_last_platinum

    schemes = [
        {"start": date(2023, 1, 1), "has_platinum": True},
        {"start": date(2024, 1, 1), "has_platinum": True},
    ]
    rows = [
        {
            "response_to_last_platinum": "PartialResponse",
            "response_platinum_scheme_start": "2023-01-01",
            "response_assessment_date": "2023-03-01",
        },
        {
            "response_to_last_platinum": "CompleteResponse",
            "response_platinum_scheme_start": "2024-01-01",
            "response_assessment_date": "2024-03-01",
        },
    ]
    assert extract_response_to_last_platinum(rows, schemes) == "CompleteResponse"


def test_first_line_response_is_linked_to_first_line_platinum_not_later_relapse():
    schemes = [
        {"start": date(2020, 1, 1), "has_platinum": True, "lines": [1]},
        {"start": date(2023, 1, 1), "has_platinum": True, "lines": [2]},
    ]
    rows = [
        {
            "response": "PartialResponse",
            "response_platinum_scheme_start": "2020-01-01",
            "response_assessment_date": "2020-04-01",
        },
        {
            "response": "CompleteResponse",
            "response_platinum_scheme_start": "2023-01-01",
            "response_assessment_date": "2023-04-01",
        },
    ]
    assert extract_response_to_first_line(rows, schemes) == "PartialResponse"
    assert extract_response_to_last_platinum(rows, schemes) == "CompleteResponse"


def test_first_line_response_is_unknown_without_explicit_first_line_link():
    schemes = [
        {"start": date(2020, 1, 1), "has_platinum": True, "lines": [1]},
        {"start": date(2023, 1, 1), "has_platinum": True, "lines": [2]},
    ]
    rows = [{
        "response": "CompleteResponse",
        "response_platinum_scheme_start": "2023-01-01",
        "response_assessment_date": "2023-04-01",
    }]
    assert extract_response_to_first_line(rows, schemes) is None


def test_maintenance_flag_is_propagated_only_when_explicit_and_consistent():
    from pipeline.cpg_aggregator import aggregate_cases

    common = {
        "npolis": "SYNTHETIC-MAINTENANCE",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-10",
        "date_inj": "2024-01-05", "mnn": "Олапариб", "code_sh": "SH001",
    }
    explicit = aggregate_cases([
        {**common, "onk_sl_id": "v1", "is_maintenance": True},
        {**common, "onk_sl_id": "v2", "date_z_1": "2024-01-11",
         "date_z_2": "2024-01-20", "date_inj": "2024-01-15",
         "is_maintenance": True},
    ])
    assert explicit is not None
    assert explicit["_meta"]["schemes"][0]["is_maintenance"] is True

    conflict = aggregate_cases([
        {**common, "onk_sl_id": "v1", "is_maintenance": True},
        {**common, "onk_sl_id": "v2", "date_z_1": "2024-01-11",
         "date_z_2": "2024-01-20", "date_inj": "2024-01-15",
         "is_maintenance": False},
    ])
    assert conflict is not None
    assert conflict["_meta"]["schemes"][0]["is_maintenance"] is None


def test_visit_date_bounds_are_aggregated_independently_of_row_order():
    from pipeline.cpg_aggregator import _collect_visits

    rows = [
        {"onk_sl_id": "same-visit", "date_z_1": "2024-01-05",
         "date_z_2": "2024-01-20", "mnn": "Карбоплатин"},
        {"onk_sl_id": "same-visit", "date_z_1": "2024-01-01",
         "date_z_2": "2024-01-31", "mnn": "Карбоплатин"},
    ]
    visit = _collect_visits(rows)[0]
    assert visit["date_start"] == date(2024, 1, 1)
    assert visit["date_end"] == date(2024, 1, 31)


def test_scheme_retains_actual_administration_dates_separately_from_case_dates():
    from pipeline.cpg_aggregator import aggregate_cases

    rows = [
        {"npolis": "SYNTHETIC-INJ-001", "onk_sl_id": "visit-a",
         "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
         "date_inj": "2024-01-26", "mnn": "Карбоплатин", "code_sh": "SH001"},
        {"npolis": "SYNTHETIC-INJ-001", "onk_sl_id": "visit-b",
         "date_z_1": "2024-02-01", "date_z_2": "2024-02-28",
         "date_inj": "2024-02-23", "mnn": "Карбоплатин", "code_sh": "SH001"},
    ]
    result = aggregate_cases(rows)
    assert result is not None
    scheme = result["_meta"]["schemes"][0]
    assert scheme["start"] == "2024-01-01"
    assert scheme["end"] == "2024-02-28"
    assert scheme["administration_dates"] == ["2024-01-26", "2024-02-23"]
    assert scheme["last_administration_date"] == "2024-02-23"


def test_prr_progression_event_only_gets_temporal_candidate_not_confirmed_link():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    events = [{
        "source_record_id": 17,
        "id_diagnoz": 901,
        "date_detected": "2024-06-01",
        "event_category_candidate": "progression_candidate",
    }]
    schemes = [
        {"has_platinum": True, "last_administration_date": "2024-03-15"},
        {"has_platinum": False, "last_administration_date": None},
    ]
    result = match_prr_events_to_platinum_schemes(events, schemes)
    assert result[0]["link_status"] == "unresolved_missing_diagnosis_crosswalk"
    assert result[0]["temporal_platinum_candidates"] == [
        {"scheme_index": 0, "last_administration_date": "2024-03-15"}
    ]
    assert result[0]["rss_diagnosis_id_available"] is False
    assert result[0]["eligible_as_pfi_progression_endpoint"] is False


def test_prr_event_before_platinum_administration_is_not_temporal_candidate():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{"date_detected": "2024-01-01", "event_category_candidate": "progression_candidate"}],
        [{"has_platinum": True, "last_administration_date": "2024-02-01"}],
    )
    assert result[0]["link_status"] == "unresolved_no_prior_platinum_administration_date"
    assert result[0]["temporal_platinum_candidates"] == []


def test_recurrence_event_is_not_used_as_pfi_progression_endpoint():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{"date_detected": "2024-06-01", "event_category_candidate": "recurrence_candidate"}],
        [{"has_platinum": True, "last_administration_date": "2024-03-15"}],
    )
    assert result[0]["link_status"] == "not_progression_candidate"
    assert result[0]["eligible_as_pfi_progression_endpoint"] is False


def test_enrich_pipeline_exposes_unresolved_prr_event_linkage():
    from pipeline.cpg_aggregator import enrich_pipeline

    pipeline = {
        "patientId": "P1",
        "histology": {},
        "response_to_last_platinum": None,
        "_meta": {
            "schemes": [{
                "has_platinum": True,
                "last_administration_date": "2024-03-15",
            }],
        },
    }
    prr_data = {
        "P1": {
            "matched": True,
            "histology": {},
            "stage_at_diagnosis": {},
            "sost_opuh_proc": [{
                "source_record_id": 7,
                "id_diagnoz": 100,
                "date_detected": "2024-06-01",
                "event_category_candidate": "progression_candidate",
            }],
        },
    }
    enrich_pipeline(pipeline, prr_data)
    linkage = pipeline["_meta"]["prr_event_linkage"]
    assert len(linkage) == 1
    assert linkage[0]["link_status"] == "unresolved_missing_diagnosis_crosswalk"
    assert linkage[0]["eligible_as_pfi_progression_endpoint"] is False


def test_brca_codes_are_interpreted_only_when_result_received():
    rows = [
        {
            "diag_tip": "2", "diag_code": "12", "diag_rslt": "25",
            "rec_rslt": "1", "igh_marker": "BRCA",
            "igh_result": "+", "igh_result_name": "Наличие мутаций в генах BRCA",
            "diag_date": "2020-01-10",
        },
        {
            "diag_tip": "2", "diag_code": "12", "diag_rslt": "26",
            "rec_rslt": "0", "igh_marker": "BRCA",
            "igh_result": "-", "igh_result_name": "Отсутствие мутаций в генах BRCA",
            "diag_date": "2020-01-11",
        },
    ]
    biomarkers = extract_biomarkers(rows)
    assert len(biomarkers) == 1
    assert biomarkers[0]["gene"] == "BRCA"
    assert biomarkers[0]["status"] == "Mutated"
    assert biomarkers[0]["ontology"] is None
    meta = extract_biomarkers_meta(rows)
    assert meta["brca_state"] == "PerformedPositive"
    assert meta["brca_source_code"] == "25"
    assert meta["brca_result_source_field"] == "B_DIAG.DIAG_RSLT"
    assert meta["brca_result_dictionary"] == "N011"
    assert meta["brca_received_flag"] == "1"


def test_brca_without_received_result_is_not_negative():
    rows = [{
        "diag_tip": "2", "diag_code": "12", "diag_rslt": "26",
        "rec_rslt": "0", "igh_marker": "BRCA",
        "igh_result": "-", "igh_result_name": "Отсутствие мутаций в генах BRCA",
        "diag_date": "2019-01-01",
    }]
    assert extract_biomarkers(rows) == []
    assert extract_biomarkers_meta(rows)["brca_state"] == "PerformedNoResult"


def test_conflicting_received_brca_results_are_not_resolved_by_preference():
    base = {
        "diag_tip": "2", "diag_code": "12", "rec_rslt": "1",
        "igh_marker": "BRCA", "igh_result_name": "Результат BRCA",
    }
    rows = [
        {**base, "diag_rslt": "25", "igh_result": "+", "diag_date": "2020-02-01"},
        {**base, "diag_rslt": "26", "igh_result": "-", "diag_date": "2020-02-01"},
    ]
    assert extract_biomarkers(rows) == []
    assert extract_biomarkers_meta(rows)["brca_state"] == "ConflictingResults"


def test_brca_duplicate_same_day_same_result_is_deduplicated():
    row = {
        "diag_tip": "2", "diag_code": "12", "diag_rslt": "26",
        "rec_rslt": "1", "igh_marker": "BRCA", "igh_result": "-",
        "igh_result_name": "Отсутствие мутаций в генах BRCA",
        "diag_date": "2020-02-15",
    }
    biomarkers = extract_biomarkers([row, dict(row)])
    assert len(biomarkers) == 1
    assert biomarkers[0]["status"] == "WildType"


def test_generic_brca_marker_matches_combined_brca1_or_brca2_rule_without_gene_relabeling():
    from pipeline.cpg_checker import _biomarker_matches_requirement, _gene_matches
    assert _biomarker_matches_requirement("BRCA", ["BRCA1", "BRCA2"])
    assert not _biomarker_matches_requirement("BRCA", ["BRCA1"])
    assert not _gene_matches("BRCA", ["BRCA1", "BRCA2"])
    assert _gene_matches("BRCA1", ["BRCA1", "BRCA2"])
    assert _gene_matches("BRCA2", ["BRCA1", "BRCA2"])


def test_latest_dated_brca_result_is_used_when_history_changes():
    base = {
        "diag_tip": "2", "diag_code": "12", "rec_rslt": "1",
        "igh_marker": "BRCA", "igh_result_name": "Результат BRCA",
    }
    rows = [
        {**base, "diag_rslt": "25", "igh_result": "+", "diag_date": "2019-01-01"},
        {**base, "diag_rslt": "26", "igh_result": "-", "diag_date": "2020-01-01"},
    ]
    biomarkers = extract_biomarkers(rows)
    assert len(biomarkers) == 1
    assert biomarkers[0]["status"] == "WildType"
    assert extract_biomarkers_meta(rows)["brca_state"] == "PerformedNegative"


def test_prr_event_links_only_with_explicit_matching_diagnosis_crosswalk():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{
            "source_record_id": 21,
            "id_diagnoz": 901,
            "date_detected": "2024-06-01",
            "event_category_candidate": "progression_candidate",
        }],
        [{
            "has_platinum": True,
            "last_administration_date": "2024-03-15",
            "prr_diagnosis_id": "901",
        }],
    )[0]

    assert result["link_status"] == "linked_by_explicit_diagnosis_id_pending_validation"
    assert result["rss_diagnosis_id_available"] is True
    assert result["diagnosis_id_matches"] == [{
        "scheme_index": 0,
        "last_administration_date": "2024-03-15",
    }]
    # An ID match is provenance, not clinical adjudication.
    assert result["eligible_as_pfi_progression_endpoint"] is False
    assert result["requires_expert_validation"] is True


def test_prr_event_does_not_link_when_explicit_diagnosis_ids_differ():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{
            "id_diagnoz": 901,
            "date_detected": "2024-06-01",
            "event_category_candidate": "progression_candidate",
        }],
        [{
            "has_platinum": True,
            "last_administration_date": "2024-03-15",
            "prr_diagnosis_id": 902,
        }],
    )[0]

    assert result["link_status"] == "unresolved_no_matching_diagnosis_crosswalk"
    assert result["diagnosis_id_matches"] == []
    assert result["eligible_as_pfi_progression_endpoint"] is False


def test_prr_progression_event_for_non_c56_diagnosis_is_not_a_candidate_link():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{
            "id_diagnoz": 202,
            "date_detected": "2024-06-01",
            "event_category_candidate": "progression_candidate",
            "c56_diagnosis_linkage": {
                "status": "not_linked_to_c56_diagnosis",
                "prr_diagnosis_id": 202,
                "scope": "PRR_internal_only",
            },
        }],
        [{"has_platinum": True, "last_administration_date": "2024-03-15"}],
    )[0]

    assert result["link_status"] == "not_linked_to_c56_diagnosis"
    assert result["temporal_platinum_candidates"] == []
    assert result["eligible_as_pfi_progression_endpoint"] is False


def test_prr_progression_event_without_diagnosis_id_remains_unresolved():
    from pipeline.cpg_aggregator import match_prr_events_to_platinum_schemes

    result = match_prr_events_to_platinum_schemes(
        [{
            "date_detected": "2024-06-01",
            "event_category_candidate": "progression_candidate",
            "c56_diagnosis_linkage": {
                "status": "unresolved_missing_prr_diagnosis_id",
                "scope": "PRR_internal_only",
            },
        }],
        [{"has_platinum": True, "last_administration_date": "2024-03-15"}],
    )[0]

    assert result["link_status"] == "unresolved_missing_prr_diagnosis_link"
    assert result["eligible_as_pfi_progression_endpoint"] is False


def test_response_diagnostics_explain_missing_source_evidence_without_proxy_inference():
    from pipeline.cpg_aggregator import diagnose_response_evidence

    schemes = [{"start": date(2024, 1, 1), "has_platinum": True}]
    result = diagnose_response_evidence(
        [{"diag_rslt": "positive", "rec_rslt": 1, "response": "CompleteResponse"}],
        schemes,
        None,
    )
    assert result["status"] == "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT"
    assert result["value_available"] is False
    assert result["explicit_response_rows"] == 0
    assert result["source_schema"]["RSS"]["excluded_as_RECIST_proxies"]["rec_rslt"]
    assert result["clinical_interpretation"] == "not_performed"


def test_response_diagnostics_mark_explicit_but_unlinked_response():
    from pipeline.cpg_aggregator import diagnose_response_evidence

    schemes = [{"start": date(2024, 1, 1), "has_platinum": True}]
    result = diagnose_response_evidence(
        [{"response_to_last_platinum": "PartialResponse"}], schemes, None
    )
    assert result["status"] == "EXPLICIT_RESPONSE_PRESENT_BUT_NOT_LINKED"
    assert result["explicit_unlinked_rows"] == 1


def test_response_diagnostics_accept_only_explicitly_linked_response():
    from pipeline.cpg_aggregator import diagnose_response_evidence

    schemes = [{"start": date(2024, 1, 1), "has_platinum": True}]
    rows = [{
        "response_to_last_platinum": "PartialResponse",
        "response_platinum_scheme_start": "2024-01-01",
        "response_assessment_date": "2024-04-01",
    }]
    result = diagnose_response_evidence(rows, schemes, "PartialResponse")
    assert result["status"] == "EXPLICITLY_LINKED_RESPONSE_AVAILABLE"
    assert result["explicit_linked_rows"] == 1
    assert result["value_available"] is True



def test_clinical_timeline_preserves_distinct_source_date_semantics():
    rows = [
        {"onk_sl_id": "rss-visit-1", "date_inj": "2024-03-15",
         "mnn": "Карбоплатин", "diag_date": "2024-04-01",
         "diag_tip": "2", "diag_code": "X", "diag_rslt": "1", "rec_rslt": "1"},
        # Duplicate caused by a flattened join must not duplicate the event.
        {"onk_sl_id": "rss-visit-1", "date_inj": "2024-03-15",
         "mnn": "Карбоплатин", "diag_date": "2024-04-01",
         "diag_tip": "2", "diag_code": "X", "diag_rslt": "1", "rec_rslt": "1"},
    ]
    prr = {
        "ximio_therapy": [{
            "id_ximio_therapy": 5, "id_diagnoz": 9,
            "date_start": "2024-02-01", "date_end": "2024-03-01",
            "type_code": "2", "type_name": "вид курса",
            "c56_diagnosis_linkage": {"status": "linked_to_c56_diagnosis"},
        }],
        "sost_opuh_proc": [{
            "source_record_id": 7, "id_diagnoz": 9,
            "date_detected": "2024-05-01", "event_category_candidate": "progression_candidate",
            "c56_diagnosis_linkage": {"status": "linked_to_c56_diagnosis"},
        }],
    }
    timeline = build_clinical_timeline(rows, [], prr)
    types = [e["event_type"] for e in timeline["events"]]
    assert types.count("PLATINUM_ADMINISTRATION") == 1
    assert types.count("DIAGNOSTIC_TEST_RESULT") == 1
    assert types.count("PRR_CHEMOTHERAPY_COURSE_START") == 1
    assert types.count("PRR_CHEMOTHERAPY_COURSE_END") == 1
    tumor = next(e for e in timeline["events"] if e["event_type"] == "TUMOR_STATUS_DETECTION")
    assert tumor["date_semantics"].startswith("PRR T_SOST_OPUH_PROC.D_REGIS")
    assert tumor["eligible_as_pfi_endpoint"] is False
    diagnostic = next(e for e in timeline["events"] if e["event_type"] == "DIAGNOSTIC_TEST_RESULT")
    assert "not_RECIST_response" in diagnostic["semantic_limits"]
    assert timeline["coverage"]["completeness"] == "UNKNOWN"
    assert timeline["unavailable_event_types"]["PROGRESSION_CONFIRMATION"]


def test_clinical_timeline_ignores_prr_events_not_linked_to_c56():
    prr = {
        "ximio_therapy": [{
            "id_ximio_therapy": 5, "date_start": "2024-02-01",
            "c56_diagnosis_linkage": {"status": "not_linked_to_c56_diagnosis"},
        }],
        "sost_opuh_proc": [{
            "source_record_id": 7, "date_detected": "2024-05-01",
            "c56_diagnosis_linkage": {"status": "unresolved_missing_prr_diagnosis_id"},
        }],
    }
    timeline = build_clinical_timeline([], [], prr)
    assert timeline["events"] == []


def test_aggregate_cases_exposes_timeline_without_claiming_complete_coverage():
    from pipeline.cpg_aggregator import aggregate_cases

    result = aggregate_cases([{
        "npolis": "SYNTHETIC-TIMELINE-001", "onk_sl_id": "visit-1",
        "date_z_1": "2024-01-01", "date_z_2": "2024-01-31",
        "date_inj": "2024-01-15", "mnn": "Карбоплатин", "code_sh": "SH001",
        "diag_date": "2024-02-01", "diag_tip": "2", "diag_code": "X",
        "diag_rslt": "1", "rec_rslt": "1",
    }])
    assert result is not None
    timeline = result["_meta"]["clinical_timeline"]
    assert timeline["status"] == "SOURCE_EVENT_INVENTORY_NOT_CLINICAL_ADJUDICATION"
    assert timeline["event_counts"]["PLATINUM_ADMINISTRATION"] == 1
    assert timeline["event_counts"]["DIAGNOSTIC_TEST_RESULT"] == 1
    assert timeline["coverage"]["completeness"] == "UNKNOWN"
    assert result["_meta"]["pfi_calculation"]["status"] == "UNKNOWN"


def test_clinical_timeline_deduplicates_by_lek_pr_source_id_not_drug_signature():
    from pipeline.cpg_aggregator import build_clinical_timeline

    rows = [
        {"lek_pr_id": 101, "onk_sl_id": "visit-1", "date_inj": "2024-03-15",
         "regnum": "001614", "mnn": "Олапариб", "mnn_resolution_status": "CASE_VARIANT"},
        # Same source record repeated by a diagnostic JOIN.
        {"lek_pr_id": 101, "onk_sl_id": "visit-1", "date_inj": "2024-03-15",
         "regnum": "001614", "mnn": "Олапариб", "mnn_resolution_status": "CASE_VARIANT"},
        # Separate source record, same visit/date/MNN: must remain separate.
        {"lek_pr_id": 102, "onk_sl_id": "visit-1", "date_inj": "2024-03-15",
         "regnum": "001614", "mnn": "Олапариб", "mnn_resolution_status": "CASE_VARIANT"},
    ]
    timeline = build_clinical_timeline(rows, [])
    drug_events = [e for e in timeline["events"] if e["source"]["table"] == "lek_pr"]
    assert len(drug_events) == 2
    assert {e["source"]["source_record_id"] for e in drug_events} == {101, 102}


def test_ambiguous_mnn_keeps_source_drug_event_without_inventing_platinum_class():
    from pipeline.cpg_aggregator import build_clinical_timeline

    rows = [{
        "lek_pr_id": 201, "onk_sl_id": "visit-2", "date_inj": "2024-03-15",
        "regnum": "001296", "mnn": None,
        "mnn_resolution_status": "AMBIGUOUS",
        "mnn_source_values": ["Вариант А", "Вариант Б"],
    }]
    timeline = build_clinical_timeline(rows, [])
    drug_events = [e for e in timeline["events"] if e["source"]["table"] == "lek_pr"]
    assert len(drug_events) == 1
    assert drug_events[0]["event_type"] == "DRUG_ADMINISTRATION"
    assert drug_events[0]["source"]["drug_mnn"] is None
    assert drug_events[0]["source"]["mnn_resolution_status"] == "AMBIGUOUS"


def test_collect_visits_uses_line_only_for_usl_tip_2():
    from pipeline.cpg_aggregator import _collect_visits

    rows = [
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "date_z_2": "2024-01-10",
         "mnn": "Олапариб", "code_sh": "SH134", "usl_tip": "1", "lek_tip_l": "3"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "date_z_2": "2024-01-10",
         "mnn": "Олапариб", "code_sh": "SH134", "usl_tip": 2, "lek_tip_l": "4"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "date_z_2": "2024-01-10",
         "mnn": "Олапариб", "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "0"},
    ]
    visits = _collect_visits(rows)
    assert visits[0]["lines"] == {4}


def test_collect_visits_normalizes_n015_lines_phases_and_unknown_values():
    from pipeline.cpg_aggregator import _collect_visits

    rows = [
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": 2, "lek_tip_l": code,
         "onk_usl_id": f"service-{code}", "line_name": f"source-{code}"}
        for code in range(9)
    ]
    rows.extend([
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": " 3 "},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": 3.0},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "9"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "bad"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": None},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "1", "lek_tip_l": "1"},
    ])

    visit = _collect_visits(rows)[0]
    assert visit["lines"] == {1, 2, 3, 4}
    assert visit["therapy_phases"] == {5, 6, 7, 8}
    assert visit["n015_unknown_values"] == {"9", "bad"}
    evidence = list(visit["n015_evidence"])
    assert any(item[1:4] == ("0", "int", "UNSPECIFIED") for item in evidence)
    assert any(item[1] == " 3 " and item[3] == "LINE" for item in evidence)
    assert any(item[1:4] == ("3.0", "float", "LINE") for item in evidence)
    assert any(item[1] == "9" and item[3] == "UNKNOWN_CODE" for item in evidence)
    assert any(item[0] == "1" and item[3] == "OUT_OF_SCOPE_USL_TIP" for item in evidence)
    assert any(item[6] == "service-5" and item[7] == "source-5" for item in evidence)


def test_collect_visits_preserves_missing_and_phase_evidence_from_multiple_services():
    from pipeline.cpg_aggregator import _collect_visits

    rows = [
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "5"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "6"},
        {"onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
         "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "  "},
    ]
    visit = _collect_visits(rows)[0]
    assert visit["lines"] == set()
    assert visit["therapy_phases"] == {5, 6}
    assert any(item[3] == "MISSING" and item[1] == "  " for item in visit["n015_evidence"])


def test_n015_code_four_keeps_registry_label():
    from pipeline.cpg_aggregator import N015_LABELS, _collect_visits

    visit = _collect_visits([{
        "onk_sl_id": "v1", "date_z_1": "2024-01-01", "mnn": "Олапариб",
        "code_sh": "SH134", "usl_tip": "2", "lek_tip_l": "4",
    }])[0]
    assert N015_LABELS[4] == "Линия после третьей"
    assert visit["lines"] == {4}
    assert visit["therapy_phases"] == set()


def _scheme_visit(visit_id, line_codes, start, end):
    from datetime import date
    return {
        "onk_sl_id": visit_id,
        "date_start": date.fromisoformat(start),
        "date_end": date.fromisoformat(end),
        "mnn": {"Олапариб"},
        "code_sh": {"sh134"},
        "lines": set(line_codes),
        "n_inj": 1,
        "inj_dates": {date.fromisoformat(start)},
        "maintenance_flags": set(),
        "code_mo": None,
        "mo_name": None,
        "mo_name_full": None,
    }


def test_grouping_does_not_merge_visits_with_different_explicit_lines():
    from pipeline.cpg_aggregator import group_into_schemes

    visits = [
        _scheme_visit("v1", {3}, "2024-01-01", "2024-01-30"),
        _scheme_visit("v2", {4}, "2024-02-01", "2024-03-01"),
    ]
    schemes = group_into_schemes(visits)
    assert len(schemes) == 2
    assert [s["lines"] for s in schemes] == [[3], [4]]


def test_grouping_does_not_merge_known_line_with_missing_line():
    from pipeline.cpg_aggregator import group_into_schemes

    visits = [
        _scheme_visit("v1", {3}, "2024-01-01", "2024-01-30"),
        _scheme_visit("v2", set(), "2024-02-01", "2024-03-01"),
    ]
    assert len(group_into_schemes(visits)) == 2


def test_grouping_still_merges_visits_with_same_line():
    from pipeline.cpg_aggregator import group_into_schemes

    visits = [
        _scheme_visit("v1", {3}, "2024-01-01", "2024-01-30"),
        _scheme_visit("v2", {3}, "2024-02-01", "2024-03-01"),
    ]
    schemes = group_into_schemes(visits)
    assert len(schemes) == 1
    assert schemes[0]["lines"] == [3]
    assert schemes[0]["visits"] == ["v1", "v2"]


def test_grouping_still_merges_when_both_visits_have_no_line_evidence():
    from pipeline.cpg_aggregator import group_into_schemes

    visits = [
        _scheme_visit("v1", set(), "2024-01-01", "2024-01-30"),
        _scheme_visit("v2", set(), "2024-02-01", "2024-03-01"),
    ]
    assert len(group_into_schemes(visits)) == 1


def test_grouping_keeps_distinct_explicit_therapy_phases_separate():
    from pipeline.cpg_aggregator import group_into_schemes

    first = _scheme_visit("v1", set(), "2024-01-01", "2024-01-30")
    second = _scheme_visit("v2", set(), "2024-02-01", "2024-03-01")
    first["therapy_phases"] = {5}
    second["therapy_phases"] = {6}
    schemes = group_into_schemes([first, second])
    assert len(schemes) == 2
    assert [s["therapy_phases"] for s in schemes] == [[5], [6]]
    assert schemes[0]["therapy_phase_labels"] == ["Неоадъювантная"]


def test_grouping_merges_visits_with_the_same_explicit_therapy_phase():
    from pipeline.cpg_aggregator import group_into_schemes

    first = _scheme_visit("v1", set(), "2024-01-01", "2024-01-30")
    second = _scheme_visit("v2", set(), "2024-02-01", "2024-03-01")
    first["therapy_phases"] = {8}
    second["therapy_phases"] = {8}
    schemes = group_into_schemes([first, second])
    assert len(schemes) == 1
    assert schemes[0]["therapy_phases"] == [8]
    assert schemes[0]["therapy_phase_labels"] == ["Периоперационная (после хирургического лечения)"]
