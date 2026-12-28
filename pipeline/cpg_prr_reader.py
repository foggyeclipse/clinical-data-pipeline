#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load and normalize data from the PRR workbook."""
from __future__ import annotations

import sys
import warnings
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────


ICD10_PREFIX_OVARIAN = "C56"




STEP_DIF_TO_GRADE: dict[str, str | None] = {
    "0": None,   
    "1": "G1",   
    "2": "G2",   
    "3": "G3",   
    "4": "G4",   
    
}

SHEET_PATIENT = "T_PATIENT"
SHEET_DIAGNOZ = "T_DIAGNOZ"
SHEET_SOST    = "T_SOST_OPUH_PROC"
SHEET_XIMIO   = "T_XIMIO_THERAPY"


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

def _read_sheet_as_dicts(ws) -> list[dict]:
    """Read a worksheet as dictionaries using the first row as headers."""
    if ws is None:
        return []
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    out = []
    for row in rows[1:]:
        d = {}
        for i, h in enumerate(headers):
            if h:
                d[h] = row[i] if i < len(row) else None
        out.append(d)
    return out


def _exact(rows: list[dict], *candidates: str) -> str | None:
    """Match a column name exactly to avoid confusing similarly named fields."""
    if not rows:
        return None
    headers = list(rows[0].keys())
    for c in candidates:
        if c in headers:
            return c
    return None


def _iso_date(v) -> str | None:
    """datetime/date/str → 'YYYY-MM-DD'."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    s = s.split("T")[0].split(" ")[0]
    return s or None


def _to_int(v) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


def _norm_code(v) -> str:
    """Normalize Excel cell values to strings without trailing decimal zeros."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _normalize_polis(v) -> str:
    """Normalize the policy identifier used to join PRR and pipeline records."""
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _extract_figo(name: str | None) -> str | None:
    """Remove the stage label and retain the normalized stage code."""
    if not name:
        return None
    s = name.strip()
    for prefix in ("СТАДИЯ ", "Стадия ", "СТАДИЯ", "Стадия"):
        if s.upper().startswith(prefix.upper()):
            s = s[len(prefix):].strip()
            break
    return s or None


# ─────────────────────────────────────────────────────────────────────────────
# Worksheet parsers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_patients(rows: list[dict]) -> dict[str, int]:
    """T_PATIENT → {polis: id_patient}."""
    if not rows:
        return {}
    col_polis = _exact(rows, "ПОЛИС ИЗ СПИСКА", "ENP_OMS", "NPOLIS")
    col_id    = _exact(rows, "ID_PATIENT")
    if not col_polis or not col_id:
        return {}
    result: dict[str, int] = {}
    for r in rows:
        polis  = _normalize_polis(r.get(col_polis))
        id_pat = _to_int(r.get(col_id))
        if polis and id_pat is not None and polis not in result:
            result[polis] = id_pat
    return result


def _parse_diagnoses(rows: list[dict]) -> dict[int, list[dict]]:
    """T_DIAGNOZ → {id_patient: [diagnosis, ...]}."""
    if not rows:
        return {}
    col_id_pat    = _exact(rows, "ID_NUM_PATIENT")
    col_id_diag   = _exact(rows, "ID_DIAGNOZ")
    col_icd10     = _exact(rows, "DIAGNOZ: КОД МКБ-10", "DIAGNOZ_КОД")
    col_d_usdiag  = _exact(rows, "D_USDIAG")
    col_morph_code = _exact(rows, "MORFSTROPUX: КОД")
    col_morph_name = _exact(rows, "MORFSTROPUX: НАИМЕНОВАНИЕ")
    col_morph_raw  = _exact(rows, "MORFSTROPUX")
    col_step_code  = _exact(rows, "STEP_DIF: КОД")
    col_step_name  = _exact(rows, "STEP_DIF: НАИМЕНОВАНИЕ")
    col_step_raw   = _exact(rows, "STEP_DIF")
    col_stage_code = _exact(rows, "STAGE: КОД")
    col_stage_name = _exact(rows, "STAGE: НАИМЕНОВАНИЕ")
    col_stage_raw  = _exact(rows, "STAGE")

    if not col_id_pat:
        return {}

    result: dict[int, list[dict]] = {}
    for r in rows:
        id_pat = _to_int(r.get(col_id_pat))
        if id_pat is None:
            continue
        diag = {
            "id_diagnoz": _to_int(r.get(col_id_diag)) if col_id_diag else None,
            "icd10":      (str(r.get(col_icd10) or "").strip().upper()
                           if col_icd10 else ""),
            "d_usdiag":   _iso_date(r.get(col_d_usdiag)) if col_d_usdiag else None,
            "morph_code": _norm_code(r.get(col_morph_code)) if col_morph_code else "",
            "morph_name": (str(r.get(col_morph_name)).strip()
                           if r.get(col_morph_name) else None) if col_morph_name else None,
            "morph_raw":  r.get(col_morph_raw) if col_morph_raw else None,
            "step_code":  _norm_code(r.get(col_step_code)) if col_step_code else "",
            "step_name":  (str(r.get(col_step_name)).strip()
                           if r.get(col_step_name) else None) if col_step_name else None,
            "step_raw":   r.get(col_step_raw) if col_step_raw else None,
            "stage_code": _norm_code(r.get(col_stage_code)) if col_stage_code else "",
            "stage_name": (str(r.get(col_stage_name)).strip()
                           if r.get(col_stage_name) else None) if col_stage_name else None,
            "stage_raw":  r.get(col_stage_raw) if col_stage_raw else None,
        }
        result.setdefault(id_pat, []).append(diag)
    return result


def _classify_sost_event(code_old: str, code_new: str) -> dict:
    """Source-derived event candidates; not a clinical adjudication."""
    old_map = {
        "3": "recurrence_candidate",
        "7": "stabilization_record",
        "10": "progression_candidate",
        "11": "marker_recurrence_candidate",
        "14": "continued_tumor_growth_candidate",
        "15": "continued_metastases_growth_candidate",
    }
    new_map = {
        "00": "unknown_state",
        "01": "no_recurrence_or_metastases_recorded",
        "03": "organ_recurrence_candidate",
        "09": "systemic_progression_candidate",
    }
    old_type = old_map.get(code_old) if code_old else None
    new_type = new_map.get(code_new) if code_new else None
    candidates = [x for x in (old_type, new_type) if x]
    if any(x in {"progression_candidate", "continued_tumor_growth_candidate",
                 "continued_metastases_growth_candidate", "systemic_progression_candidate"}
           for x in candidates):
        category = "progression_candidate"
    elif any(x in {"recurrence_candidate", "organ_recurrence_candidate",
                   "marker_recurrence_candidate"} for x in candidates):
        category = "recurrence_candidate"
    elif "stabilization_record" in candidates:
        category = "stabilization_record"
    elif "no_recurrence_or_metastases_recorded" in candidates:
        category = "no_recurrence_or_metastases_recorded"
    elif "unknown_state" in candidates:
        category = "unknown"
    else:
        category = "unclassified"
    return {
        "old_code_candidate": old_type,
        "new_code_candidate": new_type,
        "candidate_categories": candidates,
        "event_category_candidate": category,
        "requires_expert_validation": True,
    }


def _parse_sost(rows: list[dict]) -> dict[int, list[dict]]:
    """T_SOST_OPUH_PROC → preserve both legacy and current source fields."""
    if not rows:
        return {}
    col_id = _exact(rows, "ID")
    col_id_pat = _exact(rows, "ID_NUM_PATIENT")
    col_id_diag = _exact(rows, "ID_NUM_DIAGNOZ")
    col_icd10 = _exact(rows, "ДИАГНОЗ: КОД МКБ-10")
    col_date = _exact(rows, "D_REGIS")
    col_code_old = _exact(rows, "CODE_SOST")
    col_name_old = _exact(rows, "CODE_SOST: НАИМЕНОВАНИЕ (до в.186)",
                          "CODE_SOST: НАИМЕНОВАНИЕ")
    col_code_new = _exact(rows, "SOST_OPUH_PROC")
    col_name_new = _exact(rows, "SOST_OPUH_PROC: НАИМЕНОВАНИЕ")
    if not col_id_pat:
        return {}

    result: dict[int, list[dict]] = {}
    for r in rows:
        id_pat = _to_int(r.get(col_id_pat))
        if id_pat is None:
            continue
        code_old = _norm_code(r.get(col_code_old)) if col_code_old else ""
        code_new = _norm_code(r.get(col_code_new)) if col_code_new else ""
        name_old = (str(r.get(col_name_old)).strip()
                    if col_name_old and r.get(col_name_old) else None)
        name_new = (str(r.get(col_name_new)).strip()
                    if col_name_new and r.get(col_name_new) else None)
        classification = _classify_sost_event(code_old, code_new)
        # Skip fully empty status rows, but retain code 00.
        if not any((code_old, code_new, name_old, name_new)):
            continue
        result.setdefault(id_pat, []).append({
            "source_record_id": _to_int(r.get(col_id)) if col_id else None,
            "id_diagnoz": _to_int(r.get(col_id_diag)) if col_id_diag else None,
            "icd10": str(r.get(col_icd10) or "").strip().upper() or None if col_icd10 else None,
            "date_detected": _iso_date(r.get(col_date)) if col_date else None,
            "code_sost": code_old or None,
            "code_sost_name": name_old,
            "sost_opuh_proc": code_new or None,
            "sost_opuh_proc_name": name_new,
            **classification,
            "provenance": {
                "table": "T_SOST_OPUH_PROC",
                "date_field": "D_REGIS",
                "date_semantics": "Дата обнаружения",
                "legacy_code_field": "CODE_SOST",
                "current_code_field": "SOST_OPUH_PROC",
            },
        })
    for events in result.values():
        events.sort(key=lambda e: (e.get("date_detected") or "", e.get("source_record_id") or 0))
    return result


def _parse_ximio(rows: list[dict]) -> dict[int, list[dict]]:
    """Index raw chemotherapy events by patient identifier."""
    if not rows:
        return {}
    col_id_pat = _exact(rows, "ID_NUM_PATIENT")
    col_id_ximio = _exact(rows, "ID_XIMIO_THERAPY")
    col_id_diag = _exact(rows, "ID_NUM_DIAGNOZ")
    col_icd10 = _exact(rows, "ДИАГНОЗ: КОД МКБ-10")
    col_start = _exact(rows, "D_XIMIO_THERAPY")
    col_end = _exact(rows, "D_END_THERAPY")
    col_prim_etl = _exact(rows, "PRIM_ETL: КОД", "PRIM_ETL:КОД", "PRIM_ETL")
    col_prim_etl_name = _exact(rows, "PRIM_ETL: НАИМЕНОВАНИЕ", "PRIM_ETL:НАИМЕНОВАНИЕ")
    col_type_code = _exact(rows, "WID_XIMIO_THERAPY: КОД")
    col_type_name = _exact(rows, "WID_XIMIO_THERAPY: НАИМЕНОВАНИЕ")
    col_station_code = _exact(rows, "TYPE_STAZ_XIM: КОД")
    col_station_name = _exact(rows, "TYPE_STAZ_XIM: НАИМЕНОВАНИЕ")
    if not col_id_pat:
        return {}

    result: dict[int, list[dict]] = {}
    for r in rows:
        id_pat = _to_int(r.get(col_id_pat))
        if id_pat is None:
            continue
        result.setdefault(id_pat, []).append({
            "id_ximio_therapy": _to_int(r.get(col_id_ximio)) if col_id_ximio else None,
            "id_diagnoz": _to_int(r.get(col_id_diag)) if col_id_diag else None,
            "icd10": str(r.get(col_icd10) or "").strip().upper() or None if col_icd10 else None,
            "date_start": _iso_date(r.get(col_start)) if col_start else None,
            "date_end": _iso_date(r.get(col_end)) if col_end else None,
            "prim_etl_code": _norm_code(r.get(col_prim_etl)) if col_prim_etl else "",
            "prim_etl_name": str(r.get(col_prim_etl_name)).strip() if col_prim_etl_name and r.get(col_prim_etl_name) else None,
            "type_code": _norm_code(r.get(col_type_code)) if col_type_code else "",
            "type_name": str(r.get(col_type_name)).strip() if col_type_name and r.get(col_type_name) else None,
            "station_code": _norm_code(r.get(col_station_code)) if col_station_code else "",
            "station_name": str(r.get(col_station_name)).strip() if col_station_name and r.get(col_station_name) else None,
            "source": "ПРР:T_XIMIO_THERAPY",
        })
    for events in result.values():
        events.sort(key=lambda e: (e.get("date_start") or "", e.get("id_ximio_therapy") or 0))
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Diagnosis selection and grade mapping
# ─────────────────────────────────────────────────────────────────────────────

def _filter_c56(diagnoses: list[dict]) -> list[dict]:
    return [d for d in diagnoses
            if (d.get("icd10") or "").startswith(ICD10_PREFIX_OVARIAN)]


def _select_freshest_with_morph(diagnoses: list[dict]) -> dict | None:
    """Select the latest C56 diagnosis with morphology, or the latest C56 record."""
    if not diagnoses:
        return None
    sorted_diags = sorted(diagnoses,
                          key=lambda d: d.get("d_usdiag") or "",
                          reverse=True)
    for d in sorted_diags:
        if d.get("morph_code"):
            return d
    return sorted_diags[0]


def _map_grade(step_code: str, step_raw) -> tuple[str | None, str, str | None]:
    """Return the normalized grade, its state, and an optional warning."""
    if not step_code:
        return None, "not_filled", None
    if step_code in STEP_DIF_TO_GRADE:
        g = STEP_DIF_TO_GRADE[step_code]
        if g is None:
            return None, "no_data_in_prr", None
        return g, "filled", None
    return None, f"unknown_code:{step_code}", (
        f"STEP_DIF: КОД={step_code!r} (raw={step_raw!r}) не в справочнике"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Build PRR records
# ─────────────────────────────────────────────────────────────────────────────

def _annotate_c56_diagnosis_links(events: list[dict], c56_diagnoses: list[dict],
                                  source_table: str) -> list[dict]:
    """Annotate PRR events using the documented PRR diagnosis foreign key.

    T_SOST_OPUH_PROC.ID_NUM_DIAGNOZ and T_XIMIO_THERAPY.ID_NUM_DIAGNOZ are
    foreign keys to T_DIAGNOZ.ID_DIAGNOZ. This establishes an intra-PRR link
    only; it does not create a crosswalk to RSS records.
    """
    c56_ids = {
        _to_int(d.get("id_diagnoz")) for d in c56_diagnoses
        if _to_int(d.get("id_diagnoz")) is not None
    }
    annotated = []
    for event in events or []:
        item = dict(event)
        diagnosis_id = _to_int(item.get("id_diagnoz"))
        if diagnosis_id is None:
            status = "unresolved_missing_prr_diagnosis_id"
            matched_id = None
        elif diagnosis_id in c56_ids:
            status = "linked_to_c56_diagnosis"
            matched_id = diagnosis_id
        else:
            status = "not_linked_to_c56_diagnosis"
            matched_id = None
        item["c56_diagnosis_linkage"] = {
            "status": status,
            "prr_diagnosis_id": diagnosis_id,
            "matched_c56_diagnosis_id": matched_id,
            "source_table": source_table,
            "source_field": "ID_NUM_DIAGNOZ",
            "target_table": "T_DIAGNOZ",
            "target_field": "ID_DIAGNOZ",
            "scope": "PRR_internal_only",
        }
        annotated.append(item)
    return annotated


def _build_entry(id_patient: int, diagnoses: list[dict],
                 sost_events: list[dict], ximio_events: list[dict]) -> dict:
    c56 = _filter_c56(diagnoses)
    sost_events = _annotate_c56_diagnosis_links(
        sost_events, c56, "T_SOST_OPUH_PROC"
    )
    ximio_events = _annotate_c56_diagnosis_links(
        ximio_events, c56, "T_XIMIO_THERAPY"
    )
    warnings_list: list[str] = []

    empty_histology = {
        "code": None, "code_name": None, "code_state": "no_c56_diagnosis",
        "grade": None, "grade_state": "not_filled",
        "grade_raw": None, "grade_source": "inferred",
    }

    if not c56:
        return {
            "matched": False,
            "id_patient": id_patient,
            "id_diagnoz": None, "d_usdiag": None, "icd10": None,
            "histology": empty_histology,
            "stage_at_diagnosis": {
                "code": None, "name": None, "figo": None,
                "code_state": "no_stage",
            },
            "sost_opuh_proc": sost_events,
            "ximio_therapy": ximio_events,
            "warnings": ["no_c56_diagnosis"],
            "evolution_warning": False,
            "all_c56_diagnoses": [],
        }

    selected = _select_freshest_with_morph(c56)
    if selected is None:  # Defensive guard; c56 is known to be non-empty here.
        raise RuntimeError("Unable to select a C56 diagnosis from a non-empty list")

    code = selected.get("morph_code") or None
    code_state = "filled" if code else "no_morphology"
    if not code:
        warnings_list.append("no_morphology_in_all_c56")

    grade, grade_state, grade_warn = _map_grade(
        selected.get("step_code", ""), selected.get("step_raw"),
    )
    if grade_warn:
        warnings_list.append(grade_warn)

    stage_code = selected.get("stage_code") or None
    stage_name = selected.get("stage_name") or None
    stage_state = "filled" if stage_code else "no_stage"

    all_morphs = {d.get("morph_code") for d in c56 if d.get("morph_code")}
    evolution_warning = len(all_morphs) > 1
    if evolution_warning:
        warnings_list.append("histology_evolution")

    all_c56 = []
    for d in sorted(c56, key=lambda x: x.get("d_usdiag") or "", reverse=True):
        g, _, _ = _map_grade(d.get("step_code", ""), d.get("step_raw"))
        all_c56.append({
            "id_diagnoz": d.get("id_diagnoz"),
            "d_usdiag":   d.get("d_usdiag"),
            "icd10":      d.get("icd10"),
            "morph_code": d.get("morph_code") or None,
            "morph_name": d.get("morph_name"),
            "grade":      g,
            "stage_code": d.get("stage_code") or None,
        })

    return {
        "matched": True,
        "id_patient": id_patient,
        "id_diagnoz": selected.get("id_diagnoz"),
        "d_usdiag":   selected.get("d_usdiag"),
        "icd10":      selected.get("icd10"),
        "histology": {
            "code":         code,
            "code_name":    selected.get("morph_name"),
            "code_state":   code_state,
            "grade":        grade,
            "grade_state":  grade_state,
            "grade_raw":    selected.get("step_raw"),
            "grade_source": "inferred",
        },
        "stage_at_diagnosis": {
            "code":       stage_code,
            "name":       stage_name,
            "figo":       _extract_figo(stage_name),
            "code_state": stage_state,
        },
        "sost_opuh_proc": sost_events,
        "ximio_therapy": ximio_events,
        "warnings": warnings_list,
        "evolution_warning": evolution_warning,
        "all_c56_diagnoses": all_c56,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def load_prr(path: str | Path) -> dict[str, dict]:
    """Load the PRR workbook and return records keyed by policy identifier."""
    path = Path(path)
    if not path.is_file():
        warnings.warn(f"ПРР не найден: {path}", stacklevel=2)
        return {}

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        warnings.warn(f"Ошибка чтения ПРР {path}: {e}", stacklevel=2)
        return {}

    try:
        ws_patient = wb[SHEET_PATIENT] if SHEET_PATIENT in wb.sheetnames else None
        ws_diag    = wb[SHEET_DIAGNOZ] if SHEET_DIAGNOZ in wb.sheetnames else None
        ws_sost    = wb[SHEET_SOST]    if SHEET_SOST    in wb.sheetnames else None
        ws_ximio   = wb[SHEET_XIMIO]   if SHEET_XIMIO   in wb.sheetnames else None

        if ws_patient is None or ws_diag is None:
            warnings.warn(
                f"В {path.name} нет обязательных листов "
                f"{SHEET_PATIENT}/{SHEET_DIAGNOZ}",
                stacklevel=2,
            )
            return {}

        patients  = _parse_patients(_read_sheet_as_dicts(ws_patient))
        diagnoses = _parse_diagnoses(_read_sheet_as_dicts(ws_diag))
        sost      = _parse_sost(_read_sheet_as_dicts(ws_sost)) if ws_sost else {}
        ximio     = _parse_ximio(_read_sheet_as_dicts(ws_ximio)) if ws_ximio else {}
    finally:
        wb.close()

    result: dict[str, dict] = {}
    for polis, id_patient in patients.items():
        result[polis] = _build_entry(
            id_patient=id_patient,
            diagnoses=diagnoses.get(id_patient, []),
            sost_events=sost.get(id_patient, []),
            ximio_events=ximio.get(id_patient, []),
        )
    return result


# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────

def _cli(argv: list[str]) -> int:
    if not argv:
        print("Usage: python cpg_prr_reader.py <xlsx> [<npolis> ...]")
        return 1
    path   = argv[0]
    target = set(argv[1:])
    prr    = load_prr(path)
    print(f"Прочитано пациентов: {len(prr)}")
    for polis, info in prr.items():
        if target and polis not in target:
            continue
        print(f"\n=== {polis} ===")
        print(f"  matched={info['matched']} id_patient={info['id_patient']}")
        if info["matched"]:
            h = info["histology"]
            print(f"  histology: code={h['code']!r} "
                  f"code_state={h['code_state']!r}")
            print(f"             grade={h['grade']!r} "
                  f"grade_state={h['grade_state']!r}")
            s = info["stage_at_diagnosis"]
            print(f"  stage_at_diag: code={s['code']!r} "
                  f"figo={s['figo']!r} name={s['name']!r}")
            print(f"  evolution_warning={info['evolution_warning']}")
        if info["warnings"]:
            print(f"  warnings: {info['warnings']}")
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))