#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate an expert Excel report from pipeline results."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from pipeline.cpg_morphology import (
    load_icdo_catalog, load_who_catalog, lookup_morphology, site_from_icd10,
    who_codes_missing_from_icdo,
)

ROOT_DIR = Path(__file__).resolve().parents[1]


# ─────────────────────────────────────────────────────────────────────────────
# Styles
# ─────────────────────────────────────────────────────────────────────────────

FILL_HEADER       = PatternFill("solid", fgColor="DCE6F5")
FILL_COMPLIANT    = PatternFill("solid", fgColor="E6FFFA")
FILL_NONCOMPLIANT = PatternFill("solid", fgColor="FFF5F5")
FILL_SKIPPED      = PatternFill("solid", fgColor="EDF2F7")
FILL_NA           = PatternFill("solid", fgColor="F7FAFC")
FILL_EXPERT       = PatternFill("solid", fgColor="FFFDF0")
FILL_WARNING      = PatternFill("solid", fgColor="FFC7CE")
FILL_EVENT        = PatternFill("solid", fgColor="E2E8F0")

FONT_HEADER    = Font(name="Calibri", size=11, bold=True, color="0E2C4A")
FONT_NORMAL    = Font(name="Calibri", size=11, color="2A3548")
FONT_WARN      = Font(name="Calibri", size=11, bold=True, color="9C0006")
FONT_COMPLIANT = Font(name="Calibri", size=11, bold=True, color="22543D")
FONT_NONCOMPL  = Font(name="Calibri", size=11, bold=True, color="742A2A")
FONT_TITLE     = Font(name="Calibri", size=14, bold=True, color="0E2C4A")

ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_LEFT   = Alignment(horizontal="left",   vertical="top",    wrap_text=True)

THIN   = Side(border_style="thin",   color="A0AEC0")
MEDIUM = Side(border_style="medium", color="4A5568")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


# ─────────────────────────────────────────────────────────────────────────────
# Reference catalogs
# ─────────────────────────────────────────────────────────────────────────────

LINE_LABEL = {
    1: "1-я линия", 2: "2-я линия", 3: "3-я линия",
    4: "После 3-й линии",
}

RELAPSE_TYPE_RU = {
    "PlatinumSensitive":  "Платиночувствительный",
    "PlatinumResistant":  "Платинорезистентный",
    "PlatinumRefractory": "Платинорефрактерный",
}

MISSING_FIELD_RU = {
    "histology.code":               "морфология",
    "histology.grade":              "grade",
    "response_to_last_platinum":    "ответ на терапию по RECIST",
    "response_to_first_line":       "ответ на 1-ю линию",
    "relapse.platinumFreeInterval": "PFI",
    "relapse.type":                 "тип рецидива",
    "currentStage.code":            "стадия",
    "biomarkers":                   "BRCA-статус",
    "biomarkers (нет записи о BRCA-тесте)": "BRCA-статус (нет записи о тесте)",
    "biomarkers (тест заказан, результат не получен)": "BRCA-статус (результат не получен)",
    "HRD":                          "HRD-статус",
    "line_context":                 "линия терапии",
    "maintenance_status":           "статус поддерживающей терапии",
    "platinum_history.status":      "подтверждение платиновой терапии в истории",
    "histology.mapping_review":     "экспертная проверка сопоставления морфологии",
    "prior_platinum_with_bevacizumab": "предшествующая платина с бевацизумабом",
    "progression_date":             "дата прогрессирования",
    "last_platinum_administration_date": "дата последнего введения платины",
}

PFI_DIAGNOSIS_RU = {
    "no_drug_schemes":           "нет схем лекарственной терапии",
    "no_platinum_in_history":    "нет платиновой терапии в истории",
    "only_one_scheme":           "только одна схема, прогрессирование не зафиксировано",
    "no_schemes_after_platinum": "после последней платины новых схем нет",
    "unknown":                   "причина не определена",
    "platinum_history_not_verified": "платиновая история не подтверждена",
    "no_verified_platinum_administration_endpoint": "нет подтверждённой даты введения платины",
    "progression_date_unavailable": "нет подтверждённой даты прогрессирования",
}

CONDITION_TYPE_RU = {
    "positive":         "Положительное",
    "contraindication": "Противопоказание",
}

DASH = "—"

COMPACT_NONDRUG_VISITS = False

USL_CODE_PREFIX_CLASSIFICATION = {
    "A16": "Операция",
    "A22": "Лучевая терапия",
    "A25": "Назначение лекарственных препаратов",
    "B01": "Приём / осмотр врача",
    "B04": "Приём / осмотр врача",
    "A11": "Биопсия / пункция",
    "A04": "Эндоскопия",
    "A05": "Томография (КТ/МРТ)",
    "A06": "Рентгенография",
    "A12": "Лабораторное исследование",
}

USL_DRUG_RELATED_PREFIXES = ("A25",)
MAX_USL_IN_DRUG_ROW = 3

POLISY_FOLDER = ROOT_DIR / "output" / "patients"
ICDO_ONTOLOGY_ZIP = ROOT_DIR / "ontology" / "references" / "icdo3_morphology.zip"
WHO_MORPHOLOGY_JSON = ROOT_DIR / "ontology" / "references" / "who_morphology.json"
OUTPUT_XLSX = ROOT_DIR / "reports" / "expert_review.xlsx"


def _print_console_intro() -> None:
    """Display the purpose and contents of the expert report."""
    width = 68
    print("\n" + "═" * width)
    print("ФОРМИРОВАНИЕ ЭКСПЕРТНОГО EXCEL-ОТЧЁТА")
    print("═" * width)
    print("Назначение")
    print("  Агрегированный обзор схем лечения для экспертной валидации.")
    print("\nСодержание")
    print("  Схемы лечения, даты, состав препаратов, линия и вердикт.")
    print("\nРасшифровка вердиктов")
    verdicts = (
        ("COMPLIANT", "соответствует"),
        ("NON_COMPLIANT", "не соответствует"),
        ("INSUFFICIENT_DATA", "недостаточно данных"),
        ("SKIPPED", "пропущено"),
        ("NOT_APPLICABLE", "не применимо"),
    )
    label_width = max(len(code) for code, _ in verdicts)
    for code, description in verdicts:
        print(f"  {code:<{label_width}}  — {description}")
    print("─" * width)


def _parse_args():
    parser = argparse.ArgumentParser(
        description="Формирование экспертного Excel-отчёта с расшифровкой ICD-O и сверкой WHO."
    )
    parser.add_argument("--data-dir", type=Path, default=POLISY_FOLDER,
                        help="Папка с актуальными patient_*_pipeline.json и patient_*_verdicts.json")
    parser.add_argument("--icdo-zip", type=Path, default=ICDO_ONTOLOGY_ZIP,
                        help="Архив ICD-O-3.1/3.2 (icdo3_morphology.zip)")
    parser.add_argument("--who-json", type=Path, default=WHO_MORPHOLOGY_JSON,
                        help="Эталонные перечни WHO в JSON")
    parser.add_argument("--output", type=Path, default=OUTPUT_XLSX,
                        help="Путь для итогового Excel-файла")
    return parser.parse_args()


def main() -> int:
    """Generate an Excel report from prepared pipeline results."""
    global POLISY_FOLDER, OUTPUT_XLSX
    global ICDO_CATALOG, WHO_CATALOG, CONDITION_CATALOG

    ARGS = _parse_args()
    POLISY_FOLDER = ARGS.data_dir.resolve()
    OUTPUT_XLSX = ARGS.output.resolve()

    _print_console_intro()
    print("\nЗагрузка справочников")

    try:
        ICDO_CATALOG = load_icdo_catalog(ARGS.icdo_zip)
        print(f"  ICD-O: загружено кодов морфологии — {len(ICDO_CATALOG)}")
    except Exception as exc:
        print(f"  [!] Failed to load ICD-O: {exc}")
        ICDO_CATALOG = {}

    try:
        WHO_CATALOG = load_who_catalog(ARGS.who_json)
        print(f"  WHO: загружено записей — {len(WHO_CATALOG['entries'])}")
    except Exception as exc:
        print(f"  [!] Failed to load WHO reference data: {exc}")
        WHO_CATALOG = {"metadata": {}, "entries": [], "by_site": {}}

    if ICDO_CATALOG and WHO_CATALOG["entries"]:
        missing_icdo_codes = who_codes_missing_from_icdo(ICDO_CATALOG, WHO_CATALOG)
        if missing_icdo_codes:
            print("  [!] Коды WHO, отсутствующие в загруженной онтологии ICD-O: "
                  + ", ".join(missing_icdo_codes))


    # ─────────────────────────────────────────────────────────────────────────────
    # Formatting helpers
    # ─────────────────────────────────────────────────────────────────────────────

    def split_conditions(ids_str):
        """Convert condition IDs into labels and a semicolon-separated ID list."""
        if not ids_str or ids_str == DASH:
            return DASH, DASH
        parts = [x.strip() for x in re.split(r"[;,]", str(ids_str)) if x.strip()]
        names = [CONDITION_CATALOG.get(p, {}).get("label", p) for p in parts]
        return "; ".join(names), "; ".join(parts)


    def condition_source(ids_str):
        """Map condition IDs to unique source references in guideline 547."""
        if not ids_str or ids_str == DASH:
            return DASH
        parts = [x.strip() for x in re.split(r"[;,]", str(ids_str)) if x.strip()]
        seen = []
        for p in parts:
            src = CONDITION_CATALOG.get(p, {}).get("source", DASH)
            for chunk in src.split(";"):
                chunk = chunk.strip()
                if not chunk or chunk == DASH:
                    continue
                if not chunk.startswith("КР-547"):
                    chunk = "КР-547, " + chunk
                if chunk not in seen:
                    seen.append(chunk)
        return "; ".join(seen) if seen else DASH


    def line_str(lines):
        """Format treatment line numbers as a readable label."""
        if not lines:
            return DASH
        return ", ".join(LINE_LABEL.get(x, str(x)) for x in lines)


    def fmt_date(iso):
        """Format supported date strings as day-month-year values."""
        if not iso:
            return DASH
        s = str(iso).strip()
        if " " in s:
            s = s.split(" ")[0]
        if "." in s:
            return s
        try:
            y, m, d = s.split("-")
            return f"{d}.{m}.{y}"
        except ValueError:
            return s


    def parse_dt(s):
        """Parse a date string using supported RSS formats."""
        if not s:
            return None
        s = str(s).strip()
        for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None


    def fmt_period(z1, z2):
        """Build a hospitalization period from two registry timestamps."""
        d1 = parse_dt(z1)
        d2 = parse_dt(z2)
        if not d1 and not d2:
            return DASH
        if not d2 or d1 == d2:
            return fmt_date(d1.isoformat()) if d1 else DASH
        if not d1:
            return fmt_date(d2.isoformat())
        return f"{fmt_date(d1.isoformat())} — {fmt_date(d2.isoformat())}"


    def _format_stage(code, t, n, m):
        """Format stage codes and TNM values for display."""
        if not code and not t and not n and not m:
            return DASH
        parts = []
        if code:
            parts.append(str(code))
        tnm = []
        for prefix, val in (("T", t), ("N", n), ("M", m)):
            if val:
                tnm.append(f"{prefix}{val}" if not str(val).startswith(prefix) else str(val))
        if tnm:
            parts.append("(" + " ".join(tnm) + ")")
        return " ".join(parts) if parts else DASH


    def classify_event(usl_tip, code_usl=None):
        """Classify an event using code_usl first and usl_tip as fallback."""
        code = str(code_usl).strip().upper() if code_usl else ""
        if code:
            for prefix, label in USL_CODE_PREFIX_CLASSIFICATION.items():
                if code.startswith(prefix):
                    return label
            return f"Локальная услуга (код {code})"

        tip = str(usl_tip).strip() if usl_tip not in (None, "") else ""
        if tip == "2":
            return "Лекарственная терапия"
        if tip in ("5", "6"):
            return f"Госпитализация / процедура (usl_tip={tip})"
        return "Визит (без уточнения)"


    def _is_drug_related(code_usl) -> bool:
        """Check whether a service code represents a medication order."""
        code = str(code_usl or "").strip().upper()
        return any(code.startswith(p) for p in USL_DRUG_RELATED_PREFIXES)


    def _format_usl_for_drug_visit(usl_list):
        """Format medication-related service records compactly."""
        if not usl_list:
            return DASH, DASH
        items = [(u.get("code_usl") or "", u.get("usl_name") or "")
                 for u in usl_list if u.get("code_usl")]
        if not items:
            return DASH, DASH
        shown = items[:MAX_USL_IN_DRUG_ROW]
        codes = "; ".join(c for c, _ in shown)
        names = "; ".join(n for _, n in shown if n) or DASH
        if len(items) > MAX_USL_IN_DRUG_ROW:
            codes += f"; +{len(items) - MAX_USL_IN_DRUG_ROW}"
        return codes, names


    def _normalize_quotes(text):
        """Normalize quotation marks for consistent report formatting."""
        if text is None:
            return DASH
        s = str(text)
        if not s:
            return s
        return re.sub(r'"([^"]*)"', r'«\1»', s)


    def _translate_missing(fields):
        """Convert missing-field identifiers into readable labels."""
        if not fields:
            return DASH
        return "; ".join(MISSING_FIELD_RU.get(str(f), str(f)) for f in fields)


    def _histology_display(hist):
        """Return the source histology code without additional labels."""
        code = hist.get("code")
        return str(code) if code else DASH


    def _prr_morphology_name(pipeline: dict, polis: str) -> str:
        """Return the source morphology label from pipeline JSON."""
        hist = pipeline.get("histology") or {}
        prr = pipeline.get("_prr") or {}
        prr_hist = prr.get("histology") or {}

        candidates = (
            hist.get("prr_name"),
            prr_hist.get("code_name"),
            prr_hist.get("name"),
            prr_hist.get("morph_name"),
            
            hist.get("morfstropux_name"), hist.get("name"),
            prr.get("morfstropux_name"), prr.get("morfstropux"),
            prr.get("morphology_name"),
        )
        for value in candidates:
            if value is not None and str(value).strip():
                return str(value).strip()

        
        
        selected_id = prr.get("id_diagnoz")
        all_diagnoses = prr.get("all_c56_diagnoses") or []
        if selected_id is not None:
            for diagnosis in all_diagnoses:
                if str(diagnosis.get("id_diagnoz")) == str(selected_id):
                    value = diagnosis.get("morph_name")
                    if value is not None and str(value).strip():
                        return str(value).strip()

        
        
        for diagnosis in all_diagnoses:
            value = diagnosis.get("morph_name")
            if value is not None and str(value).strip():
                return str(value).strip()

        return DASH


    def _morphology_reference(hist: dict, pipeline: dict) -> dict:
        """Return the ICD-O description and a separate WHO cross-check."""
        diagnosis = pipeline.get("diagnosis") or {}
        site = site_from_icd10(diagnosis.get("icd10"))
        return lookup_morphology(hist.get("code"), ICDO_CATALOG, WHO_CATALOG, site)


    def _missing_status(field: str, pipeline: dict) -> str:
        """Determine the status of a missing parameter."""
        meta = pipeline.get("_meta") or {}
        pfi_diag = meta.get("pfi_diagnosis")
        bm_meta = pipeline.get("_biomarkers_meta") or {}

        if field in ("response_to_last_platinum", "response_to_first_line"):
            return "нет связанной оценки RECIST 1.1 в доступной выгрузке"

        if field in ("histology.code", "histology.grade"):
            hist = pipeline.get("histology") or {}

            
            if field == "histology.grade":
                gs = hist.get("grade_state")
                if gs == "no_data_in_prr":
                    return "НЕТ СВЕДЕНИЙ в ПРР (код 0)"
                if gs == "not_filled":
                    return "поле не заполнено в ПРР"
                if gs and gs.startswith("unknown_code:"):
                    code = gs.split(":", 1)[1]
                    return f"неизвестный код {code} в ПРР"

            
            if hist.get("source") == "ПРР":
                return "нет записи в ПРР"
            return "нет записи в реестре"

        if field == "biomarkers" or field.startswith("biomarkers ("):
            state = bm_meta.get("brca_state")
            if state == "PerformedNoResult":
                return "тест заказан, результат не получен"
            if state == "NoRecord":
                return "нет записи в реестре"
            return "нет данных"

        if field == "HRD":
            return "нет доступного результата HRD"

        if field == "platinum_history.status":
            status = (meta.get("platinum_history") or {}).get("status")
            return "платиновая история не подтверждена" if status == "UNKNOWN" else (status or "нет данных")

        if field == "histology.mapping_review":
            return "сопоставление морфологии требует экспертной проверки"

        if field == "prior_platinum_with_bevacizumab":
            return "нет подтверждённых сведений о сочетании платины с бевацизумабом"

        if field == "maintenance_status":
            return "статус поддерживающей терапии не установлен"

        if field in ("relapse.platinumFreeInterval", "relapse.type"):
            return PFI_DIAGNOSIS_RU.get(str(pfi_diag or ""), {
                "platinum_history_not_verified": "платиновая история не подтверждена",
                "no_verified_platinum_administration_endpoint": "нет подтверждённой даты введения платины",
                "progression_date_unavailable": "нет подтверждённой даты прогрессирования",
            }.get(str(pfi_diag or ""), "нет данных"))

        if field == "currentStage.code":
            stage = pipeline.get("currentStage") or {}
            if stage.get("unresolved"):
                raw = stage.get("raw") or {}
                raw_parts = ", ".join(
                    f"{k}={v}" for k, v in raw.items() if v
                ) or "—"
                return f"код в реестре есть ({raw_parts}), но не расшифрован"
            return "стадия не заполнена"

        if field == "line_context":
            return "линия терапии не заполнена в реестре"

        return "—"


    # ─────────────────────────────────────────────────────────────────────────────
    # Load JSON files
    # ─────────────────────────────────────────────────────────────────────────────

    def load_json(path):
        """Read a JSON file, returning None when it does not exist."""
        p = Path(path)
        if not p.is_absolute():
            p = ROOT_DIR / p
        if not p.exists():
            print(f"[!] File not found: {p}")
            return None
        return json.loads(p.read_text(encoding="utf-8"))


    def _discover_polisy(folder: Path):
        """List identifiers with both pipeline and verdict JSON files."""
        if not folder.is_dir():
            print(f"[!] Directory not found: {folder}")
            return []
        result = []
        for f in sorted(folder.glob("patient_*_pipeline.json")):
            polis = f.stem.replace("patient_", "").replace("_pipeline", "")
            verdicts_path = folder / f"patient_{polis}_verdicts.json"
            if not verdicts_path.exists():
                print(f"  [!] {polis}: missing {verdicts_path.name}; skipping")
                continue
            result.append(polis)
        return result


    # ─────────────────────────────────────────────────────────────────────────────
    # Treatment timeline (sheet 2) and stages (sheet 6)
    # ─────────────────────────────────────────────────────────────────────────────

    def build_visit_to_scheme(pipeline):
        """Map truncated onk_sl_id values to scheme numbers."""
        mapping = {}
        meta = pipeline.get("_meta") or {}
        for i, s in enumerate(meta.get("schemes") or [], 1):
            for vid in s.get("visits") or []:
                mapping[vid] = i
        return mapping


    def build_scheme_lookup(pipeline):
        """Build a mapping from scheme number to scheme summary."""
        lookup = {}
        meta = pipeline.get("_meta") or {}
        for i, s in enumerate(meta.get("schemes") or [], 1):
            lookup[i] = {
                "start":        s.get("start"),
                "end":          s.get("end"),
                "mnn":          s.get("mnn") or [],
                "sh":           s.get("sh") or [],
                "line":         s.get("line") or [],
                "cycles_count": s.get("cycles_count", 0),
                "has_platinum": s.get("has_platinum"),
                "pfi_at":       s.get("pfi_at_scheme"),
            }
        return lookup


    def build_scheme_verdicts(verdicts_data):
        """Build a scheme-number mapping from verdict JSON records."""
        if not verdicts_data:
            return {}
        return {
            sv["index"]: {
                "verdict":   sv.get("verdict"),
                "condition": sv.get("condition"),
                "reason":    sv.get("reason"),
            }
            for sv in verdicts_data.get("schemes_verdicts", [])
        }


    def build_timeline_for_patient(polis, pipeline, verdicts_data):
        """Build the available timeline from aggregated visit summaries."""
        meta = pipeline.get("_meta") or {}
        visits = meta.get("all_visits_summary") or []
        visit_to_scheme = build_visit_to_scheme(pipeline)
        scheme_lookup = build_scheme_lookup(pipeline)
        scheme_verdicts = build_scheme_verdicts(verdicts_data)
        events = []

        for visit in visits:
            visit_id = visit.get("id")
            if not visit_id:
                continue
            scheme_idx = visit_to_scheme.get(visit_id)
            scheme = scheme_lookup.get(scheme_idx) if scheme_idx else None
            verdict = scheme_verdicts.get(scheme_idx) if scheme_idx else None
            stage_data = visit.get("stage") or {}
            stage_text = _format_stage(stage_data.get("code"), stage_data.get("t"),
                                       stage_data.get("n"), stage_data.get("m"))
            mnns = visit.get("mnn") or []
            sh_values = visit.get("sh") or []
            lines = visit.get("line") or []
            start_date = visit.get("start") or visit.get("end")
            end_date = visit.get("end") or start_date
            mo_code = visit.get("code_mo") or DASH
            mo_name = visit.get("mo_name") or visit.get("mo_name_full") or DASH

            # One row per visit and ingredient; retain the visit as a separate row
            # when no medication is recorded.
            entries = mnns or [None]
            for mnn in entries:
                events.append({
                    "polis": polis, "code_mo": mo_code, "mo_name": mo_name,
                    "idcase": None, "n_sources": 1,
                    "date_inj": None, "date_z_1": start_date, "date_z_2": end_date,
                    "visit_date_z_1": start_date, "visit_date_z_2": end_date,
                    "event_type": "Лекарственная терапия" if mnn else "Визит (без лекарственной терапии)",
                    "mnn": mnn or DASH, "code_usl": DASH, "usl_name": DASH,
                    "sh": ", ".join(sh_values) or DASH,
                    "visit_lines": lines, "scheme_line": (scheme or {}).get("line") or [],
                    "scheme_idx": scheme_idx, "cycles_count": (scheme or {}).get("cycles_count", DASH),
                    "stage": stage_text,
                    "verdict": (verdict or {}).get("verdict", DASH),
                    "condition": (verdict or {}).get("condition", DASH),
                })

        events.sort(key=lambda e: (parse_dt(e.get("date_z_1")) or datetime(1900, 1, 1).date(),
                                   str(e.get("code_mo")), str(e.get("mnn"))))
        return events


    def _compact_nondrug_events(events):
        """Merge consecutive non-medication events into one block."""
        result = []
        pending = []

        def _flush():
            nonlocal pending
            if not pending:
                return
            if len(pending) == 1:
                result.append(pending[0])
            else:
                first, last = pending[0], pending[-1]
                n = len(pending)
                d1 = fmt_date(first["date_z_1"]) if first["date_z_1"] else DASH
                d2 = fmt_date(last["date_z_2"] or last["date_z_1"]) \
                     if (last["date_z_2"] or last["date_z_1"]) else DASH
                result.append({
                    **first,
                    "idcase":      f"×{n}",
                    "date_z_1":    first["date_z_1"],
                    "date_z_2":    last["date_z_2"] or last["date_z_1"],
                    "event_type":  f"Период: {n} визитов ({d1} — {d2})",
                    "mnn":         DASH,
                    "code_usl":    DASH,
                    "usl_name":    DASH,
                    "sh":          DASH,
                    "visit_lines": [],
                    "scheme_line": [],
                    "scheme_idx":  None,
                    "cycles_count": DASH,
                    "stage":       DASH,
                    "verdict":     DASH,
                    "condition":   DASH,
                })
            pending = []

        for ev in events:
            if ev["mnn"] == DASH:
                pending.append(ev)
            else:
                _flush()
                result.append(ev)
        _flush()
        return result


    def build_stages_timeline(polis, pipeline):
        """Build a stage timeline from available aggregated visits."""
        visits = (pipeline.get("_meta") or {}).get("all_visits_summary") or []
        by_date = {}
        for visit in visits:
            date = visit.get("start") or visit.get("end")
            stage = visit.get("stage") or {}
            code = stage.get("code")
            if date and code:
                by_date.setdefault(date, code)
        changes = []
        previous = None
        for date in sorted(by_date):
            code = by_date[date]
            if code != previous:
                changes.append({"date": date, "stage": code})
                previous = code
        return changes


    # ─────────────────────────────────────────────────────────────────────────────
    # Build worksheets 1, 3, and 4 from JSON
    # ─────────────────────────────────────────────────────────────────────────────

    BRCA_STATE_RU = {
        "PerformedPositive": "Мутация выявлена (BRCA1/2)",
        "PerformedNegative": "Мутация не выявлена (BRCA1/2)",
        "PerformedNoResult": "Тест заказан, результат не получен",
        "NoRecord":          "Нет записи о BRCA-тесте в реестре",
    }


    def _brca_status(pipeline: dict) -> str:
        """Resolve the four-state BRCA status from biomarker metadata."""
        meta = pipeline.get("_biomarkers_meta") or {}
        state = meta.get("brca_state")
        return BRCA_STATE_RU.get(str(state or ""), "Нет записи о BRCA-тесте в реестре")


    def _patient_period(meta):
        """Determine the observation period across all visits."""
        visits = meta.get("all_visits_summary") or []
        starts = [v.get("start") for v in visits if v.get("start")]
        if not starts:
            return DASH
        ends = [(v.get("end") or v.get("start")) for v in visits if v.get("start")]
        return f"{fmt_date(min(starts))} — {fmt_date(max(ends))}"


    def _verdict_scheme_index(schemes_verdicts, target_verdict):
        """Find the first scheme with the requested verdict."""
        for sv in schemes_verdicts:
            if sv.get("verdict") == target_verdict:
                return sv.get("index", DASH)
        return DASH


    def _patient_conditions(schemes_verdicts):
        """Collect unique condition IDs that contribute to the patient verdict."""
        seen = []
        for sv in schemes_verdicts:
            if sv.get("verdict") in ("COMPLIANT", "NON_COMPLIANT", "INSUFFICIENT_DATA"):
                cond = sv.get("condition")
                if not cond:
                    continue
                for cid in re.split(r"[;,]", str(cond)):
                    cid = cid.strip()
                    if cid and cid not in seen:
                        seen.append(cid)
        return "; ".join(seen) if seen else DASH


    def _priority_verdict(schemes_verdicts):
        """Resolve the final verdict using the defined status priority."""
        for target in ("NON_COMPLIANT", "INSUFFICIENT_DATA", "COMPLIANT"):
            if any(sv.get("verdict") == target for sv in schemes_verdicts):
                return target
        if schemes_verdicts:
            return schemes_verdicts[0].get("verdict", DASH)
        return DASH


    def _stage_at_diagnosis(pipeline):
        """Read the diagnosis-date stage from the current PRR block."""
        prr = pipeline.get("_prr") or {}
        stage = prr.get("stage_at_diagnosis") or {}
        if stage.get("figo"):
            return stage["figo"], "ПРР"
        return DASH, DASH


    def _prr_usdiag(pipeline):
        prr = pipeline.get("_prr") or {}
        if not prr.get("matched"):
            return DASH
        return prr.get("d_usdiag") or DASH


    def _build_patient_row(polis, pipeline, verdicts_data):
        """Build a row for worksheet 1, Summary."""
        meta = pipeline.get("_meta") or {}
        relapse = pipeline.get("relapse") or {}
        stage = pipeline.get("currentStage") or {}
        hist = pipeline.get("histology") or {}
        morphology_ref = _morphology_reference(hist, pipeline)
        sv = verdicts_data.get("schemes_verdicts") or []
        verdict = verdicts_data.get("verdict") or _priority_verdict(sv)
        stage_prr, stage_prr_src = _stage_at_diagnosis(pipeline)

        pfi_diag = meta.get("pfi_diagnosis")
        pfi_reason = (
            DASH if relapse.get("platinumFreeInterval") is not None
            else PFI_DIAGNOSIS_RU.get(str(pfi_diag or ""), pfi_diag or DASH)
        )

        return {
            "npolis":          polis,
            "icd10":           (pipeline.get("diagnosis") or {}).get("icd10", DASH),
            "description":     (pipeline.get("diagnosis") or {}).get("description", DASH),
            "stage_current":   stage.get("code") or DASH,
            "stage_prr":       stage_prr,
            "stage_prr_src":   stage_prr_src,
            "histology":       _histology_display(hist),
            "prr_morphology_name": _prr_morphology_name(pipeline, polis),
            "icdo_morphology": morphology_ref["icdo_name"],
            "who_morphology":  morphology_ref["who_name"],
            "who_status":      morphology_ref["who_status"],
            "grade":           hist.get("grade") or DASH,
            "brca":            _brca_status(pipeline),
            "brca_source":     ((pipeline.get("_biomarkers_meta") or {}).get("brca_result_source_field") or "РСС"),
            "pfi":             relapse.get("platinumFreeInterval") if relapse.get("platinumFreeInterval") is not None else DASH,
            "relapse_type":    RELAPSE_TYPE_RU.get(str(relapse.get("type") or ""), DASH),
            "visits":          meta.get("visits_count", 0),
            "period":          _patient_period(meta),
            "schemes_total":   meta.get("schemes_count", 0),
            "schemes_checked": (verdicts_data.get("summary") or {}).get("checked", 0),
            "verdict":         verdict,
            "conditions":      _patient_conditions(sv),
            "verdict_scheme":  _verdict_scheme_index(sv, verdict),
            "missing":         _translate_missing(meta.get("missing_fields") or []),
            
            "pfi_reason":      pfi_reason,
        }


    def _scheme_stage(pipeline, scheme_idx):
        """Determine the scheme stage from its first visit."""
        meta = pipeline.get("_meta") or {}
        schemes_meta = meta.get("schemes") or []
        visits_summary = meta.get("all_visits_summary") or []
        if scheme_idx < 1 or scheme_idx > len(schemes_meta):
            return DASH
        sm = schemes_meta[scheme_idx - 1]
        visit_ids = sm.get("visits") or []
        if not visit_ids:
            return DASH
        first_id = visit_ids[0]
        for v in visits_summary:
            if v.get("id") == first_id:
                st = v.get("stage")
                if not st:
                    return DASH
                return _format_stage(st.get("code"), st.get("t"),
                                     st.get("n"), st.get("m"))
        return DASH


    def _scheme_has_platinum(pipeline, scheme_idx):
        """Determine whether the scheme contains platinum."""
        meta = pipeline.get("_meta") or {}
        schemes_meta = meta.get("schemes") or []
        if scheme_idx < 1 or scheme_idx > len(schemes_meta):
            return DASH
        return "Да" if schemes_meta[scheme_idx - 1].get("has_platinum") else "Нет"


    def _build_scheme_row(polis, pipeline, sv):
        """Build a row for worksheet 3, Scheme Details."""
        idx = sv.get("index", 0)
        return {
            "npolis":       polis,
            "idx":          idx,
            "start":        sv.get("start"),
            "end":          sv.get("end"),
            "sh":           ", ".join(sv.get("sh") or []) or DASH,
            "mnn":          ", ".join(sv.get("mnn") or []) or DASH,
            "line":         (sv.get("line") or []) + [f"Этап: {x}" for x in ((pipeline.get("_meta") or {}).get("schemes") or [])[idx - 1].get("therapy_phase_labels", [])] if idx and idx <= len((pipeline.get("_meta") or {}).get("schemes") or []) else (sv.get("line") or []),
            "line_conf":    sv.get("line_confidence") or DASH,
            "stage_at":     _scheme_stage(pipeline, idx),
            "pfi_at":       sv.get("pfi_at_scheme"),
            "platinum":     _scheme_has_platinum(pipeline, idx),
            "cycles":       sv.get("cycles_count", 0),
            "verdict":      sv.get("verdict", DASH),
            "condition":    sv.get("condition") or DASH,
        }


    def _build_check_row(polis, pipeline, sv, chk):
        """Build a row for worksheet 4, Condition Checks."""
        missing = list(chk.get("missing_fields") or [])
        if not missing:
            missing = list(chk.get("applicability_missing_fields") or [])
        missing_params = "; ".join(
            MISSING_FIELD_RU.get(str(f), str(f)) for f in missing
        ) or DASH
        missing_status = "; ".join(
            f"{MISSING_FIELD_RU.get(str(f), str(f))} → {_missing_status(f, pipeline)}"
            for f in missing
        ) or DASH

        return {
            "polis":               polis,
            "idx":                 sv.get("index"),
            "mnn":                 ", ".join(sv.get("mnn") or []) or DASH,
            "condition_id":        chk.get("condition_id"),
            "condition_name":      chk.get("condition_label") or DASH,
            "condition_type":      chk.get("condition_type"),
            "result":              chk.get("result"),
            "guideline_reference": chk.get("guideline_reference") or DASH,
            "requires_text":       chk.get("requires_text") or DASH,
            "applies_to_icd10":    chk.get("applies_to_icd10"),
            "missing_params":      missing_params,
            "missing_status":      missing_status,
        }


    # ─────────────────────────────────────────────────────────────────────────────
    # Formatting
    # ─────────────────────────────────────────────────────────────────────────────

    def write_header(ws, headers, widths, header_row=1):
        """Format table headers, column widths, and alignment."""
        for col, h in enumerate(headers, 1):
            c = ws.cell(row=header_row, column=col, value=h)
            c.font      = FONT_HEADER
            c.fill      = FILL_HEADER
            c.alignment = ALIGN_CENTER
            c.border    = BORDER
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.row_dimensions[header_row].height = 50


    def apply_borders(ws, first_row, last_row, n_cols):
        """Apply thin cell borders and a medium outer border."""
        for r in range(first_row, last_row + 1):
            for c in range(1, n_cols + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = Border(
                    left=MEDIUM if c == 1 else THIN,
                    right=MEDIUM if c == n_cols else THIN,
                    top=MEDIUM if r == first_row else THIN,
                    bottom=MEDIUM if r == last_row else THIN,
                )


    def apply_group_dividers(ws, first_data_row, last_row, n_cols, key_col=1):
        """Add a medium top border when the key column value changes."""
        prev = ws.cell(row=first_data_row, column=key_col).value
        for r in range(first_data_row + 1, last_row + 1):
            curr = ws.cell(row=r, column=key_col).value
            if curr != prev:
                for c in range(1, n_cols + 1):
                    cell = ws.cell(row=r, column=c)
                    b = cell.border
                    cell.border = Border(
                        left=b.left or THIN,
                        right=b.right or THIN,
                        top=MEDIUM,
                        bottom=b.bottom or THIN,
                    )
            prev = curr


    def add_autofilter(ws, n_cols, header_row):
        """Enable autofilter on the header row."""
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(n_cols)}{ws.max_row}"


    def fill_verdict_cell(cell, verdict):
        """Apply verdict-specific fill and font formatting."""
        if verdict == "COMPLIANT":
            cell.fill = FILL_COMPLIANT
            cell.font = FONT_COMPLIANT
        elif verdict == "NON_COMPLIANT":
            cell.fill = FILL_NONCOMPLIANT
            cell.font = FONT_NONCOMPL
        elif verdict == "SKIPPED":
            cell.fill = FILL_SKIPPED
        elif verdict == "NOT_APPLICABLE":
            cell.fill = FILL_NA


    def fill_check_result_cell(cell, result, ctype):
        """Apply formatting to worksheet 4, Condition Checks."""
        ctype_ru = CONDITION_TYPE_RU.get(ctype, ctype)
        if result == "MATCH":
            if ctype_ru == "Противопоказание":
                cell.fill = FILL_NONCOMPLIANT
                cell.font = FONT_NONCOMPL
            else:
                cell.fill = FILL_COMPLIANT
                cell.font = FONT_COMPLIANT
        elif result == "INSUFFICIENT":
            cell.fill = FILL_WARNING
            cell.font = FONT_WARN
        elif result == "NO_MATCH":
            cell.fill = FILL_SKIPPED


    def _note_row(ws, row: int, text: str, n_cols: int, height: int = 70) -> None:
        """Add an informational note above the table."""
        ws.cell(row=row, column=1, value=text)
        ws.cell(row=row, column=1).font      = FONT_NORMAL
        ws.cell(row=row, column=1).fill      = FILL_HEADER
        ws.cell(row=row, column=1).alignment = ALIGN_LEFT
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=n_cols)
        ws.row_dimensions[row].height = height


    # ═════════════════════════════════════════════════════════════════════════════

    # ═════════════════════════════════════════════════════════════════════════════

    print("\nПодготовка данных")
    print(f"  Каталог: {POLISY_FOLDER}")
    POLISY = _discover_polisy(POLISY_FOLDER)
    print(f"  Найдено пациентов: {len(POLISY)}")
    print("  Чтение JSON-файлов...")
    timeline_rows  = []
    stages_data    = {}
    patients_rows  = []
    schemes_rows   = []
    checks_rows    = []

    CONDITION_CATALOG = {}

    ALL_VERDICTS = {}
    for polis in POLISY:
        vd = load_json(POLISY_FOLDER / f"patient_{polis}_verdicts.json")
        if vd:
            ALL_VERDICTS[polis] = vd
            for sv in vd.get("schemes_verdicts", []):
                for chk in sv.get("all_checks", []):
                    cid = chk.get("condition_id")
                    if cid and cid not in CONDITION_CATALOG:
                        CONDITION_CATALOG[cid] = {
                            "label":            chk.get("condition_label") or DASH,
                            "source":           chk.get("guideline_reference") or DASH,
                            "requires":         chk.get("requires_text") or DASH,
                            "applies_to_icd10": chk.get("applies_to_icd10"),
                            "type":             chk.get("condition_type"),
                        }

    for polis in POLISY:
        pipeline      = load_json(POLISY_FOLDER / f"patient_{polis}_pipeline.json")
        verdicts_data = load_json(POLISY_FOLDER / f"patient_{polis}_verdicts.json")
        raw           = None

        if not pipeline or not verdicts_data:
            print(f"  [!] {polis}: pipeline or verdict JSON is missing; skipping")
            continue

        timeline_rows += build_timeline_for_patient(polis, pipeline, verdicts_data)
        stages_data[polis] = build_stages_timeline(polis, pipeline)

        patients_rows.append(_build_patient_row(polis, pipeline, verdicts_data))

        for sv in verdicts_data.get("schemes_verdicts", []):
            schemes_rows.append(_build_scheme_row(polis, pipeline, sv))
            for chk in sv.get("all_checks", []):
                if chk.get("applies_to_icd10") == "C56":
                    checks_rows.append(_build_check_row(polis, pipeline, sv, chk))

    print("\nПодготовлено к выгрузке")
    print(f"  Пациентов:             {len(patients_rows):>6}")
    print(f"  Событий в хронологии:  {len(timeline_rows):>6}")
    print(f"  Схем лечения:          {len(schemes_rows):>6}")
    print(f"  Проверок условий:      {len(checks_rows):>6}")


    # ═════════════════════════════════════════════════════════════════════════════
    # Workbook
    # ═════════════════════════════════════════════════════════════════════════════

    wb = Workbook()



    ws1 = wb.active
    if ws1 is None:
        ws1 = wb.create_sheet()
    ws1.title = "1. Сводка"

    _note_row(
        ws1, 1,
        "Назначение листа: итоговая информация по каждому пациенту.\n"
        "Что внутри: вердикт, ключевые клинические параметры, отсутствующие данные.\n"
        "Источники данных: «Стадия (текущая)» — РСС (последний визит); "
        "«Стадия на дату диагноза», «Гистология», «Grade» — ПРР (Популяционный раковый регистр); «Морфология по ICD-O» — внешний справочник; «Сверка WHO» — перечни клинического эксперта. "
        "При отсутствии записи в ПРР — «—».\n"
        "Расшифровка вердиктов: COMPLIANT — соответствует, NON_COMPLIANT — не соответствует, "
        "INSUFFICIENT_DATA — недостаточно данных, SKIPPED — пропущено, NOT_APPLICABLE — не применимо.",
        n_cols=27, height=110,
    )

    h1 = ["№", "Полис", "МКБ-10", "Диагноз",
          "Стадия (текущая)", "Стадия на дату диагноза",
          "Гистология (код / метка КР)", "Наименование морфологии (ПРР)",
          "Морфология по ICD-O", "Наименование по WHO", "Сверка с WHO", "Grade",
          "BRCA-статус", "BRCA-источник",
          "PFI, мес.", "Причина отсутствия PFI",
          "Тип рецидива", "Визитов", "Период наблюдения",
          "Схем всего", "Схем проверено", "Итоговый вердикт",
          "Условие (название)", "Условие (ID)", "Источник (КР-547)",
          "№ схемы вердикта", "Отсутствующие данные"]
    w1 = [5, 22, 8, 14,
          16, 20,
          24, 48, 42, 38, 48, 10,
          32, 16,
          10, 24,
          22, 10, 24,
          10, 12, 18,
          55, 46, 24,
          12, 40]
    write_header(ws1, h1, w1, header_row=2)
    for i, p in enumerate(patients_rows, 1):
        row = i + 2
        name_c, id_c = split_conditions(p["conditions"])
        src_c = condition_source(p["conditions"])

        vals = [i, p["npolis"], p["icd10"], p["description"],
                p["stage_current"], p["stage_prr"],
                p["histology"], p["prr_morphology_name"], p["icdo_morphology"],
                p["who_morphology"], p["who_status"], p["grade"],
                p["brca"], p["brca_source"],
                p["pfi"], p["pfi_reason"],
                p["relapse_type"], p["visits"], p["period"],
                p["schemes_total"], p["schemes_checked"], p["verdict"],
                name_c, id_c, src_c, p["verdict_scheme"], p["missing"]]
        for col, v in enumerate(vals, 1):
            c = ws1.cell(row=row, column=col, value=v)
            c.font      = FONT_NORMAL
            c.alignment = ALIGN_CENTER if col in (1, 3, 5, 6, 7, 12, 13, 15, 16, 18, 20, 21, 26) else ALIGN_LEFT
            c.border    = BORDER
            if col == 22:
                fill_verdict_cell(c, v)
        ws1.row_dimensions[row].height = 65
    apply_borders(ws1, 2, ws1.max_row, len(h1))
    apply_group_dividers(ws1, 3, ws1.max_row, len(h1), key_col=2)
    add_autofilter(ws1, len(h1), header_row=2)
    ws1.freeze_panes = "C3"



    timeline_by_polis = {}
    for ev in timeline_rows:
        timeline_by_polis.setdefault(ev["polis"], []).append(ev)

    h2 = ["№", "Полис", "Код МО", "МО", "idcase", "Дата начала", "Дата окончания",
          "Период госпитализации", "Тип события", "Препарат (МНН)",
          "Код услуги", "Наименование услуги",
          "Код КСГ", "Линия визита", "Линия схемы", "Схема №", "Циклов в схеме",
          "Стадия", "Вердикт", "Условие (название)", "Условие (ID)",
          "Источников", "Уникальный визит"]
    w2 = [5, 22, 10, 28, 8, 12, 12, 24, 30, 22, 14, 30, 12, 14, 14, 8, 12, 22, 18, 50, 46, 10, 18]

    if not POLISY:
        ws = wb.create_sheet("2. Хронология лечения")
        _note_row(ws, 1, "Нет пациентов в папке — лист пуст.", n_cols=1, height=30)
    else:
        for i, polis in enumerate(POLISY, 1):
            events = timeline_by_polis.get(polis, [])
            ws = wb.create_sheet(f"2.{i} {polis}")

            _note_row(
                ws, 1,
                f"Пациент: {polis}\n"
                "Назначение листа: полная история лечения из реестра счетов по датам. "
                "События отсортированы по дате.\n"
                "Что внутри: препараты, услуги, операции, ЛТ — отдельными строками, "
                "сгруппированными по коду МО и idcase (госпитализации). "
                "Если один препарат вводился в одну дату по разным схемам — это отдельные строки.\n"
                "Дата начала / окончания — дата конкретного события (введения препарата или услуги). "
                "Период госпитализации — весь кейс (date_z_1 — date_z_2) из реестра.\n"
                "Расшифровка вердиктов: COMPLIANT — соответствует, NON_COMPLIANT — не соответствует, "
                "INSUFFICIENT_DATA — недостаточно данных, SKIPPED — пропущено, NOT_APPLICABLE — не применимо.",
                n_cols=23, height=110,
            )

            write_header(ws, h2, w2, header_row=3)

            for j, ev in enumerate(events, 1):
                row = j + 3
                name_c, id_c = (split_conditions(ev["condition"])
                                if ev["condition"] != DASH else (DASH, DASH))

                if ev["date_inj"]:
                    d_start = fmt_date(ev["date_inj"])
                    d_end   = fmt_date(ev["date_inj"])
                else:
                    d_start = fmt_date(ev["date_z_1"])
                    d_end   = fmt_date(ev["date_z_2"])

                period_z1 = ev.get("visit_date_z_1", ev["date_z_1"])
                period_z2 = ev.get("visit_date_z_2", ev["date_z_2"])
                uniq_visit = f"{ev['idcase']} ({ev['code_mo']})"

                vals = [
                    j,
                    ev["polis"],
                    ev.get("code_mo", DASH),
                    _normalize_quotes(ev.get("mo_name", DASH)),
                    ev["idcase"] or DASH,
                    d_start,
                    d_end,
                    fmt_period(period_z1, period_z2),
                    ev["event_type"],
                    ev["mnn"],
                    ev["code_usl"],
                    ev["usl_name"],
                    ev["sh"],
                    line_str(ev["visit_lines"]),
                    line_str(ev["scheme_line"]),
                    ev["scheme_idx"] if ev["scheme_idx"] else DASH,
                    ev["cycles_count"],
                    ev["stage"],
                    ev["verdict"],
                    name_c,
                    id_c,
                    ev.get("n_sources", 1),
                    uniq_visit,
                ]
                for col, v in enumerate(vals, 1):
                    c = ws.cell(row=row, column=col, value=v)
                    c.font      = FONT_NORMAL
                    c.alignment = ALIGN_CENTER if col in (1, 3, 5, 6, 7, 11, 13, 14, 15, 16, 17, 19, 22) else ALIGN_LEFT
                    c.border    = BORDER
                    if col == 19 and ev["verdict"] in ("COMPLIANT", "NON_COMPLIANT", "SKIPPED", "NOT_APPLICABLE", "INSUFFICIENT_DATA"):
                        fill_verdict_cell(c, ev["verdict"])
                    if ev["mnn"] == DASH:
                        c.fill = FILL_EVENT
                    if col == 22 and v > 1:
                        c.fill = FILL_WARNING
                        c.font = FONT_WARN
                ws.row_dimensions[row].height = 35

            apply_borders(ws, 3, ws.max_row, len(h2))
            add_autofilter(ws, len(h2), header_row=3)
            ws.freeze_panes = "F4"



    ws3 = wb.create_sheet("3. Построчно по схемам")

    _note_row(
        ws3, 1,
        "Назначение листа: агрегированный взгляд на схемы лечения.\n"
        "Что внутри: схемы с датами, составом, линией и вердиктом.\n"
        "Расшифровка вердиктов: COMPLIANT — соответствует, NON_COMPLIANT — не соответствует, "
        "INSUFFICIENT_DATA — недостаточно данных, SKIPPED — пропущено, NOT_APPLICABLE — не применимо.",
        n_cols=17, height=65,
    )

    h3 = ["Полис", "№ схемы", "Дата начала", "Дата окончания", "Код КСГ",
          "Препараты (МНН)", "Линия", "Достоверность линии",
          "Стадия на момент схемы", "PFI на момент схемы", "Платина",
          "Циклов (по уник. датам)", "Вердикт",
          "Условие (название)", "Условие (ID)", "Источник (КР-547)",
          "Комментарий эксперта"]
    w3 = [22, 8, 12, 12, 12, 32, 16, 16, 18, 14, 10, 14, 18, 50, 46, 24, 30]
    write_header(ws3, h3, w3, header_row=3)
    for i, s in enumerate(schemes_rows, 1):
        row = i + 3
        name_c, id_c = split_conditions(s["condition"])
        src_c = condition_source(s["condition"])

        vals = [s["npolis"], s["idx"], fmt_date(s["start"]), fmt_date(s["end"]),
                s["sh"], s["mnn"], line_str(s["line"]), s["line_conf"],
                s["stage_at"],
                s["pfi_at"] if s["pfi_at"] is not None else "н/д",
                s["platinum"], s["cycles"],
                s["verdict"],
                name_c, id_c, src_c, ""]
        for col, v in enumerate(vals, 1):
            c = ws3.cell(row=row, column=col, value=v)
            c.font      = FONT_NORMAL
            c.alignment = ALIGN_CENTER if col in (2, 3, 4, 5, 7, 8, 10, 11, 12) else ALIGN_LEFT
            c.border    = BORDER
            if col == 13:
                fill_verdict_cell(c, s["verdict"])
            if col == 17:
                c.fill = FILL_EXPERT
        ws3.row_dimensions[row].height = 55
    apply_borders(ws3, 3, ws3.max_row, len(h3))
    apply_group_dividers(ws3, 4, ws3.max_row, len(h3), key_col=1)
    add_autofilter(ws3, len(h3), header_row=3)
    ws3.freeze_panes = "B4"



    ws4 = wb.create_sheet("4. Проверка условий")
    _note_row(
        ws4, 1,
        "Назначение листа: матрица «схема × условие КР».\n"
        "Что внутри: какие условия проверялись для каждой схемы и с каким результатом.\n"
        "Расшифровка вердиктов: COMPLIANT — соответствует, NON_COMPLIANT — не соответствует, "
        "INSUFFICIENT_DATA — недостаточно данных, SKIPPED — пропущено, NOT_APPLICABLE — не применимо.\n"
        "Статусы параметров в колонке «Статус параметра»: «нет записи в реестре» / «нет записи в ПРР» — "
        "данных в источнике нет вообще; «поле не заполнено в ПРР» / «НЕТ СВЕДЕНИЙ в ПРР (код 0)» — "
        "запись есть, но значение не определено; «не входит в реестр» — поля в источнике "
        "принципиально нет (например, RECIST).",
        n_cols=12, height=95,
    )

    _legend_header_row = 2
    _legend_data = [
        ("MATCH (положительное)",
         "Положительное условие применимо и выполнено → схема СООТВЕТСТВУЕТ КР-547.",
         FILL_COMPLIANT, FONT_COMPLIANT),
        ("MATCH (противопоказание)",
         "Противопоказание применимо и выполнено → схема НАРУШАЕТ КР-547.",
         FILL_NONCOMPLIANT, FONT_NONCOMPL),
        ("NO_MATCH",
         "Условие проверено, но к этой схеме НЕПРИМЕНИМО (другая линия, другой состав препаратов). "
         "Не ошибка, а корректный результат проверки.",
         FILL_SKIPPED, FONT_NORMAL),
        ("INSUFFICIENT",
         "Условие применимо, но в реестре НЕ ХВАТАЕТ ДАННЫХ для вердикта.",
         FILL_WARNING, FONT_WARN),
    ]

    ws4.merge_cells(start_row=_legend_header_row, start_column=2,
                    end_row=_legend_header_row, end_column=6)
    c = ws4.cell(row=_legend_header_row, column=1, value="Статус")
    c.fill = FILL_HEADER
    c.font = FONT_HEADER
    c.alignment = ALIGN_CENTER
    c.border = BORDER
    c = ws4.cell(row=_legend_header_row, column=2, value="Что означает")
    c.fill = FILL_HEADER
    c.font = FONT_HEADER
    c.alignment = ALIGN_CENTER
    c.border = BORDER
    for col in range(2, 7):
        ws4.cell(row=_legend_header_row, column=col).fill = FILL_HEADER
        ws4.cell(row=_legend_header_row, column=col).border = BORDER

    for i, (label, desc, fill, font) in enumerate(_legend_data, start=1):
        r = _legend_header_row + i
        c1 = ws4.cell(row=r, column=1, value=label)
        c1.fill = fill
        c1.font = font
        c1.alignment = ALIGN_CENTER
        c1.border = BORDER
        ws4.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        c2 = ws4.cell(row=r, column=2, value=desc)
        c2.font = FONT_NORMAL
        c2.alignment = ALIGN_LEFT
        c2.border = BORDER
        for col in range(2, 7):
            ws4.cell(row=r, column=col).border = BORDER
        ws4.row_dimensions[r].height = 32

    _header_row_4 = _legend_header_row + len(_legend_data) + 2  

    h4 = ["Полис", "№ схемы", "Препараты", "ID условия", "Название условия",
          "Что требует", "Источник (КР-547)", "Тип условия", "Результат",
          "Отсутствующий параметр", "Статус параметра", "Комментарий эксперта"]
    w4 = [22, 8, 32, 46, 44, 40, 24, 18, 12, 40, 55, 30]
    write_header(ws4, h4, w4, header_row=_header_row_4)

    for i, chk in enumerate(checks_rows, 1):
        row = _header_row_4 + i
        ctype_ru = CONDITION_TYPE_RU.get(chk["condition_type"], chk["condition_type"])

        vals = [chk["polis"], chk["idx"], chk["mnn"], chk["condition_id"],
                chk["condition_name"], chk["requires_text"],
                chk["guideline_reference"], ctype_ru, chk["result"],
                chk["missing_params"], chk["missing_status"], ""]
        for col, v in enumerate(vals, 1):
            c = ws4.cell(row=row, column=col, value=v)
            c.font      = FONT_NORMAL
            c.alignment = ALIGN_CENTER if col in (2, 8, 9) else ALIGN_LEFT
            c.border    = BORDER
            if col == 9:
                fill_check_result_cell(c, v, ctype_ru)
            if col == 10 and v != DASH:
                c.fill = FILL_WARNING
            if col == 11 and v != DASH:
                c.fill = FILL_WARNING
            if col == 12:
                c.fill = FILL_EXPERT
        ws4.row_dimensions[row].height = 55
    apply_borders(ws4, _header_row_4, ws4.max_row, len(h4))
    apply_group_dividers(ws4, _header_row_4 + 1, ws4.max_row, len(h4), key_col=1)
    add_autofilter(ws4, len(h4), header_row=_header_row_4)
    ws4.freeze_panes = f"B{_header_row_4 + 1}"



    ws5 = wb.create_sheet("5. Справочник условий")
    _note_row(
        ws5, 1,
        "Назначение листа: расшифровка ID условий.\n"
        "Что внутри: что требует каждое условие, источник в КР-547.",
        n_cols=5, height=50,
    )
    h5 = ["ID условия", "Название", "Что требует", "Источник (КР-547)", "Тип"]
    w5 = [46, 60, 44, 30, 18]
    write_header(ws5, h5, w5, header_row=3)

    c56_ids = sorted(
        [cid for cid, meta in CONDITION_CATALOG.items()
            if meta.get("applies_to_icd10") == "C56"],
        key=lambda cid: (
            CONDITION_CATALOG[cid].get("type") == "contraindication",
            cid,
        ),
    )

    for i, cid in enumerate(c56_ids, 1):
        row = i + 3
        meta = CONDITION_CATALOG[cid]
        typ_ru = CONDITION_TYPE_RU.get(meta["type"], meta["type"])
        vals = [cid, meta["label"], meta["requires"], meta["source"], typ_ru]
        for col, v in enumerate(vals, 1):
            c = ws5.cell(row=row, column=col, value=v)
            c.font      = FONT_NORMAL
            c.alignment = ALIGN_CENTER if col == 5 else ALIGN_LEFT
            c.border    = BORDER
            if col == 5:
                c.fill = FILL_NONCOMPLIANT if v == "Противопоказание" else FILL_COMPLIANT
        ws5.row_dimensions[row].height = 40
    apply_borders(ws5, 3, ws5.max_row, len(h5))
    add_autofilter(ws5, len(h5), header_row=3)
    ws5.freeze_panes = "A4"



    ws6 = wb.create_sheet("6. Стадии по датам")
    _note_row(
        ws6, 1,
        "Назначение листа: хронология изменения стадии в реестре.\n"
        "Что внутри: все встречающиеся стадии с датами смены, стадия на дату установления диагноза, "
        "источник стадии.\n"
        "Источники данных: «Дата начала заболевания (по МКБ)» и «Хронология стадий в реестре» — "
        "агрегированные визиты РСС (в первой колонке — дата первого визита с заполненной стадией); "
        "«Дата установления диагноза (ПРР)» и «Стадия на дату начала» — ПРР "
        "(Популяционный раковый регистр). Две даты могут расходиться — это нормально "
        "(реестр ОМС и Раковый регистр — разные системы). При отсутствии записи в ПРР — «—».",
        n_cols=8, height=110,
    )

    h6 = ["Полис", "Дата начала заболевания (по МКБ)",
          "Дата установления диагноза (ПРР)",
          "Стадия на дату начала", "Источник стадии",
          "Хронология стадий в реестре (дата: стадия)",
          "Все уникальные стадии",
          "Примечание эксперта"]
    w6 = [22, 24, 22, 20, 20, 55, 22, 40]
    write_header(ws6, h6, w6, header_row=3)

    for i, polis in enumerate(POLISY, 1):
        row = i + 3
        changes = stages_data.get(polis) or []
        chronological = " → ".join(
            f"{fmt_date(ch['date'])}: {ch['stage']}" for ch in changes
        ) if changes else DASH
        unique_stages = ", ".join(sorted({ch["stage"] for ch in changes})) if changes else DASH
        first_date    = changes[0]["date"] if changes else None

        pipeline = load_json(POLISY_FOLDER / f"patient_{polis}_pipeline.json") or {}
        stage_prr, stage_prr_src = _stage_at_diagnosis(pipeline)
        usdiag_prr = _prr_usdiag(pipeline)  

        vals = [
            polis,
            fmt_date(first_date) if first_date else DASH,
            fmt_date(usdiag_prr),
            stage_prr,
            stage_prr_src,
            chronological,
            unique_stages,
            "",
        ]
        for col, v in enumerate(vals, 1):
            c = ws6.cell(row=row, column=col, value=v)
            c.font      = FONT_NORMAL
            c.alignment = ALIGN_CENTER if col in (1, 2, 3, 4, 5, 7) else ALIGN_LEFT
            c.border    = BORDER
            if col == 8:  
                c.fill = FILL_EXPERT
        ws6.row_dimensions[row].height = 70
    apply_borders(ws6, 3, ws6.max_row, len(h6))
    add_autofilter(ws6, len(h6), header_row=3)
    ws6.freeze_panes = "B4"


    # ─────────────────────────────────────────────────────────────────────────────
    # Save workbook
    # ─────────────────────────────────────────────────────────────────────────────

    OUTPUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUTPUT_XLSX)
    print("\n" + "═" * 68)
    print("ЭКСПОРТ ЗАВЕРШЁН")
    print("═" * 68)
    print(f"Excel-файл: {OUTPUT_XLSX}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
