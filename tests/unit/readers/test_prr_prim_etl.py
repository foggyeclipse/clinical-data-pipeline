from pipeline.cpg_prr_reader import _parse_ximio


def test_prim_etl_is_preserved_as_raw_prr_classification_without_semantic_inference():
    parsed = _parse_ximio([{
        "ID_NUM_PATIENT": 7,
        "ID_XIMIO_THERAPY": 101,
        "ID_NUM_DIAGNOZ": 55,
        "ДИАГНОЗ: КОД МКБ-10": "C56",
        "D_XIMIO_THERAPY": "2020-01-10",
        "D_END_THERAPY": "2020-02-20",
        "PRIM_ETL: КОД": 3,
        "PRIM_ETL: НАИМЕНОВАНИЕ": "sample dictionary label",
        "WID_XIMIO_THERAPY: КОД": 1,
        "WID_XIMIO_THERAPY: НАИМЕНОВАНИЕ": "chemotherapy",
    }])
    event = parsed[7][0]
    assert event["prim_etl_code"] == "3"
    assert event["prim_etl_name"] == "sample dictionary label"
    assert "is_maintenance" not in event


def test_prim_etl_remains_empty_when_column_is_not_in_export():
    parsed = _parse_ximio([{
        "ID_NUM_PATIENT": 7,
        "ID_XIMIO_THERAPY": 101,
    }])
    assert parsed[7][0]["prim_etl_code"] == ""
    assert parsed[7][0]["prim_etl_name"] is None
