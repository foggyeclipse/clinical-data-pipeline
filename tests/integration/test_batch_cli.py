from pipeline.cpg_batch import main


def test_help_does_not_start_batch_or_write_results(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PRR_XLSX_PATH", str(tmp_path / "private-prr.xlsx"))
    assert main(["--help"]) == 0
    output = capsys.readouterr().out
    assert "Использование:" in output
    assert "--prr-xlsx" in output
    assert not (tmp_path / "reports" / "batch_results.csv").exists()


def test_reports_only_regenerates_html_without_database_or_rule_engine(
    capsys, tmp_path, monkeypatch
):
    import csv
    import json
    import pipeline.cpg_batch as batch

    patients_dir = tmp_path / "saved-patients"
    reports_dir = tmp_path / "reports"
    patients_dir.mkdir()
    reports_dir.mkdir()

    pipeline_data = {
        "diagnosis": {"icd10": "C56", "description": "Тестовый диагноз"},
        "_meta": {
            "visits_count": 3, "missing_fields": [],
            "response_assessment": {
                "status": "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT",
                "reason": "no_linked_RECIST_assessment",
            },
            "clinical_timeline": {
                "coverage": {"completeness": "UNKNOWN"},
                "event_counts": {"PLATINUM_ADMINISTRATION": 2},
            },
        },
    }
    verdict_data = {
        "patientId": "TEST-POLICY-001",
        "verdict": "COMPLIANT",
        "reason": "Тест",
        "summary": {"total": 1, "checked": 1},
        "checked": {},
        "schemes_verdicts": [],
    }
    pipeline_file = patients_dir / "patient_TEST-POLICY-001_pipeline.json"
    verdict_file = patients_dir / "patient_TEST-POLICY-001_verdicts.json"
    pipeline_file.write_text(json.dumps(pipeline_data), encoding="utf-8")
    verdict_file.write_text(json.dumps(verdict_data), encoding="utf-8")

    csv_file = reports_dir / "batch_results.csv"
    with csv_file.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["npolis", "diagnosis", "verdict", "reason", "schemes_summary"])
        writer.writeheader()
        writer.writerow({"npolis": "TEST-POLICY-001", "diagnosis": "C56", "verdict": "COMPLIANT", "reason": "Тест", "schemes_summary": ""})

    monkeypatch.setattr(batch, "PATIENT_OUTPUT_DIR", patients_dir)
    monkeypatch.setattr(batch, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(batch, "RESULTS_CSV", csv_file)
    monkeypatch.setenv("PRR_XLSX_PATH", str(tmp_path / "private-prr.xlsx"))

    def unexpected_call(*args, **kwargs):
        raise AssertionError("reports-only must not load source data or run the Rule Engine")

    monkeypatch.setattr(batch, "load_ontology", unexpected_call)
    monkeypatch.setattr(batch, "load_patient_raw", unexpected_call)
    monkeypatch.setattr(batch, "load_prr", unexpected_call)

    assert batch.main(["--reports-only"]) == 0
    assert (reports_dir / "batch_report.html").is_file()
    patient_report = reports_dir / "patients" / "patient_TEST-POLICY-001_report.html"
    assert patient_report.is_file()
    report_html = patient_report.read_text(encoding="utf-8")
    assert "В текущей выгрузке нет подходящей оценки ответа" in report_html
    assert "Временная шкала клинических событий" in report_html
    assert "PLATINUM_ADMINISTRATION: 2" in report_html
    assert pipeline_file.is_file() and verdict_file.is_file()
    output = capsys.readouterr().out
    assert "РСС, ПРР и Rule Engine не запускались" in output


def test_reports_only_requires_existing_csv_and_json_directory(tmp_path, monkeypatch):
    import pipeline.cpg_batch as batch

    monkeypatch.setattr(batch, "PATIENT_OUTPUT_DIR", tmp_path / "missing-patients")
    monkeypatch.setattr(batch, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(batch, "RESULTS_CSV", tmp_path / "reports" / "batch_results.csv")
    assert batch.main(["--reports-only"]) == 1
