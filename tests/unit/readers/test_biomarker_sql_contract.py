from pipeline.cpg_db_reader import SQL_PATIENT_FULL


def test_igh_dictionary_joins_are_scoped_by_diag_tip_and_marker_id():
    sql = " ".join(SQL_PATIENT_FULL.split())
    assert "bd.diag_tip = '2'" in sql
    assert "n011.id_igh = n010.id_igh" in sql
    assert "bd.diag_rslt::text = n011.id_r_i::text" in sql
    assert "n011.id_r_i AS igh_result_code" in sql
    assert "bd.rec_rslt AS rec_rslt" in sql


def test_drug_dictionary_is_resolved_without_join_multiplication():
    sql = " ".join(SQL_PATIENT_FULL.split())
    assert "lp.id AS lek_pr_id" in sql
    assert "LEFT JOIN LATERAL" in sql
    assert "n020_resolved.mnn_resolution_status" in sql
    assert "n020_resolved.n020_source_records" in sql
    assert "JSONB_BUILD_OBJECT" in sql
    assert "ARRAY_AGG(DISTINCT TRIM(n.mnn) ORDER BY TRIM(n.mnn))" in sql
    assert "COUNT(DISTINCT LOWER(TRIM(n.mnn)))" in sql
    assert "LEFT JOIN n020 ON" not in sql
    assert "n.datebeg <=" not in sql.lower()
    assert "n.dateend >=" not in sql.lower()
