from pathlib import Path

from pipeline.cpg_prr_reader import _parse_ximio, load_prr


def test_parse_ximio_preserves_dates_diagnosis_and_classification_without_drug_inference():
    rows = [{
        "ID_NUM_PATIENT": 17,
        "ID_XIMIO_THERAPY": 101,
        "ID_NUM_DIAGNOZ": 202,
        "ДИАГНОЗ: КОД МКБ-10": "C569",
        "D_XIMIO_THERAPY": "2024-01-10",
        "D_END_THERAPY": "2024-01-10",
        "WID_XIMIO_THERAPY: КОД": "2",
        "WID_XIMIO_THERAPY: НАИМЕНОВАНИЕ": "АДЪЮВАНТНАЯ",
        "TYPE_STAZ_XIM: КОД": "4",
        "TYPE_STAZ_XIM: НАИМЕНОВАНИЕ": "ДНЕВНОЙ СТАЦИОНАР",
    }]
    parsed = _parse_ximio(rows)
    event = parsed[17][0]
    assert event["id_diagnoz"] == 202
    assert event["icd10"] == "C569"
    assert event["date_start"] == "2024-01-10"
    assert event["date_end"] == "2024-01-10"
    assert event["type_code"] == "2"
    assert event["type_name"] == "АДЪЮВАНТНАЯ"
    assert event["station_code"] == "4"
    assert "drug" not in event
    assert event["source"] == "ПРР:T_XIMIO_THERAPY"


def test_parse_ximio_sorts_events_chronologically():
    rows = [
        {"ID_NUM_PATIENT": 17, "ID_XIMIO_THERAPY": 2, "D_XIMIO_THERAPY": "2024-02-01"},
        {"ID_NUM_PATIENT": 17, "ID_XIMIO_THERAPY": 1, "D_XIMIO_THERAPY": "2024-01-01"},
    ]
    assert [x["id_ximio_therapy"] for x in _parse_ximio(rows)[17]] == [1, 2]


def test_real_prr_export_loads_chemotherapy_events_without_claiming_drug_composition():
    path = Path(__file__).parents[3] / "data" / "prr" / "prr_export.xlsx"
    if not path.exists():
        return
    data = load_prr(path)
    assert len(data) == 21
    events = [event for patient in data.values() for event in patient["ximio_therapy"]]
    assert len(events) == 710
    assert len({event["id_diagnoz"] for event in events if event["id_diagnoz"] is not None}) > 1
    assert all("drug" not in event for event in events)
