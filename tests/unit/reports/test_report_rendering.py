from pathlib import Path

from pipeline.cpg_reports import write_batch_report, write_patient_report


def test_patient_report_renders_three_valued_verdicts_and_unknowns(tmp_path: Path):
    pipeline = {
        "diagnosis": {"icd10": "C56.9", "description": "Рак яичника"},
        "_meta": {"missing_fields": ["brca", "progression_date"]},
        "biomarkers": [],
        "_biomarkers_meta": {"brca_state": "NoRecord"},
    }
    result = {
        "history_verdict": "INSUFFICIENT_DATA",
        "last_scheme_verdict": "INSUFFICIENT_DATA",
        "history_reason": "Недостаточно данных для оценки",
        "last_scheme_reason": "Не подтверждён ответ",
        "summary": {"total": 1, "checked": 1, "compliant": 0,
                    "non_compliant": 0, "insufficient_data": 1, "skipped": 0},
        "checked": {"brca": None, "pfi": None},
        "schemes_verdicts": [{
            "index": 1, "verdict": "INSUFFICIENT_DATA", "start": None,
            "end": None, "mnn": ["olaparib"], "line": None,
            "line_confidence": "unknown", "cycles_count": None,
            "pfi_at_scheme": None, "reason": "Нет данных для оценки",
            "missing_fields": ["response_to_last_platinum"],
            "all_checks": [{"condition_id": "Condition_OC_FirstLine_BRCA_Olaparib",
                            "condition_type": "indication", "result": "INSUFFICIENT",
                            "missing_fields": ["brca"], "guideline_reference": "КР-547"}],
        }],
    }
    target = write_patient_report("synthetic-001", pipeline, result,
                                  tmp_path / "patient.html")
    html = target.read_text(encoding="utf-8")
    assert "Недостаточно данных" in html
    assert 'class="fact-value">Не указано' in html
    assert "В доступных данных результата нет" in html
    assert "Запись о маркере BRCA в доступной цепочке данных не найдена" not in html
    assert "Недостаточно данных для оценки противопоказания" not in html
    assert "response_to_last_platinum" not in html
    assert "сведения об ответе на последнюю платиновую терапию" in html
    assert "Condition_OC_FirstLine_BRCA_Olaparib" in html


def test_brca_report_explains_general_marker_and_preserves_provenance(tmp_path: Path):
    pipeline = {
        "diagnosis": {"icd10": "C56"},
        "biomarkers": [{"gene": "BRCA", "status": "Mutated", "raw_code": "+",
                        "source_code": "25", "raw_name": "Наличие мутаций в генах BRCA"}],
        "_biomarkers_meta": {"brca_state": "PerformedPositive", "brca_source_code": "25",
                             "brca_raw_code": "+", "brca_raw_name": "Наличие мутаций в генах BRCA",
                             "brca_diag_date": "2025-01-02", "brca_result_source_field": "B_DIAG.DIAG_RSLT",
                             "brca_result_dictionary": "N011"},
    }
    result = {"history_verdict": "COMPLIANT", "last_scheme_verdict": "COMPLIANT",
              "summary": {}, "checked": {"brca": "Mutated"}, "schemes_verdicts": []}
    target = write_patient_report("synthetic-002", pipeline, result,
                                  tmp_path / "patient.html")
    html = target.read_text(encoding="utf-8")
    assert "Положительный результат: мутации BRCA выявлены" in html
    assert "источник не уточняет конкретный ген" in html
    assert "Код результата N011" in html and "25" in html
    assert "B_DIAG.DIAG_RSLT" in html


def test_batch_report_renders_compliant_noncompliant_and_insufficient(tmp_path: Path):
    rows = [
        {"npolis": "synthetic-1", "verdict": "COMPLIANT", "history_verdict": "COMPLIANT",
         "last_scheme_verdict": "COMPLIANT", "schemes_summary": "1:COMPLIANT", "reason": "Условие выполнено"},
        {"npolis": "synthetic-2", "verdict": "NON_COMPLIANT", "history_verdict": "NON_COMPLIANT",
         "last_scheme_verdict": "NON_COMPLIANT", "schemes_summary": "1:NON_COMPLIANT", "reason": "Выявлено несоответствие"},
        {"npolis": "synthetic-3", "verdict": "INSUFFICIENT_DATA", "history_verdict": "INSUFFICIENT_DATA",
         "last_scheme_verdict": "INSUFFICIENT_DATA", "schemes_summary": "1:INSUFFICIENT_DATA", "reason": "Не хватает данных"},
    ]
    target = write_batch_report(rows, tmp_path / "batch.html")
    html = target.read_text(encoding="utf-8")
    assert "Соответствуют" in html
    assert "Несоответствия" in html
    assert "Недостаточно данных" in html
    assert "Обработано записей:</b> 3 из 3" in html


def test_patient_report_escapes_untrusted_text(tmp_path: Path):
    pipeline = {"diagnosis": {"icd10": "C56", "description": "<script>alert(1)</script>"},
                "_meta": {}, "biomarkers": [], "_biomarkers_meta": {"brca_state": "NoRecord"}}
    result = {"history_verdict": "ERROR", "last_scheme_verdict": "ERROR",
              "history_reason": "<img src=x onerror=alert(1)>", "summary": {},
              "checked": {}, "schemes_verdicts": []}
    target = write_patient_report("synthetic-004", pipeline, result,
                                  tmp_path / "patient.html")
    html = target.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x onerror=alert(1)>" not in html


def test_batch_report_renders_partially_assessed_status(tmp_path: Path):
    rows = [{
        "npolis": "synthetic-partial",
        "verdict": "PARTIALLY_ASSESSED",
        "history_verdict": "PARTIALLY_ASSESSED",
        "last_scheme_verdict": "INSUFFICIENT_DATA",
        "schemes_summary": "1:COMPLIANT;2:INSUFFICIENT_DATA",
        "reason": "Есть подтверждённое соответствие, но часть истории требует данных",
    }]
    target = write_batch_report(rows, tmp_path / "batch-partial.html")
    html = target.read_text(encoding="utf-8")
    assert "Частично оценена" in html
    assert "1 из 1" in html
    assert "не означает соответствия всей истории" in html


def test_patient_report_shows_applicability_unknown_separately(tmp_path: Path):
    pipeline = {
        "diagnosis": {"icd10": "C56"},
        "_meta": {"missing_fields": ["progression_date"]},
        "biomarkers": [],
        "_biomarkers_meta": {"brca_state": "NoRecord"},
    }
    result = {
        "history_verdict": "INSUFFICIENT_DATA",
        "last_scheme_verdict": "INSUFFICIENT_DATA",
        "summary": {"total": 1, "checked": 1, "insufficient_data": 1},
        "checked": {},
        "schemes_verdicts": [{
            "index": 1, "verdict": "INSUFFICIENT_DATA", "mnn": ["Олапариб"],
            "all_checks": [{
                "condition_id": "Condition_OC_Olaparib_Maintenance_RequiresResponse",
                "condition_type": "positive", "result": "APPLICABILITY_UNKNOWN",
                "missing_fields": [],
                "applicability_missing_fields": ["maintenance_status"],
                "guideline_reference": "КР-547",
            }],
        }],
    }
    target = write_patient_report("synthetic-unknown", pipeline, result,
                                  tmp_path / "patient-unknown.html")
    html = target.read_text(encoding="utf-8")
    assert "Применимость не установлена" in html
    assert "Неизвестна применимость" in html
    assert "подтверждение поддерживающего режима терапии" in html
    assert "progression_date" not in html


def test_batch_report_renders_rule_gap_groups_separately(tmp_path: Path):
    rows = [{
        "npolis": "synthetic-gaps",
        "verdict": "INSUFFICIENT_DATA",
        "history_verdict": "INSUFFICIENT_DATA",
        "last_scheme_verdict": "INSUFFICIENT_DATA",
        "blocking_criteria": "response_to_last_platinum;histology.grade",
        "unknown_applicability": "maintenance_status",
    }]
    target = write_batch_report(rows, tmp_path / "batch-gaps.html")
    html = target.read_text(encoding="utf-8")
    assert "Причины неполноты оценки" in html
    assert "Недостающие сведения применимых правил" in html
    assert "Неизвестная применимость правил" in html
    assert "сведения об ответе на последнюю платиновую терапию" in html
    assert "подтверждение поддерживающего режима терапии" in html


def test_patient_report_displays_heuristic_candidates_separately_from_verdict(tmp_path: Path):
    pipeline = {
        "diagnosis": {"icd10": "C56"},
        "_meta": {
            "inference_candidates": {
                "status": "CANDIDATES_FOR_EXPERT_REVIEW",
                "rule_engine_input": False,
                "candidate_count": 1,
                "candidates": [{
                    "candidate_type": "PFI_PROXY", "status": "CANDIDATE",
                    "value_months": 6, "start_date": "2020-01-01",
                    "end_date": "2020-07-01", "reason": "adapted_temporal_proxy_used_with_explicit_label",
                    "limitations": ["next_scheme_start_is_not_confirmed_progression_date", "not_a_KR547_PFI_value"],
                    "clinical_fact": False, "rule_engine_eligible": False,
                    "adapted_policy_eligible": True,
                }],
            },
        },
        "biomarkers": [],
        "_biomarkers_meta": {"brca_state": "NoRecord"},
    }
    result = {"history_verdict": "INSUFFICIENT_DATA", "last_scheme_verdict": "INSUFFICIENT_DATA",
              "summary": {}, "checked": {}, "schemes_verdicts": []}
    target = write_patient_report("synthetic-candidate", pipeline, result,
                                  tmp_path / "patient-candidate.html")
    html = target.read_text(encoding="utf-8")
    assert "Предположения для экспертной проверки" in html
    assert "Оценка интервала по началу следующей схемы" in html
    assert "Ориентировочный интервал: 6 мес." in html
    assert "Ориентировочная оценка" in html
    assert "участвует в проверке по адаптированной политике" in html
    assert "Ориентировочная оценка применяется в адаптированной проверке" in html
    assert "adapted_temporal_proxy_used_with_explicit_label" in html


def test_patient_report_hides_source_codes_in_collapsed_technical_notes(tmp_path: Path):
    pipeline = {
        "diagnosis": {"icd10": "C56"},
        "_meta": {
            "response_assessment": {
                "status": "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT",
                "reason": "current_RSS_query_and_loaded_PRR_tables_do_not_expose_a_linked_RECIST_assessment",
            },
            "clinical_timeline": {
                "event_counts": {"DIAGNOSTIC_TEST_RESULT": 1,
                                 "DRUG_ADMINISTRATION": 44,
                                 "PLATINUM_ADMINISTRATION": 4},
                "coverage": {"completeness": "PARTIAL", "limitations": []},
            },
        },
        "biomarkers": [],
        "_biomarkers_meta": {"brca_state": "NoRecord"},
    }
    result = {"history_verdict": "INSUFFICIENT_DATA", "last_scheme_verdict": "INSUFFICIENT_DATA",
              "summary": {}, "checked": {}, "schemes_verdicts": []}
    target = write_patient_report("synthetic-technical", pipeline, result,
                                  tmp_path / "patient-technical.html")
    html = target.read_text(encoding="utf-8")
    assert "В доступных источниках нет оценки ответа, связанной с последней платиновой схемой." in html
    assert "диагностические исследования — 1" in html
    assert "введения препаратов — 44" in html
    assert '<details class="technical-details report-footnote"><summary>Техническая сноска для проверки проекта</summary>' in html
    assert "current_RSS_query_and_loaded_PRR_tables_do_not_expose_a_linked_RECIST_assessment" in html
    assert "DIAGNOSTIC_TEST_RESULT: 1" in html


def test_batch_report_uses_balanced_batch_table_column_widths(tmp_path: Path):
    target = write_batch_report([], tmp_path / "batch-layout.html")
    html = target.read_text(encoding="utf-8")
    assert ".batch-table th:nth-child(2),.batch-table td:nth-child(2){width:12%;padding-left:20px}" in html
    assert ".batch-table th:nth-child(5),.batch-table td:nth-child(5){width:18%}" in html
    assert ".batch-table th:nth-child(6),.batch-table td:nth-child(6){width:24%}" in html
    assert ".missing-fields-table" in html
