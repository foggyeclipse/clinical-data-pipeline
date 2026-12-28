#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run batch data loading, aggregation, and ontology-based verification."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from .cpg_aggregator import aggregate_cases
from .cpg_checker import VERDICT_LABEL, evaluate, load_ontology
from .cpg_db_reader import load_patient_raw
from .cpg_prr_reader import load_prr
from .cpg_reports import FIELD_LABELS, write_batch_report, write_patient_report
from .config import get_prr_xlsx_path


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PATIENT_OUTPUT_DIR = PROJECT_ROOT / "output" / "patients"
REPORTS_DIR = PROJECT_ROOT / "reports"
RESULTS_CSV = REPORTS_DIR / "batch_results.csv"


VERDICT_NO_DATA = "NO_DATA"
VERDICT_ERROR = "ERROR"
CONSOLE_VERDICT_LABELS = {
    "COMPLIANT": "Соответствует",
    "NON_COMPLIANT": "Не соответствует",
    "INSUFFICIENT_DATA": "Недостаточно данных",
    "PARTIALLY_ASSESSED": "Частично оценена",
    "NOT_APPLICABLE": "Нет применимых условий",
    "SKIPPED": "Пропущено",
    "NO_DATA": "Данные не найдены",
    "ERROR": "Ошибка обработки",
}



FIELDNAMES = [
    "npolis",
    "diagnosis",
    "visits",
    "brca",
    "pfi",
    "pfi_basis",
    "relapse_type",
    "histology_code",
    "grade",
    "response",
    "response_evidence_status",
    "response_evidence_reason",
    "timeline_coverage",
    "timeline_event_counts",
    "missing_fields",
    "pfi_diagnosis",
    "schemes_total",
    "schemes_checked",
    "schemes_summary",
    "schemes_line_conf",
    "verdict",
    "history_verdict",
    "history_verdict_label",
    "last_scheme_verdict",
    "last_scheme_verdict_label",
    "last_scheme_reason",
    "last_scheme_index",
    "verdict_label",
    "condition",
    "recommended",
    "given_last_scheme",
    "given_for_verdict",
    "verdict_scheme_index",
    "reason",
    
    "prr_matched",
    "histology_source",
    "grade_state",
    "stage_at_diagnosis",
    "blocking_criteria",
    "unknown_applicability",
]


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

def _read_polisy(args: list[str]) -> list[str]:
    """Read policy identifiers from a text file or command-line arguments."""
    first = Path(args[0])
    if first.is_file() and first.suffix == ".txt":
        return [line.strip()
                for line in first.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    return args


def _write_csv(results: list[dict], out: Path) -> None:
    """Write results to CSV using a stable column order."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        for r in results:
            w.writerow({k: r.get(k, "") for k in FIELDNAMES})


def _print_counter(title: str, counter: Counter,
                   empty_label: str | None = None,
                   limit: int | None = None,
                   labels: dict | None = None) -> None:
    """Print a compact frequency table sized to its labels."""
    if not counter:
        return
    items = counter.most_common(limit)
    display = [
        (labels or {}).get(str(key), str(key)) if key
        else (empty_label or "(не указано)")
        for key, _ in items
    ]
    width = min(max((len(label) for label in display), default=0), 54)
    print(f"\n{title}")
    print(f"  {'Значение':<{width}}  Историй")
    print(f"  {'─' * width}  ───────")
    for label, (_, count) in zip(display, items):
        if len(label) > width:
            label = label[:width - 1] + "…"
        print(f"  {label:<{width}}  {count:>7}")


def _print_statistics(results: list[dict]) -> None:
    """Print a summary of statuses and reasons for incomplete assessment."""
    print("\n" + "═" * 68)
    print("СВОДКА ПАКЕТНОЙ ПРОВЕРКИ")
    print("═" * 68)

    history = Counter(r.get("history_verdict", r.get("verdict", VERDICT_ERROR))
                      for r in results)
    last_scheme = Counter(r.get("last_scheme_verdict", "NOT_APPLICABLE")
                          for r in results)
    print(f"Пациентов: {len(results)}")
    print("\nВердикт по истории")
    for code, label in VERDICT_LABEL.items():
        if history[code]:
            print(f"  {CONSOLE_VERDICT_LABELS.get(code, label):<25} {history[code]:>4}")
    for code, count in history.items():
        if code not in VERDICT_LABEL:
            print(f"  {CONSOLE_VERDICT_LABELS.get(code, code):<25} {count:>4}")

    print("\nВердикт последней схемы")
    for code, label in VERDICT_LABEL.items():
        if last_scheme[code]:
            print(f"  {CONSOLE_VERDICT_LABELS.get(code, label):<25} {last_scheme[code]:>4}")
    for code, count in last_scheme.items():
        if code not in VERDICT_LABEL:
            print(f"  {CONSOLE_VERDICT_LABELS.get(code, code):<25} {count:>4}")

    brca_labels = {
        "Mutated": "мутация выявлена",
        "WildType": "мутация не выявлена (общий BRCA)",
        "NO_RECORD": "нет записи",
        "PerformedNoResult": "тест выполнен, результата нет",
        "PerformedUninterpretable": "результат не интерпретирован",
        "ConflictingResults": "противоречивые результаты",
    }
    brca_counts = Counter(
        brca_labels.get(str(r.get("brca") or "NO_RECORD"), str(r.get("brca")))
        for r in results
    )
    _print_counter("BRCA · обобщённый маркер", brca_counts)

    missing_counter = Counter()
    for r in results:
        for field in r.get("missing_fields", "").split(";"):
            if field.strip():
                missing_counter[field.strip()] += 1
    if missing_counter:
        _print_counter("Отсутствующие поля в данных пациента", missing_counter,
                       limit=12, labels=FIELD_LABELS)

    blocking_counter = Counter()
    applicability_counter = Counter()
    for r in results:
        for field in r.get("_blocking_criteria", []):
            blocking_counter[field] += 1
        for field in r.get("_unknown_applicability", []):
            applicability_counter[field] += 1
    if blocking_counter:
        _print_counter("Недостающие сведения для применимых правил",
                       blocking_counter, limit=12, labels=FIELD_LABELS)
    if applicability_counter:
        _print_counter("Неизвестная применимость правил",
                       applicability_counter, limit=12, labels=FIELD_LABELS)

    pfi_diag_counter = Counter(
        r["pfi_diagnosis"] for r in results if r.get("pfi_diagnosis"))
    if pfi_diag_counter:
        _print_counter("Почему PFI не рассчитан", pfi_diag_counter, labels={
            "platinum_history_not_verified": "полнота истории платины не подтверждена",
            "pfi_endpoints_not_verified": "нет подтверждённых дат начала и окончания",
            "no_platinum_in_history": "платиновая терапия не найдена",
            "only_one_scheme": "в истории только одна схема",
            "no_schemes_after_platinum": "после платины нет следующей схемы",
        })

    total_schemes = sum(r.get("schemes_total", 0) for r in results)
    total_checked = sum(r.get("schemes_checked", 0) for r in results)
    total_skipped = max(total_schemes - total_checked, 0)
    print(f"\nСхемы: {total_schemes} всего · {total_checked} проверено · {total_skipped} пропущено")

    
    prr_total = sum(1 for r in results
                    if r.get("prr_matched") in ("yes", "no"))
    if prr_total:
        prr_yes = sum(1 for r in results if r.get("prr_matched") == "yes")
        print(f"ПРР: сопоставлено с диагнозом C56 — {prr_yes} из {prr_total}")
        grade_counter = Counter(
            {
                "filled": "Grade указан",
                "not_filled": "Grade не заполнен",
                "no_data_in_prr": "Grade отсутствует в ПРР",
            }.get(str(r.get("grade_state") or ""), r.get("grade_state") or "не указано")
            for r in results
            if r.get("prr_matched") == "yes"
        )
        if grade_counter:
            print("  Grade в сопоставленных записях:")
            for k, v in grade_counter.most_common():
                print(f"    {k}: {v}")

    print("═" * 68)


def _summarize_rule_gaps(scheme_verdicts: list[dict]) -> tuple[list[str], list[str]]:
    """Collect missing evidence from rule checks separately from patient metadata."""
    blocking: set[str] = set()
    unknown: set[str] = set()
    for scheme in scheme_verdicts:
        for check in scheme.get("all_checks") or []:
            status = check.get("result")
            if status == "INSUFFICIENT":
                blocking.update(str(x) for x in check.get("missing_fields") or [] if x)
            elif status == "APPLICABILITY_UNKNOWN":
                unknown.update(
                    str(x) for x in check.get("applicability_missing_fields") or [] if x
                )
    return sorted(blocking), sorted(unknown)


# ─────────────────────────────────────────────────────────────────────────────
# Public functions
# ─────────────────────────────────────────────────────────────────────────────

def _save_patient_json(npolis: str, pipeline: dict, result: dict,
                       out_dir: Path | None) -> None:
    """Save normalized pipeline data and verification results as JSON."""
    if out_dir is None:
        out_dir = PATIENT_OUTPUT_DIR
    else:
        out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    pipeline_path = out_dir / f"patient_{npolis}_pipeline.json"
    pipeline_path.write_text(
        json.dumps(pipeline, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    verdicts = {
        "patientId":        npolis,
        "verdict":          result["history_verdict"],
        "history_verdict":  result["history_verdict"],
        "history_reason":   result.get("history_reason", result["reason"]),
        "last_scheme_verdict": result.get("last_scheme_verdict", "NOT_APPLICABLE"),
        "last_scheme_reason": result.get("last_scheme_reason", ""),
        "last_scheme_index": result.get("last_scheme_index"),
        "reason":           result["history_reason"],
        "summary":          result["summary"],
        "checked":          result["checked"],
        "schemes_verdicts": result["schemes_verdicts"],
    }
    verdicts_path = out_dir / f"patient_{npolis}_verdicts.json"
    verdicts_path.write_text(
        json.dumps(verdicts, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def process_one(npolis: str, g, out_dir: Path | None = None,
                prr_data: dict | None = None) -> dict:
    """Run the complete patient workflow from database loading to verification."""
    try:
        rows = load_patient_raw(npolis)
        if not rows:
            return {"npolis": npolis, "verdict": VERDICT_NO_DATA,
                    "reason": "пациент не найден в реестре"}

        
        pipeline = aggregate_cases(rows, prr_data=prr_data)
        if pipeline is None:  # Defensive: rows were checked above.
            raise ValueError("Aggregation returned no patient data for non-empty input")
        result = evaluate(pipeline, g)

        _save_patient_json(npolis, pipeline, result, out_dir)
        write_patient_report(
            npolis, pipeline, result, REPORTS_DIR / "patients" /
            f"patient_{npolis}_report.html"
        )

        checked = result.get("checked", {})
        meta = pipeline.get("_meta", {})
        hist = pipeline.get("histology") or {}
        verdicts = result.get("schemes_verdicts", [])
        blocking_criteria, unknown_applicability = _summarize_rule_gaps(verdicts)
        prr_info = pipeline.get("_prr") or {}
        stage_prr = meta.get("stage_at_diagnosis") or {}

        return {
            "npolis":         npolis,
            "diagnosis":      pipeline["diagnosis"]["icd10"],
            "visits":         meta.get("visits_count"),
            "brca":           checked.get("brca") or "",
            "pfi":            checked.get("pfi") if checked.get("pfi") is not None else "",
            "pfi_basis":      checked.get("pfi_basis") or "",
            "relapse_type":   checked.get("relapse_type") or "",
            "histology_code": hist.get("code") or "",
            "grade":          hist.get("grade") or "",
            "response":       pipeline.get("response_to_last_platinum") or "",
            "response_to_first_line": pipeline.get("response_to_first_line") or "",
            "response_evidence_status": (meta.get("response_assessment") or {}).get("status", ""),
            "response_evidence_reason": (meta.get("response_assessment") or {}).get("reason", ""),
            "timeline_coverage": ((meta.get("clinical_timeline") or {}).get("coverage") or {}).get("completeness", "UNKNOWN"),
            "timeline_event_counts": ";".join(
                f"{k}:{v}" for k, v in sorted(
                    ((meta.get("clinical_timeline") or {}).get("event_counts") or {}).items()
                )
            ),
            "inference_candidate_count": (meta.get("inference_candidates") or {}).get("candidate_count", 0),
            "pfi_proxy_candidate_months": next((
                c.get("value_months") for c in (meta.get("inference_candidates") or {}).get("candidates", [])
                if c.get("candidate_type") == "PFI_PROXY"
            ), ""),
            "unlinked_response_candidates": sum(
                1 for c in (meta.get("inference_candidates") or {}).get("candidates", [])
                if c.get("candidate_type") == "UNLINKED_RESPONSE"
            ),
            "missing_fields": ";".join(meta.get("missing_fields", [])),
            "pfi_diagnosis":  meta.get("pfi_diagnosis") or "",
            "schemes_total":  meta.get("schemes_count", 0),
            "schemes_checked": result.get("summary", {}).get("checked", 0),
            "schemes_summary": "|".join(
                f"{v['index']}:{v['verdict']}" for v in verdicts),
            "schemes_line_conf": "|".join(
                f"{v['index']}:{v.get('line_confidence', '?')}" for v in verdicts),
            "verdict":              result["history_verdict"],
            "history_verdict":      result["history_verdict"],
            "history_verdict_label": VERDICT_LABEL.get(result["history_verdict"], result["history_verdict"]),
            "last_scheme_verdict":  result.get("last_scheme_verdict", "NOT_APPLICABLE"),
            "last_scheme_verdict_label": VERDICT_LABEL.get(result.get("last_scheme_verdict", "NOT_APPLICABLE"), result.get("last_scheme_verdict", "NOT_APPLICABLE")),
            "last_scheme_reason":   result.get("last_scheme_reason", ""),
            "last_scheme_index":    result.get("last_scheme_index", ""),
            "verdict_label":        VERDICT_LABEL.get(result["history_verdict"], result["history_verdict"]),
            "condition":            result.get("condition", ""),
            "recommended":          result.get("recommended", ""),
            "given_last_scheme":    result.get("given_last_scheme", ""),
            "given_for_verdict":    result.get("given_for_verdict", ""),
            "verdict_scheme_index": result.get("verdict_scheme_index", ""),
            "reason":               result.get("reason", ""),
            
            "prr_matched":        "yes" if prr_info.get("matched") else "no",
            "histology_source":   hist.get("source") or "",
            "grade_state":        hist.get("grade_state") or "",
            "stage_at_diagnosis": stage_prr.get("figo") or "",
            "blocking_criteria": ";".join(blocking_criteria),
            "unknown_applicability": ";".join(unknown_applicability),
            "_blocking_criteria": blocking_criteria,
            "_unknown_applicability": unknown_applicability,
        }
    except Exception as e:
        return {"npolis": npolis, "verdict": VERDICT_ERROR, "reason": str(e)}


def run_batch(polisy: list[str], out_dir: Path | None = None,
              prr_data: dict | None = None) -> list[dict]:
    """Process policy identifiers, write CSV and JSON, and print statistics."""
    g = load_ontology()
    results = []
    for i, p in enumerate(polisy, 1):
        # Fixed-width fields keep the status columns aligned for all cohort
        # positions, including double-digit indexes and longer Russian labels.
        print(f"[{i:>2}/{len(polisy):<2}] {p:<16}  ", end="", flush=True)
        r = process_one(p, g, out_dir=out_dir, prr_data=prr_data)
        history = r.get("history_verdict", r.get("verdict", VERDICT_ERROR))
        last_scheme = r.get("last_scheme_verdict", "NOT_APPLICABLE")
        last_index = r.get("last_scheme_index")
        last_label = f"схема {last_index}" if last_index is not None else "последняя схема"
        history_label = CONSOLE_VERDICT_LABELS.get(history, history)
        scheme_label = CONSOLE_VERDICT_LABELS.get(last_scheme, last_scheme)
        print(
            f"История: {history_label:<22}  ·  "
            f"{last_label:<16}: {scheme_label}"
        )
        results.append(r)

    _write_csv(results, RESULTS_CSV)
    batch_report = write_batch_report(results, REPORTS_DIR / "batch_report.html")
    print(f"\nФайлы результата\n  CSV:  {RESULTS_CSV}\n  HTML: {batch_report}")
    _print_statistics(results)
    return results


def regenerate_reports(out_dir: Path | None = None,
                       results_csv: Path | None = None) -> tuple[int, Path]:
    """Regenerate HTML from saved JSON and CSV without rerunning the pipeline."""
    patient_dir = Path(out_dir) if out_dir is not None else PATIENT_OUTPUT_DIR
    csv_path = Path(results_csv) if results_csv is not None else RESULTS_CSV

    if not csv_path.is_file():
        raise FileNotFoundError(f"Batch CSV file not found: {csv_path}")
    if not patient_dir.is_dir():
        raise FileNotFoundError(f"Patient JSON directory not found: {patient_dir}")

    with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
        results = list(csv.DictReader(f))

    reports_patient_dir = REPORTS_DIR / "patients"
    generated = 0
    skipped = 0
    for pipeline_path in sorted(patient_dir.glob("patient_*_pipeline.json")):
        patient_id = pipeline_path.name[len("patient_"):-len("_pipeline.json")]
        verdicts_path = patient_dir / f"patient_{patient_id}_verdicts.json"
        if not verdicts_path.is_file():
            print(f"Skipping {patient_id}: {verdicts_path.name} was not found")
            skipped += 1
            continue

        try:
            with pipeline_path.open("r", encoding="utf-8") as f:
                pipeline = json.load(f)
            with verdicts_path.open("r", encoding="utf-8") as f:
                verdicts = json.load(f)
            write_patient_report(
                patient_id, pipeline, verdicts,
                reports_patient_dir / f"patient_{patient_id}_report.html",
            )
            generated += 1
        except (OSError, json.JSONDecodeError, TypeError, AttributeError) as exc:
            print(f"Skipping {patient_id}: failed to read JSON ({exc})")
            skipped += 1

    batch_report = write_batch_report(results, REPORTS_DIR / "batch_report.html")
    print("HTML-отчёты обновлены по сохранённым результатам.")
    print(f"Индивидуальных отчётов создано: {generated}; пропущено: {skipped}")
    print(f"Сводный отчёт: {batch_report}")
    print("РСС, ПРР и Rule Engine не запускались; JSON и CSV не изменялись.")
    return generated, batch_report


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    """CLI entry point for policy identifiers supplied by file or arguments."""
    if argv and argv[0] in {"-h", "--help"}:
        print(
            "Использование: python -m pipeline.cpg_batch <полис1> <полис2> ... | <файл.txt> "
            "[--out-dir <каталог>] [--prr-xlsx <файл.xlsx>] | --reports-only [--out-dir <каталог>]\n\n"
            "Параметры:\n"
            "  --out-dir   Каталог JSON (по умолчанию: output/patients); работает и с --reports-only.\n"
            "  --prr-xlsx  Дополнительная выгрузка ПРР в формате XLSX (по умолчанию: PRR_XLSX_PATH).\n"
            "  --reports-only  Пересоздать HTML из сохранённых JSON/CSV без РСС, ПРР и повторной проверки.\n"
            "  HTML-отчёты сохраняются в reports/batch_report.html и reports/patients/.\n"
            "  -h, --help  Показать эту справку."
        )
        return 0

    out_dir = None
    prr_xlsx = None
    reports_only = False
    args = []
    i = 0
    while i < len(argv):
        if argv[i] == "--reports-only":
            reports_only = True
            i += 1
        elif argv[i] == "--out-dir" and i + 1 < len(argv):
            out_dir = Path(argv[i + 1])
            i += 2
        elif argv[i] == "--prr-xlsx" and i + 1 < len(argv):
            prr_xlsx = Path(argv[i + 1])
            i += 2
        else:
            args.append(argv[i])
            i += 1

    if reports_only:
        if args or prr_xlsx is not None:
            print("Error: --reports-only cannot be combined with patient identifiers or --prr-xlsx.")
            return 1
        try:
            regenerate_reports(out_dir=out_dir)
        except (FileNotFoundError, OSError) as exc:
            print(f"Failed to regenerate HTML reports: {exc}")
            return 1
        return 0

    if not args:
        print("Usage: python -m pipeline.cpg_batch <npolis1> <npolis2> ... | <file.txt> "
              "[--out-dir <path>] [--prr-xlsx <path>] или --reports-only")
        return 1

    
    prr_data: dict | None = None
    if prr_xlsx is None:
        prr_xlsx = get_prr_xlsx_path()

    if prr_xlsx is not None:
        if not prr_xlsx.is_file():
            print(f"Error: PRR workbook not found: {prr_xlsx}")
            return 1
        prr_data = load_prr(prr_xlsx)
        print(f"ПРР: загружено {len(prr_data)} пациентов из {prr_xlsx.name}\n")

    run_batch(_read_polisy(args), out_dir=out_dir, prr_data=prr_data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
