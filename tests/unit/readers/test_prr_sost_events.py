from pipeline.cpg_prr_reader import _parse_sost


def test_sost_parser_preserves_both_legacy_and_current_codes_and_provenance():
    rows = [{
        "ID": 10, "ID_NUM_PATIENT": 1, "ID_NUM_DIAGNOZ": 2,
        "ДИАГНОЗ: КОД МКБ-10": "C569", "D_REGIS": "2024-01-15",
        "CODE_SOST": 7, "CODE_SOST: НАИМЕНОВАНИЕ (до в.186)": "СТАБИЛИЗАЦИЯ ПРОЦЕССА",
        "SOST_OPUH_PROC": "00", "SOST_OPUH_PROC: НАИМЕНОВАНИЕ": "НЕТ СВЕДЕНИЙ",
    }]
    event = _parse_sost(rows)[1][0]
    assert event["code_sost"] == "7"
    assert event["sost_opuh_proc"] == "00"
    assert event["old_code_candidate"] == "stabilization_record"
    assert event["new_code_candidate"] == "unknown_state"
    assert event["event_category_candidate"] == "stabilization_record"
    assert event["date_detected"] == "2024-01-15"
    assert event["id_diagnoz"] == 2
    assert event["provenance"]["date_semantics"] == "Дата обнаружения"
    assert event["requires_expert_validation"] is True


def test_sost_parser_marks_progression_and_recurrence_separately():
    rows = [
        {"ID_NUM_PATIENT": 1, "D_REGIS": "2024-01-15", "CODE_SOST": "10", "SOST_OPUH_PROC": None},
        {"ID_NUM_PATIENT": 1, "D_REGIS": "2024-02-15", "CODE_SOST": "11", "SOST_OPUH_PROC": None},
        {"ID_NUM_PATIENT": 1, "D_REGIS": "2024-03-15", "CODE_SOST": None, "SOST_OPUH_PROC": "03"},
        {"ID_NUM_PATIENT": 1, "D_REGIS": "2024-04-15", "CODE_SOST": None, "SOST_OPUH_PROC": "09"},
    ]
    events = _parse_sost(rows)[1]
    assert [e["event_category_candidate"] for e in events] == [
        "progression_candidate", "recurrence_candidate",
        "recurrence_candidate", "progression_candidate",
    ]


def test_real_prr_export_retains_all_sost_source_codes_and_dates():
    from pathlib import Path
    from openpyxl import load_workbook
    from pipeline.cpg_prr_reader import _parse_sost, _read_sheet_as_dicts

    path = Path(__file__).parents[3] / "data" / "prr" / "prr_export.xlsx"
    if not path.exists():
        return
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        events_by_patient = _parse_sost(_read_sheet_as_dicts(workbook["T_SOST_OPUH_PROC"]))
    finally:
        workbook.close()
    events = [event for patient_events in events_by_patient.values() for event in patient_events]
    assert len(events) == 68
    assert len(events_by_patient) == 11
    assert all(event["id_diagnoz"] is not None for event in events)
    assert all(event["date_detected"] is not None for event in events)
    assert sum(bool(event["code_sost"] and event["sost_opuh_proc"]) for event in events) == 47
    assert sum(event["event_category_candidate"] == "progression_candidate" for event in events) == 23


def test_sost_event_is_linked_to_c56_only_through_prr_diagnosis_foreign_key():
    from pipeline.cpg_prr_reader import _annotate_c56_diagnosis_links

    events = [
        {"id_diagnoz": 101, "event_category_candidate": "progression_candidate"},
        {"id_diagnoz": 202, "event_category_candidate": "progression_candidate"},
        {"id_diagnoz": None, "event_category_candidate": "progression_candidate"},
    ]
    c56_diagnoses = [{"id_diagnoz": 101, "icd10": "C569"}]

    linked = _annotate_c56_diagnosis_links(
        events, c56_diagnoses, "T_SOST_OPUH_PROC"
    )

    assert linked[0]["c56_diagnosis_linkage"]["status"] == "linked_to_c56_diagnosis"
    assert linked[0]["c56_diagnosis_linkage"]["matched_c56_diagnosis_id"] == 101
    assert linked[1]["c56_diagnosis_linkage"]["status"] == "not_linked_to_c56_diagnosis"
    assert linked[2]["c56_diagnosis_linkage"]["status"] == "unresolved_missing_prr_diagnosis_id"
    assert linked[0]["c56_diagnosis_linkage"]["scope"] == "PRR_internal_only"
