from pipeline.cpg_batch import _summarize_rule_gaps


def test_rule_gap_summary_separates_blocking_fields_and_unknown_applicability():
    schemes = [
        {"all_checks": [
            {"result": "INSUFFICIENT", "missing_fields": ["response_to_last_platinum"]},
            {"result": "APPLICABILITY_UNKNOWN",
             "applicability_missing_fields": ["maintenance_status"]},
            {"result": "NO_MATCH", "missing_fields": []},
        ]},
        {"all_checks": [
            {"result": "INSUFFICIENT", "missing_fields": ["response_to_last_platinum", "histology.grade"]},
            {"result": "APPLICABILITY_UNKNOWN",
             "applicability_missing_fields": ["maintenance_status"]},
        ]},
    ]
    blocking, unknown = _summarize_rule_gaps(schemes)
    assert blocking == ["histology.grade", "response_to_last_platinum"]
    assert unknown == ["maintenance_status"]


def test_rule_gap_summary_handles_missing_checks():
    assert _summarize_rule_gaps([{}, {"all_checks": None}]) == ([], [])
