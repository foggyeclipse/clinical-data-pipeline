#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Aggregate source records into a unified treatment representation."""

import json
import re
from typing import Any
import sys
from functools import lru_cache
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from .cpg_common import classify_relapse_by_pfi
from .cpg_evidence import normalize_response_evidence
from .pfi_evidence import build_pfi_evidence
from .cpg_inference import build_inference_candidates, build_pfi_proxy_candidate
from .cpg_morphology import load_icdo_catalog, load_who_catalog, lookup_morphology, site_from_icd10


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

PLATINUM = {"Карбоплатин", "Цисплатин"}


PLATINUM_BLOCK_GAP_DAYS = 90

SCHEME_GAP_DAYS = 90

CYCLE_MERGE_GAP_DAYS = 10

VISIT_ID_PREVIEW_LEN = 8

# N015 (LEK_TIP_L) mixes line designations and therapy phases. Keep the
# registry's wording for code 4; it does not mean "fourth line".
N015_LABELS = {
    1: "Первая линия",
    2: "Вторая линия",
    3: "Третья линия",
    4: "Линия после третьей",
    5: "Неоадъювантная",
    6: "Адъювантная",
    7: "Периоперационная (до хирургического лечения)",
    8: "Периоперационная (после хирургического лечения)",
}
N015_PHASE_CODES = frozenset({5, 6, 7, 8})


DATE_FORMATS = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y", "%Y-%m-%d")

BIOMARKER_MAP = {
    # RSS/RNSI provides a combined BRCA marker without separating BRCA1 and BRCA2.
    # Do not attribute the result to an individual gene.
    "BRCA":                   {"gene": "BRCA",     "ontology": None},
    "HER2":                   {"gene": "HER2",     "ontology": "cpg:HER2"},
    "Рецепторы эстрогена":    {"gene": "ER",       "ontology": "cpg:ER"},
    "Рецепторы прогестерона": {"gene": "PR",       "ontology": "cpg:PR"},
    "Ki-67":                  {"gene": "Ki67",     "ontology": "cpg:Ki67"},
    "RAS":                    {"gene": "RAS",      "ontology": "cpg:RAS"},
    "BRAF":                   {"gene": "BRAF",     "ontology": "cpg:BRAF"},
    "PD-L1":                  {"gene": "PD-L1",    "ontology": None},
    "EGFR":                   {"gene": "EGFR",     "ontology": None},
    "c-Kit":                  {"gene": "c-Kit",    "ontology": None},
    "ALK/ROS1":               {"gene": "ALK_ROS1", "ontology": None},
}

RESULT_MAP = {
    "+":            "Mutated",
    "-":            "WildType",
    "Высокий":      "High",
    "Низкий":       "Low",
    "Не определён": "Unknown",
}




MORPHOLOGY_DESCRIPTIONS = {
    
    "8441/3": "Серозная карцинома (общая категория по КР-547)",
    "8460/3": "Серозная карцинома низкой степени злокачественности (WHO)",
    "8461/3": "Серозная карцинома высокой степени злокачественности (WHO)",
    "8380/3": "Эндометриоидная аденокарцинома (WHO)",
    "8310/3": "Светлоклеточная аденокарцинома (WHO)",
    "8470/3": "Муцинозная цистаденокарцинома",
    "8471/3": "Папиллярная муцинозная цистаденокарцинома",
    "8474/3": "Серозно-муцинозная карцинома (ICD-O; WHO в предоставленной таблице указывает 8382/3)",
    "8450/3": "Папиллярная цистаденокарцинома",
    "8020/3": "Недифференцированная карцинома (WHO)",
    "9000/3": "Злокачественная опухоль Бреннера (WHO)",
    "8323/3": "Смешанная клеточная аденокарцинома (WHO)",
    
    "8500/3": "Инфильтрирующая протоковая карцинома",
    "8520/3": "Инфильтрующая дольковая карцинома",
    
    "8140/3": "Аденокарцинома толстой кишки",
    "8480/3": "Муцинозная аденокарцинома (WHO)",
    "8490/3": "Перстневидноклеточная карцинома",
}

ICD_O_PATTERN = re.compile(r"^\d{4}/\d$")
SH_PATTERN = re.compile(r"^sh0*(\d+)(\..*)?$")




HISTOLOGY_KEYS = ("morphology_code", "morph_code", "histology_code")
GRADE_KEYS = ("tumor_grade", "grade")
RESPONSE_KEYS = ("response_to_first_line", "response_to_last_platinum")


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_date(value) -> date | None:
    """Parse a date from a source value."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _iso(d: date | None) -> str | None:
    """Convert a date to an ISO string."""
    return d.isoformat() if d else None


def _normalize_sh(code) -> str | None:
    """Normalize a scheme code by case-folding and removing quotes and padding."""
    if code is None:
        return None
    s = str(code).strip().strip('"').lower()
    if not s.startswith("sh"):
        return None
    m = SH_PATTERN.match(s)
    if not m:
        return s
    num, suffix = m.group(1), m.group(2) or ""
    return f"sh{num}{suffix}"


def _scheme_key(visit: dict) -> tuple:
    """Build a scheme key from normalized codes and ingredient names."""
    norm_sh = frozenset(
        sh for sh in (_normalize_sh(s) for s in visit["code_sh"])
        if sh is not None
    )
    return (norm_sh, frozenset(visit["mnn"]))


def _count_cycles(scheme_visit_ids: list, ordered_visits: list[dict]) -> int:
    """Count chemotherapy cycles using unique administration dates."""
    visit_set = set(scheme_visit_ids)
    all_dates = set()
    for v in ordered_visits:
        if v["onk_sl_id"] in visit_set:
            all_dates |= v["inj_dates"]
    if not all_dates:
        return 0
    sorted_dates = sorted(all_dates)
    cycles = 1
    for prev, cur in zip(sorted_dates, sorted_dates[1:]):
        if (cur - prev).days > CYCLE_MERGE_GAP_DAYS:
            cycles += 1
    return cycles


def _pfi_diagnosis(
    schemes: list[dict], platinum_history: dict | None = None
) -> str:
    """Determine why PFI is unavailable based on platinum-history evidence."""
    if not schemes:
        return "no_drug_schemes"

    status = (platinum_history or {}).get("status", "UNKNOWN")
    if status == "ABSENT":
        return "no_platinum_in_history"
    if status == "UNKNOWN" and not any(s.get("has_platinum") is True for s in schemes):
        return "platinum_history_not_verified"
    return "pfi_endpoints_not_verified"


def _recompute_missing_fields(
    histology: dict,
    response_to_last_platinum: str | None,
    response_to_first_line: str | None = None,
) -> list[str]:
    """Rebuild missing-fact metadata while keeping response contexts separate."""
    return [
        f for f, v in [
            ("histology.code", histology.get("code")),
            ("histology.grade", histology.get("grade")),
            ("response_to_last_platinum", response_to_last_platinum),
            ("response_to_first_line", response_to_first_line),
        ] if not v
    ]


def _collect_visits(rows: list[dict]) -> list[dict]:
    """Group source rows into visits ordered by start date."""
    visits = defaultdict(lambda: {
        "onk_sl_id":  None,
        "date_start": None,
        "date_end":   None,
        "mnn":        set(),
        "code_sh":    set(),
        "lines":      set(),
        "therapy_phases": set(),
        "n015_evidence": set(),
        "n015_unknown_values": set(),
        "n_inj":      0,
        "inj_dates":  set(),
        "maintenance_flags": set(),

        "code_mo":      None,
        "mo_name":      None,
        "mo_name_full": None,
    })

    for r in rows:
        key = r["onk_sl_id"]
        v = visits[key]
        v["onk_sl_id"] = key
        row_start = _parse_date(r.get("date_z_1"))
        row_end = _parse_date(r.get("date_z_2"))
        if row_start:
            v["date_start"] = min(
                filter(None, (v["date_start"], row_start)), default=row_start
            )
        if row_end:
            v["date_end"] = max(
                filter(None, (v["date_end"], row_end)), default=row_end
            )

        # Pass only an explicitly supplied boolean; unknown values
        # must not be converted to False.
        raw_maintenance = r.get("is_maintenance")
        if isinstance(raw_maintenance, bool):
            v["maintenance_flags"].add(raw_maintenance)
        elif isinstance(raw_maintenance, (int, str)):
            normalized = str(raw_maintenance).strip().lower()
            if normalized in {"1", "true", "yes"}:
                v["maintenance_flags"].add(True)
            elif normalized in {"0", "false", "no"}:
                v["maintenance_flags"].add(False)

        if v["code_mo"] is None and r.get("code_mo") not in (None, ""):
            v["code_mo"] = r["code_mo"]
        if v["mo_name"] is None and r.get("mo_name") not in (None, ""):
            v["mo_name"] = r["mo_name"]
        if v["mo_name_full"] is None and r.get("mo_name_full") not in (None, ""):
            v["mo_name_full"] = r["mo_name_full"]

        if r.get("mnn"):
            v["mnn"].add(r["mnn"].strip())
        if r.get("code_sh") and r["code_sh"] != "нет":
            v["code_sh"].add(r["code_sh"].strip())
        
        # LEK_TIP_L is defined by the RSS exchange specification only for
        # USL_TIP=2. Values on other service types must not become treatment
        # line evidence.
        raw_usl_tip = r.get("usl_tip")
        usl_tip = str(raw_usl_tip or "").strip()
        raw_line = r.get("lek_tip_l")
        if usl_tip == "2":
            raw_value = "" if raw_line is None else str(raw_line)
            raw_type = type(raw_line).__name__ if raw_line is not None else None
            code = None
            status = "MISSING" if raw_line is None or not raw_value.strip() else "INVALID"
            try:
                if raw_line is not None and re.fullmatch(r"[+-]?\d+", raw_value.strip()):
                    code = int(raw_value.strip())
                elif isinstance(raw_line, float) and raw_line.is_integer():
                    code = int(raw_line)
            except (ValueError, TypeError, AttributeError):
                code = None

            label = N015_LABELS.get(code) if code is not None else None
            if code == 0:
                status = "UNSPECIFIED"
            elif code in (1, 2, 3, 4):
                status = "LINE"
                v["lines"].add(code)
            elif code in N015_PHASE_CODES:
                status = "THERAPY_PHASE"
                v["therapy_phases"].add(code)
            elif code is not None:
                status = "UNKNOWN_CODE"
                v["n015_unknown_values"].add(raw_value)
            elif status == "INVALID":
                v["n015_unknown_values"].add(raw_value)
            evidence = (
                None if raw_usl_tip is None else str(raw_usl_tip), raw_value,
                raw_type, status, code, label,
                str(r.get("onk_usl_id")) if r.get("onk_usl_id") is not None else None,
                r.get("line_name"),
            )
            v["n015_evidence"].add(evidence)
        elif raw_line is not None:
            # Retain values seen outside USL_TIP=2 for audit, without treating
            # them as N015 line or phase evidence.
            v["n015_evidence"].add((
                None if raw_usl_tip is None else str(raw_usl_tip), str(raw_line),
                type(raw_line).__name__, "OUT_OF_SCOPE_USL_TIP", None, None,
                str(r.get("onk_usl_id")) if r.get("onk_usl_id") is not None else None,
                r.get("line_name"),
            ))
        inj_date = _parse_date(r.get("date_inj"))
        if inj_date and r.get("mnn"):
            v["inj_dates"].add(inj_date)

    for v in visits.values():
        v["n_inj"] = len(v["inj_dates"])

    return sorted(visits.values(), key=lambda x: x["date_start"] or date.min)


# ─────────────────────────────────────────────────────────────────────────────
# Public functions
# ─────────────────────────────────────────────────────────────────────────────

def group_into_schemes(ordered_visits: list[dict]) -> list[dict]:
    """Group visits into treatment schemes."""
    schemes = []
    current = None

    for v in ordered_visits:
        if not v["mnn"]:
            continue

        key = _scheme_key(v)

        if current is not None:
            gap_ok = False
            if v["date_start"] and current["end"]:
                gap = (v["date_start"] - current["end"]).days
                gap_ok = gap <= SCHEME_GAP_DAYS

            # A missing line is not interchangeable with a known line.
            # Merge only when the visit-level line sets are identical:
            # equal explicit lines, or both visits have no line evidence.
            lines_compatible = set(v.get("lines", set())) == set(current.get("lines", set()))
            # Explicitly different therapy phases must not be collapsed into
            # one episode. Missing phase evidence remains distinct from a
            # recorded phase, while unknown raw codes are retained separately.
            phases_compatible = set(v.get("therapy_phases", set())) == set(current.get("therapy_phases", set()))

            if key == current["key"] and gap_ok and lines_compatible and phases_compatible:
                if v["date_end"]:
                    current["end"] = max(current["end"], v["date_end"])
                current["visits"].append(v["onk_sl_id"])
                current.setdefault("merge_gaps_days", []).append(gap)
                current["lines"].update(v["lines"])
                current["therapy_phases"].update(v.get("therapy_phases", set()))
                current["n015_evidence"].update(v.get("n015_evidence", set()))
                current["n015_unknown_values"].update(v.get("n015_unknown_values", set()))
                current["n_inj"] += v["n_inj"]
                current["administration_dates"].update(v["inj_dates"])
                current["sh_raw"].update(v["code_sh"])
                
                current["mo_set"].add((v["code_mo"], v["mo_name"], v["mo_name_full"]))
                current["maintenance_flags"].update(v["maintenance_flags"])
                continue

        current = {
            "key":          key,
            "sh":           sorted(key[0]),
            "sh_raw":       set(v["code_sh"]),
            "mnn":          sorted(v["mnn"]),
            "start":        v["date_start"],
            "end":          v["date_end"] or v["date_start"],
            "visits":       [v["onk_sl_id"]],
            "merge_gaps_days": [],
            "lines":        set(v["lines"]),
            "therapy_phases": set(v.get("therapy_phases", set())),
            "n015_evidence": set(v.get("n015_evidence", set())),
            "n015_unknown_values": set(v.get("n015_unknown_values", set())),
            "n_inj":        v["n_inj"],
            "administration_dates": set(v["inj_dates"]),
            "has_platinum": bool(set(v["mnn"]) & PLATINUM),
            "maintenance_flags": set(v["maintenance_flags"]),

            "mo_set":       {(v["code_mo"], v["mo_name"], v["mo_name_full"])},
        }
        schemes.append(current)

    for s in schemes:
        s["sh_raw"] = sorted(s["sh_raw"])
        s["lines"] = sorted(s["lines"])
        s["therapy_phases"] = sorted(s["therapy_phases"])
        s["therapy_phase_labels"] = [N015_LABELS[x] for x in s["therapy_phases"]]
        s["n015_evidence"] = [
            {"usl_tip": usl_tip, "raw_value": raw, "raw_type": raw_type,
             "status": status, "normalized_code": code, "label": label,
             "onk_usl_id": onk_usl_id, "source_label": source_label}
            for usl_tip, raw, raw_type, status, code, label, onk_usl_id, source_label
            in sorted(s["n015_evidence"], key=lambda item: tuple("" if x is None else str(x) for x in item))
        ]
        s["n015_unknown_values"] = sorted(s["n015_unknown_values"])
        administration_dates = sorted(s.pop("administration_dates", set()))
        s["administration_dates"] = [d.isoformat() for d in administration_dates]
        s["first_administration_date"] = administration_dates[0].isoformat() if administration_dates else None
        s["last_administration_date"] = administration_dates[-1].isoformat() if administration_dates else None
        s["cycles_count"] = _count_cycles(s["visits"], ordered_visits)
        s["grouping_evidence"] = {
            "method": "same_sh_and_mnn_with_temporal_gap",
            "max_gap_days": SCHEME_GAP_DAYS,
            "merged_visit_count": len(s["visits"]),
            "observed_merge_gaps_days": list(s.get("merge_gaps_days", [])),
            "heuristically_grouped": len(s["visits"]) > 1,
        }
        s.pop("merge_gaps_days", None)
        
        s["mo_list"] = [
            {"code_mo": c, "mo_name": n, "mo_name_full": f}
            for (c, n, f) in sorted(s["mo_set"], key=lambda x: (x[0] or "", x[1] or ""))
        ]
        flags = s.pop("maintenance_flags", set())
        s["is_maintenance"] = next(iter(flags)) if len(flags) == 1 else None
        del s["mo_set"]

    return schemes


def compute_pfi_from_schemes(schemes: list[dict]) -> tuple[None, dict | None]:
    """Do not calculate confirmed PFI without a confirmed progression date."""
    platinum_schemes = [s for s in schemes if s.get("has_platinum")]
    if not platinum_schemes:
        return None, None
    return None, platinum_schemes[-1]


def compute_pfi_per_scheme(schemes: list[dict]) -> list[int | None]:
    """Return source-adapted PFI proxies for schemes after platinum therapy.

    The proxy uses the last recorded platinum administration (or scheme end
    when no administration date is available) and the next scheme's start.
    It is not a confirmed progression date and must remain labeled as a proxy.
    """
    result: list[int | None] = [None] * len(schemes)
    last_platinum_date = None
    for index, scheme in enumerate(schemes):
        if scheme.get("has_platinum"):
            last_platinum_date = (
                _parse_date(scheme.get("last_administration_date"))
                or _parse_date(scheme.get("end"))
                or _parse_date(scheme.get("start"))
            )
            continue
        start = _parse_date(scheme.get("start"))
        if last_platinum_date and start and start > last_platinum_date:
            result[index] = max(0, (start - last_platinum_date).days // 30)
    return result


def build_clinical_timeline(
    rows: list[dict], schemes: list[dict], prr_info: dict | None = None
) -> dict:
    """Build a provenance-preserving event inventory; do not clinically adjudicate it.

    Dates retain their source semantics. RSS drug administrations are distinct
    from PRR chemotherapy-course dates; PRR tumor-state detection is distinct
    from recurrence/progression confirmation. No event is promoted to a PFI
    endpoint by temporal proximity or by its label alone.
    """
    events_by_key: dict[tuple, dict] = {}

    def add(key: tuple, event: dict) -> None:
        events_by_key.setdefault(key, event)

    # One row may be repeated by the RSS joins (diagnostics x drugs). Deduplicate
    # only identical source observations; do not merge distinct drugs/dates.
    for row in rows or []:
        mnn = str(row.get("mnn") or "").strip() or None
        regnum = str(row.get("regnum") or "").strip() or None
        admin_date = _parse_date(row.get("date_inj"))
        # lek_pr.id identifies the source record and prevents collapsing
        # distinct records with the same date and drug or duplicating one record
        # due to independent joins with B_DIAG.
        if admin_date and (mnn or regnum):
            is_platinum = bool(mnn and mnn in PLATINUM)
            source_row_id = row.get("lek_pr_id")
            if source_row_id is not None:
                key = ("RSS", "DRUG_ADMINISTRATION", "lek_pr", str(source_row_id))
            else:
                # Keep compatibility with older synthetic or external datasets
                # that do not yet provide the source row identifier.
                key = ("RSS", "DRUG_ADMINISTRATION", row.get("onk_sl_id"),
                       admin_date.isoformat(), mnn, regnum)
            add(key, {
                "event_id": "|".join(str(x) for x in key),
                "event_type": "PLATINUM_ADMINISTRATION" if is_platinum else "DRUG_ADMINISTRATION",
                "event_date": admin_date.isoformat(),
                "date_semantics": "RSS lp.date_inj: recorded drug administration date",
                "source": {"system": "RSS", "table": "lek_pr", "field": "date_inj",
                           "source_record_id": source_row_id,
                           "encounter_id": row.get("onk_sl_id"),
                           "drug_code": regnum, "drug_mnn": mnn,
                           "mnn_resolution_status": row.get("mnn_resolution_status"),
                           "mnn_source_values": row.get("mnn_source_values"),
                           "n020_source_records": row.get("n020_source_records"),
                           "n020_rows_count": row.get("n020_rows_count")},
                "linkage": {"scope": "RSS_encounter", "status": "encounter_linked"},
                "clinical_adjudication": "NOT_PERFORMED",
                "eligible_as_pfi_endpoint": False,
            })

        diag_date = _parse_date(row.get("diag_date"))
        if diag_date and (row.get("diag_tip") or row.get("diag_code") or row.get("diag_rslt")):
            key = ("RSS", "DIAGNOSTIC_TEST", row.get("onk_sl_id"),
                   diag_date.isoformat(), str(row.get("diag_tip") or ""),
                   str(row.get("diag_code") or ""), str(row.get("diag_rslt") or ""))
            add(key, {
                "event_id": "|".join(str(x) for x in key),
                "event_type": "DIAGNOSTIC_TEST_RESULT",
                "event_date": diag_date.isoformat(),
                "date_semantics": "RSS B_DIAG.diag_date: diagnostic test date",
                "source": {"system": "RSS", "table": "B_DIAG",
                           "fields": ["diag_date", "diag_tip", "diag_code", "diag_rslt", "rec_rslt"],
                           "encounter_id": row.get("onk_sl_id")},
                "raw_values": {"diag_tip": row.get("diag_tip"),
                               "diag_code": row.get("diag_code"),
                               "diag_rslt": row.get("diag_rslt"),
                               "rec_rslt": row.get("rec_rslt")},
                "semantic_limits": ["not_RECIST_response", "not_progression_confirmation"],
                "clinical_adjudication": "NOT_PERFORMED",
                "eligible_as_pfi_endpoint": False,
            })

    for event in (prr_info or {}).get("ximio_therapy", []) or []:
        link = event.get("c56_diagnosis_linkage") or {}
        if link.get("status") != "linked_to_c56_diagnosis":
            continue
        for date_field, event_role in (("date_start", "PRR_CHEMOTHERAPY_COURSE_START"),
                                       ("date_end", "PRR_CHEMOTHERAPY_COURSE_END")):
            event_date = _parse_date(event.get(date_field))
            if not event_date:
                continue
            key = ("PRR", event_role, event.get("id_ximio_therapy"), event_date.isoformat())
            add(key, {
                "event_id": "|".join(str(x) for x in key),
                "event_type": event_role,
                "event_date": event_date.isoformat(),
                "date_semantics": f"PRR T_XIMIO_THERAPY.{ 'D_XIMIO_THERAPY' if date_field == 'date_start' else 'D_END_THERAPY' }: chemotherapy course boundary",
                "source": {"system": "PRR", "table": "T_XIMIO_THERAPY",
                           "field": "D_XIMIO_THERAPY" if date_field == "date_start" else "D_END_THERAPY",
                           "record_id": event.get("id_ximio_therapy"),
                           "diagnosis_id": event.get("id_diagnoz"),
                           "course_type_code": event.get("type_code"),
                           "course_type_name": event.get("type_name"),
                           "prim_etl_code": event.get("prim_etl_code") or None,
                           "prim_etl_name": event.get("prim_etl_name")},
                "linkage": link,
                "semantic_limits": ["does_not_identify_drug_ingredients",
                                    "not_individual_drug_administration",
                                    "prim_etl_dictionary_not_loaded_no_maintenance_inference"],
                "clinical_adjudication": "NOT_PERFORMED",
                "eligible_as_pfi_endpoint": False,
            })

    for event in (prr_info or {}).get("sost_opuh_proc", []) or []:
        link = event.get("c56_diagnosis_linkage") or {}
        if link.get("status") != "linked_to_c56_diagnosis":
            continue
        event_date = _parse_date(event.get("date_detected"))
        if not event_date:
            continue
        key = ("PRR", "TUMOR_STATUS_DETECTION", event.get("source_record_id"),
               event_date.isoformat())
        add(key, {
            "event_id": "|".join(str(x) for x in key),
            "event_type": "TUMOR_STATUS_DETECTION",
            "event_date": event_date.isoformat(),
            "date_semantics": "PRR T_SOST_OPUH_PROC.D_REGIS: date of detection/registration",
            "source": {"system": "PRR", "table": "T_SOST_OPUH_PROC",
                       "field": "D_REGIS", "record_id": event.get("source_record_id"),
                       "diagnosis_id": event.get("id_diagnoz"),
                       "legacy_code": event.get("code_sost"),
                       "current_code": event.get("sost_opuh_proc")},
            "linkage": link,
            "candidate_classification": event.get("event_category_candidate"),
            "semantic_limits": ["not_automatically_recurrence", "not_progression_confirmation"],
            "clinical_adjudication": "NOT_PERFORMED",
            "eligible_as_pfi_endpoint": False,
        })

    events = sorted(events_by_key.values(),
                    key=lambda e: (e.get("event_date") or "9999-12-31", e["event_type"], e["event_id"]))
    return {
        "schema_version": "1.0",
        "status": "SOURCE_EVENT_INVENTORY_NOT_CLINICAL_ADJUDICATION",
        "coverage": {"start_date": None, "end_date": None,
                     "completeness": "UNKNOWN",
                     "reason": "source extracts do not provide verified longitudinal coverage bounds"},
        "events": events,
        "event_counts": {
            event_type: sum(1 for event in events if event["event_type"] == event_type)
            for event_type in sorted({event["event_type"] for event in events})
        },
        "unavailable_event_types": {
            "PROGRESSION_CONFIRMATION": "no explicitly validated progression assessment field in loaded sources",
            "RECIST_RESPONSE_ASSESSMENT": "no explicitly linked RECIST assessment in loaded sources",
            "RECURRENCE_CONFIRMATION": "PRR detection/status fields are not sufficient for clinical confirmation",
        },
        "pfi_policy": "No PFI calculation without verified last platinum administration and confirmed progression date",
    }


def extract_stage_per_visit(rows: list[dict]) -> dict:
    """Extract FIGO and TNM staging for each visit."""
    result = {}
    for r in rows:
        onk_id = r.get("onk_sl_id")
        if not onk_id or onk_id in result:
            continue

        raw = {
            "stad": str(r.get("stad_raw") or "").strip(),
            "t":    str(r.get("t_raw") or "").strip(),
            "n":    str(r.get("n_raw") or "").strip(),
            "m":    str(r.get("m_raw") or "").strip(),
        }
        codes = {
            "stad": r.get("stage_code"),
            "t":    r.get("t_code"),
            "n":    r.get("n_code"),
            "m":    r.get("m_code"),
        }

        has_data = any(codes.values()) or any(
            v not in ("", "0") for v in raw.values()
        )
        if not has_data:
            continue

        unresolved = {
            part: raw[part]
            for part in ("stad", "t", "n", "m")
            if raw[part] and raw[part] != "0" and not codes[part]
        }

        result[onk_id] = {
            "code":       codes["stad"],
            "t":          codes["t"],
            "n":          codes["n"],
            "m":          codes["m"],
            "unresolved": unresolved or None,
            "raw": {part: (raw[part] or None) for part in ("stad", "t", "n", "m")},
        }
    return result


def extract_biomarkers(rows: list[dict]) -> list[dict]:
    """Extract available immunohistochemistry results without selecting a preferred row."""
    grouped: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        if str(r.get("diag_tip") or "") != "2":
            continue
        if str(r.get("rec_rslt") or "") != "1":
            continue
        marker = r.get("igh_marker")
        if not marker:
            continue
        norm = BIOMARKER_MAP.get(marker)
        if not norm:
            continue
        raw_result = str(r.get("igh_result") or "").strip()
        if not raw_result:
            continue
        status = RESULT_MAP.get(raw_result)
        if status is None:
            continue
        key = norm["gene"]
        # A stable key removes duplicates introduced by the flattened join.
        record_key = f"{raw_result}|{r.get('diag_date') or ''}"
        grouped[key][record_key] = {
            "gene": norm["gene"],
            "status": status,
            "raw_code": raw_result,
            "source_code": str(r.get("diag_rslt") or r.get("igh_result_code") or "").strip() or None,
            "raw_name": r.get("igh_result_name"),
            "date": str(r.get("diag_date")) if r.get("diag_date") else None,
            "ontology": norm["ontology"],
        }

    biomarkers = []
    for gene, records_by_key in grouped.items():
        records = list(records_by_key.values())
        latest_date = max((record.get("date") or "") for record in records)
        latest_records = [
            record for record in records
            if (record.get("date") or "") == latest_date
        ]
        latest_statuses = {record["status"] for record in latest_records}
        if len(latest_statuses) != 1:
            # Conflicting values on the latest date must not be resolved arbitrarily.
            continue
        biomarkers.append(latest_records[0])
    return biomarkers


def extract_biomarkers_meta(rows: list[dict]) -> dict:
    """Return BRCA testing metadata without converting unknown states."""
    tested_markers = set()
    brca_records = []

    for r in rows:
        if str(r.get("diag_tip") or "") != "2":
            continue
        marker = r.get("igh_marker")
        if not marker:
            continue
        tested_markers.add(marker)
        if marker == "BRCA":
            brca_records.append({
                "raw_code": str(r.get("igh_result") or "").strip(),
                "source_code": str(r.get("diag_rslt") or r.get("igh_result_code") or "").strip(),
                "raw_name": r.get("igh_result_name") or "",
                "rec_rslt": str(r.get("rec_rslt") or ""),
                "date": str(r.get("diag_date")) if r.get("diag_date") else None,
            })

    base = {
        "brca_state": "NoRecord",
        "brca_raw_code": None,
        "brca_raw_name": None,
        "brca_diag_date": None,
        "brca_rec_rslt": None,
        "brca_received_flag": None,
        "brca_source_code": None,
        "brca_result_source_field": "B_DIAG.DIAG_RSLT",
        "brca_result_dictionary": "N011",
        "tested_markers": sorted(tested_markers),
    }
    if not brca_records:
        return base

    received = [b for b in brca_records if b["rec_rslt"] == "1"]
    if received:
        latest_date = max((b.get("date") or "") for b in received)
        latest_received = [
            b for b in received if (b.get("date") or "") == latest_date
        ]
        latest_codes = {b["raw_code"] for b in latest_received if b["raw_code"]}
        if len(latest_codes) > 1:
            base["brca_state"] = "ConflictingResults"
            return base
        chosen = latest_received[0]
        state_by_code = {"+": "PerformedPositive", "-": "PerformedNegative"}
        state = state_by_code.get(chosen["raw_code"], "PerformedUninterpretable")
    else:
        chosen = max(brca_records, key=lambda item: item.get("date") or "")
        state = "PerformedNoResult" if any(
            b["rec_rslt"] == "0" for b in brca_records
        ) else "PerformedUninterpretable"

    return {
        **base,
        "brca_state": state,
        "brca_raw_code": chosen["raw_code"] or None,
        "brca_raw_name": chosen["raw_name"] or None,
        "brca_diag_date": chosen["date"],
        "brca_rec_rslt": chosen["rec_rslt"] or None,
        "brca_received_flag": chosen["rec_rslt"] or None,
        "brca_source_code": chosen["source_code"] or None,
    }


@lru_cache(maxsize=1)
def _load_morphology_catalogs() -> tuple[dict, dict]:
    """Load project ICD-O and WHO reference resources once per process."""
    root = Path(__file__).resolve().parents[1]
    refs = root / "ontology" / "references"
    icdo_path = refs / "icdo3_morphology.zip"
    who_path = refs / "who_morphology.json"
    if not icdo_path.is_file() or not who_path.is_file():
        return {}, {}
    return load_icdo_catalog(icdo_path), load_who_catalog(who_path)


def extract_histology(rows: list[dict], icdo_catalog: dict | None = None,
                      who_catalog: dict | None = None,
                      site: str | None = None) -> dict:
    """Extract morphology and use WHO only for reference cross-checking."""
    if icdo_catalog is None or who_catalog is None:
        loaded_icdo, loaded_who = _load_morphology_catalogs()
        icdo_catalog = icdo_catalog if icdo_catalog is not None else loaded_icdo
        who_catalog = who_catalog if who_catalog is not None else loaded_who

    def _hist(code) -> dict:
        code = str(code).strip()
        result = {
            "code": code,
            "description": MORPHOLOGY_DESCRIPTIONS.get(code),
            "grade": None,
        }
        if icdo_catalog and who_catalog:
            match = lookup_morphology(code, icdo_catalog, who_catalog,
                                      site or "OVARY")
            result["description"] = match.get("icdo_name") or result["description"]
            result["classification_crosscheck"] = {
                "system": "WHO",
                "status": match.get("who_status"),
                "name": match.get("who_name"),
                "informational_only": True,
            }
        return result

    for r in rows:
        for key in HISTOLOGY_KEYS:
            code = r.get(key)
            if code and ICD_O_PATTERN.match(str(code).strip()):
                return _hist(code)

    for r in rows:
        code = r.get("diag_code")
        if code and ICD_O_PATTERN.match(str(code).strip()):
            return _hist(code)

    
    
    grade = None
    for r in rows:
        for key in GRADE_KEYS:
            if r.get(key):
                grade = r[key]
                break
        if grade:
            break

    return {"code": None, "description": None, "grade": grade}


def diagnose_response_evidence(
    rows: list[dict], schemes: list[dict] | None,
    response_to_last_platinum: str | None,
) -> dict:
    """Describe whether the current extracts contain auditable response evidence.

    This is a data-availability diagnostic, not a clinical interpretation.
    Generic diagnostic-result and tumor-process fields are deliberately not
    promoted to RECIST response.
    """
    source_rows = rows or []
    explicit_values = [
        row.get("response_to_last_platinum")
        for row in source_rows
        if row.get("response_to_last_platinum") not in (None, "")
    ]
    explicit_linked_rows = 0
    explicit_unlinked_rows = 0
    target_start = None
    platinum = [s for s in (schemes or []) if s.get("has_platinum")]
    if platinum:
        last_platinum = max(
            platinum, key=lambda s: s.get("start") or date.min
        )
        target_start = _parse_date(last_platinum.get("start"))

    for row in source_rows:
        if row.get("response_to_last_platinum") in (None, ""):
            continue
        linked_start = _parse_date(row.get("response_platinum_scheme_start"))
        assessed_at = _parse_date(row.get("response_assessment_date"))
        if target_start is not None and linked_start == target_start and assessed_at:
            explicit_linked_rows += 1
        else:
            explicit_unlinked_rows += 1

    if response_to_last_platinum is not None:
        status = "EXPLICITLY_LINKED_RESPONSE_AVAILABLE"
        reason = "response_value_has_scheme_start_and_assessment_date_linkage"
    elif explicit_unlinked_rows:
        status = "EXPLICIT_RESPONSE_PRESENT_BUT_NOT_LINKED"
        reason = "response_value_lacks_valid_link_to_last_platinum_scheme"
    elif explicit_linked_rows:
        status = "EXPLICIT_RESPONSE_PRESENT_BUT_UNRESOLVED"
        reason = "linked_response_candidates_conflict_or_cannot_be_normalized"
    else:
        status = "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT"
        reason = "current_RSS_query_and_loaded_PRR_tables_do_not_expose_a_linked_RECIST_assessment"

    return {
        "status": status,
        "reason": reason,
        "value_available": response_to_last_platinum is not None,
        "explicit_response_rows": len(explicit_values),
        "explicit_linked_rows": explicit_linked_rows,
        "explicit_unlinked_rows": explicit_unlinked_rows,
        "last_platinum_scheme_start": _iso(target_start),
        "required_evidence": [
            "response_assessment_date",
            "assessment_method_or_scale_RECIST_1_1",
            "response_category_CR_or_PR",
            "explicit_link_to_platinum_scheme",
        ],
        "source_schema": {
            "RSS": {
                "response_assessment_field_in_current_query": False,
                "queried_diagnostic_fields": [
                    "diag_date", "diag_tip", "diag_code", "diag_rslt", "rec_rslt"
                ],
                "excluded_as_RECIST_proxies": {
                    "diag_rslt": "diagnostic test result; not a tumor response category",
                    "rec_rslt": "flag that a diagnostic result was received; not RECIST",
                },
            },
            "PRR": {
                "loaded_tables": ["T_DIAGNOZ", "T_SOST_OPUH_PROC", "T_XIMIO_THERAPY"],
                "response_assessment_field_in_loaded_tables": False,
                "excluded_as_RECIST_proxies": {
                    "T_SOST_OPUH_PROC.CODE_SOST/SOST_OPUH_PROC":
                        "tumor-process state classification; no documented RECIST scale",
                    "T_SOST_OPUH_PROC.D_REGIS":
                        "tumor-process detection/registration date; not response assessment date",
                    "T_XIMIO_THERAPY.D_XIMIO_THERAPY/D_END_THERAPY":
                        "chemotherapy course dates; not response assessment",
                },
            },
        },
        "clinical_interpretation": "not_performed",
    }


def _extract_response_for_platinum_target(
    rows: list[dict], target_scheme: dict | None
) -> str | None:
    """Return only a response explicitly linked to the selected platinum scheme."""
    if not target_scheme:
        return None
    target_start = _parse_date(target_scheme.get("start"))
    if target_start is None:
        return None
    candidates = []
    for row in rows:
        evidence = normalize_response_evidence(row)
        if not evidence:
            continue
        linked_start = _parse_date(evidence.get("scheme_start"))
        assessed_at = _parse_date(evidence.get("assessment_date"))
        # Scheme-ID-only references require a crosswalk that is not currently available.
        if linked_start == target_start and assessed_at:
            candidates.append((assessed_at, str(evidence["value"]).strip()))
    if not candidates:
        return None
    latest_date = max(item[0] for item in candidates)
    latest_values = {value for assessed, value in candidates if assessed == latest_date}
    return next(iter(latest_values)) if len(latest_values) == 1 else None


def extract_response_to_last_platinum(
    rows: list[dict], schemes: list[dict] | None = None
) -> str | None:
    """Extract a response explicitly linked to the latest platinum-containing scheme."""
    platinum = [s for s in (schemes or []) if s.get("has_platinum") is True]
    if not platinum:
        return None
    target = max(platinum, key=lambda s: s.get("start") or date.min)
    return _extract_response_for_platinum_target(rows, target)


def extract_response_to_first_line(
    rows: list[dict], schemes: list[dict] | None = None
) -> str | None:
    """Extract a response explicitly linked to the latest first-line platinum scheme."""
    first_line_platinum = [
        s for s in (schemes or [])
        if s.get("has_platinum") is True
        and 1 in {int(x) for x in (s.get("lines") or s.get("line") or [])
                  if str(x).strip().isdigit()}
    ]
    if not first_line_platinum:
        return None
    target = max(first_line_platinum, key=lambda s: s.get("start") or date.min)
    return _extract_response_for_platinum_target(rows, target)


def match_prr_events_to_platinum_schemes(
    sost_events: list[dict] | None, schemes: list[dict] | None
) -> list[dict]:
    """Link PRR progression candidates to platinum schemes conservatively.

    A temporal match is only a candidate. A diagnosis-level link is accepted
    only when an upstream source explicitly supplies ``prr_diagnosis_id`` on
    the RSS scheme and it equals the PRR event's ``id_diagnoz``. The current
    RSS reader does not supply this crosswalk, so existing production data
    remain unresolved. Even an exact crosswalk does not adjudicate progression
    clinically and never makes the event an automatic PFI endpoint.
    """
    events = sost_events or []
    platinum = [
        (index, scheme) for index, scheme in enumerate(schemes or [])
        if scheme.get("has_platinum")
    ]
    output = []
    progression_categories = {"progression_candidate"}

    for event in events:
        event_date = _parse_date(event.get("date_detected"))
        category = event.get("event_category_candidate")
        event_diagnosis_id = event.get("id_diagnoz")
        prr_diagnosis_link = event.get("c56_diagnosis_linkage") or {}
        prr_diagnosis_link_status = prr_diagnosis_link.get("status")
        candidates = []
        id_matches = []
        prr_link_blocks_event = prr_diagnosis_link_status in {
            "not_linked_to_c56_diagnosis",
            "unresolved_missing_prr_diagnosis_id",
        }
        for index, scheme in platinum if not prr_link_blocks_event else []:
            last_admin = _parse_date(scheme.get("last_administration_date"))
            if not event_date or not last_admin or last_admin > event_date:
                continue
            candidate = {
                "scheme_index": index,
                "last_administration_date": last_admin.isoformat(),
            }
            candidates.append(candidate)
            # This field is deliberately explicit: do not equate unrelated
            # RSS primary keys or visit IDs with the PRR diagnosis identifier.
            scheme_diagnosis_id = scheme.get("prr_diagnosis_id")
            if (event_diagnosis_id is not None
                    and scheme_diagnosis_id is not None
                    and str(event_diagnosis_id).strip() == str(scheme_diagnosis_id).strip()):
                id_matches.append(candidate)

        has_explicit_crosswalk = any(
            scheme.get("prr_diagnosis_id") is not None for _, scheme in platinum
        )
        if prr_diagnosis_link_status == "not_linked_to_c56_diagnosis":
            status = "not_linked_to_c56_diagnosis"
            reason = (
                "PRR event foreign key points to a diagnosis not present in the "
                "patient's C56 diagnosis set"
            )
        elif prr_diagnosis_link_status == "unresolved_missing_prr_diagnosis_id":
            status = "unresolved_missing_prr_diagnosis_link"
            reason = "PRR event has no ID_NUM_DIAGNOZ to link it to a C56 diagnosis"
        elif category not in progression_categories:
            status = "not_progression_candidate"
            reason = "event_code_not_classified_as_progression_candidate"
        elif not event_date:
            status = "unresolved_missing_event_date"
            reason = "progression_candidate_has_no_documented_detection_date"
        elif not platinum:
            status = "unresolved_no_platinum_scheme"
            reason = "no_platinum_scheme_in_rss_treatment_history"
        elif not candidates:
            status = "unresolved_no_prior_platinum_administration_date"
            reason = "no_platinum_administration_date_on_or_before_event_date"
        elif id_matches:
            status = "linked_by_explicit_diagnosis_id_pending_validation"
            reason = (
                "explicit_prr_diagnosis_id_matches; clinical progression status "
                "and PFI endpoint still require expert validation"
            )
        elif has_explicit_crosswalk:
            status = "unresolved_no_matching_diagnosis_crosswalk"
            reason = "explicit_prr_diagnosis_id_does_not_match_temporal_platinum_candidates"
        else:
            status = "unresolved_missing_diagnosis_crosswalk"
            reason = (
                "PRR diagnosis ID is not available in RSS rows; temporal candidates "
                "cannot establish same-episode linkage"
            )

        output.append({
            "source_record_id": event.get("source_record_id"),
            "prr_diagnosis_id": event_diagnosis_id,
            "prr_diagnosis_link_status": prr_diagnosis_link_status or "not_evaluated_legacy_event",
            "date_detected": event.get("date_detected"),
            "event_category_candidate": category,
            "link_status": status,
            "reason": reason,
            "temporal_platinum_candidates": candidates,
            "diagnosis_id_matches": id_matches,
            "rss_diagnosis_id_available": has_explicit_crosswalk,
            "eligible_as_pfi_progression_endpoint": False,
            "requires_expert_validation": True,
        })
    return output


def enrich_pipeline(pipeline: dict, prr_data: dict | None) -> dict:
    """Enrich pipeline JSON with PRR morphology, grade, and stage data."""
    if not isinstance(pipeline, dict):
        return pipeline

    npolis = pipeline.get("patientId")

    
    if prr_data is None:
        pipeline["_prr"] = {"matched": False, "reason": "no_prr_data"}
        return pipeline

    info = prr_data.get(npolis) if npolis else None
    if info is None:
        pipeline["_prr"] = {"matched": False, "reason": "no_record_in_prr"}
        return pipeline

    pipeline["_prr"] = info
    if not info.get("matched"):
        return pipeline

    meta = pipeline.setdefault("_meta", {})
    meta["prr_event_linkage"] = match_prr_events_to_platinum_schemes(
        info.get("sost_opuh_proc"), meta.get("schemes")
    )

    
    hist = pipeline.get("histology") or {}
    prr_hist = info.get("histology") or {}

    if not hist.get("code") and prr_hist.get("code"):
        hist["code"] = prr_hist["code"]
        hist["description"] = MORPHOLOGY_DESCRIPTIONS.get(prr_hist["code"])
        icdo_catalog, who_catalog = _load_morphology_catalogs()
        if icdo_catalog and who_catalog:
            match = lookup_morphology(prr_hist["code"], icdo_catalog, who_catalog,
                                      site_from_icd10("C56"))
            hist["description"] = match.get("icdo_name") or hist["description"]
            hist["classification_crosscheck"] = {
                "system": "WHO", "status": match.get("who_status"),
                "name": match.get("who_name"), "informational_only": True,
            }
        hist["source"] = "ПРР"

    if not hist.get("grade") and prr_hist.get("grade"):
        hist["grade"] = prr_hist["grade"]
        if not hist.get("source"):
            hist["source"] = "ПРР"

    
    
    if prr_hist.get("grade_state"):
        hist["grade_state"] = prr_hist["grade_state"]

    pipeline["histology"] = hist

    
    stage_prr = info.get("stage_at_diagnosis") or {}
    pipeline.setdefault("_meta", {})["stage_at_diagnosis"] = {
        "code":       stage_prr.get("code"),
        "name":       stage_prr.get("name"),
        "figo":       stage_prr.get("figo"),
        "code_state": stage_prr.get("code_state"),
        "source":     "ПРР" if stage_prr.get("code_state") == "filled" else None,
    }

    
    pfi_missing = ((pipeline.get("_meta") or {}).get("pfi_calculation") or {}).get(
        "missing_fields", []
    )
    pipeline["_meta"]["missing_fields"] = sorted(set(
        _recompute_missing_fields(
            pipeline["histology"],
            pipeline.get("response_to_last_platinum"),
            pipeline.get("response_to_first_line"),
        ) + list(pfi_missing)
    ))

    return pipeline


def _serialize_scheme(s: dict) -> dict:
    """Convert a treatment scheme to its pipeline JSON metadata record."""
    return {
        "start":         _iso(s["start"]),
        "end":           _iso(s["end"]),
        "mnn":           s["mnn"],
        "sh":            s["sh"],
        "sh_raw":        s["sh_raw"],
        "line":          s["lines"],
        "therapy_phase_codes": s.get("therapy_phases", []),
        "therapy_phase_labels": s.get("therapy_phase_labels", []),
        "n015_evidence": s.get("n015_evidence", []),
        "n015_unknown_values": s.get("n015_unknown_values", []),
        "n_inj":         s["n_inj"],
        "administration_dates": s.get("administration_dates", []),
        "first_administration_date": s.get("first_administration_date"),
        "last_administration_date": s.get("last_administration_date"),
        "visits":        [v[:VISIT_ID_PREVIEW_LEN] for v in s["visits"]],
        "has_platinum":  s["has_platinum"],
        "is_maintenance": s.get("is_maintenance"),
        "pfi_at_scheme": s.get("pfi_at_scheme"),
        "pfi_at_scheme_basis": s.get("pfi_at_scheme_basis"),
        "cycles_count":  s.get("cycles_count", 0),
        "grouping_evidence": s.get("grouping_evidence", {}),
        "mo_list":       s.get("mo_list", []),  
    }


def _serialize_visit(v: dict, stages_by_visit: dict) -> dict:
    """Convert a visit to its pipeline JSON summary record."""
    return {
        "id":    v["onk_sl_id"][:VISIT_ID_PREVIEW_LEN],
        "start": _iso(v["date_start"]),
        "end":   _iso(v["date_end"]),
        "mnn":   sorted(v["mnn"]),
        "sh":    sorted(v["code_sh"]),
        "line":  sorted(v["lines"]),
        "therapy_phase_codes": sorted(v.get("therapy_phases", set())),
        "therapy_phase_labels": [N015_LABELS[x] for x in sorted(v.get("therapy_phases", set()))],
        "n015_evidence": [
            {"usl_tip": usl_tip, "raw_value": raw, "raw_type": raw_type,
             "status": status, "normalized_code": code, "label": label,
             "onk_usl_id": onk_usl_id, "source_label": source_label}
            for usl_tip, raw, raw_type, status, code, label, onk_usl_id, source_label
            in sorted(v.get("n015_evidence", set()), key=lambda item: tuple("" if x is None else str(x) for x in item))
        ],
        "n015_unknown_values": sorted(v.get("n015_unknown_values", set())),
        "n_inj": v["n_inj"],
        "stage": stages_by_visit.get(v["onk_sl_id"]),
        
        "code_mo":      v.get("code_mo"),
        "mo_name":      v.get("mo_name"),
        "mo_name_full": v.get("mo_name_full"),
    }


def _platinum_history_status(
    schemes: list[dict], history_completeness: dict | None = None
) -> dict:
    """Determine platinum exposure without inferring absence from an empty sample."""
    if any(s.get("has_platinum") is True for s in schemes):
        return {
            "status": "PRESENT",
            "basis": "platinum_scheme_observed",
            "source": "РСС: извлечённые лекарственные схемы",
        }

    evidence = history_completeness or {}
    if (
        evidence.get("verified") is True
        and evidence.get("status") == "COMPLETE"
        and evidence.get("scope") == "lifetime"
        and isinstance(evidence.get("source"), str)
        and evidence["source"].strip()
    ):
        return {
            "status": "ABSENT",
            "basis": "verified_complete_lifetime_history_without_platinum",
            "source": evidence["source"].strip(),
        }

    return {
        "status": "UNKNOWN",
        "basis": "history_completeness_not_verified",
        "source": None,
    }


def aggregate_cases(rows: list[dict[str, Any]],
                    prr_data: dict[str, Any] | None = None,
                    history_completeness: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Build a patient pipeline JSON object from flat source rows."""
    if not rows:
        return None

    
    ordered = _collect_visits(rows)
    schemes = group_into_schemes(ordered)
    pfi_months, platinum_source_scheme = compute_pfi_from_schemes(schemes)
    platinum_history = _platinum_history_status(schemes, history_completeness)
    pfi_diagnosis = (
        None if pfi_months is not None
        else _pfi_diagnosis(schemes, platinum_history)
    )
    # The PFI start point is the latest recorded platinum administration.
    # This date alone is insufficient to calculate PFI without a confirmed
    # progression date.
    pfi_start_date = (
        platinum_source_scheme.get("last_administration_date")
        if platinum_source_scheme else None
    )
    pfi_missing_fields = []
    if platinum_source_scheme:
        if not pfi_start_date:
            pfi_missing_fields.append("last_platinum_administration_date")
        pfi_missing_fields.append("progression_date")

    relapse_type = None
    if pfi_months is not None:
        relapse_type = classify_relapse_by_pfi(pfi_months)

    last_scheme = schemes[-1] if schemes else None

    pfi_per_scheme = compute_pfi_per_scheme(schemes)
    for s, pfi in zip(schemes, pfi_per_scheme):
        s["pfi_at_scheme"] = pfi
        s["pfi_at_scheme_basis"] = "NEXT_SCHEME_START_PROXY" if pfi is not None else None

    
    stages_by_visit = extract_stage_per_visit(rows)
    current_stage = stages_by_visit.get(
        ordered[-1]["onk_sl_id"]) if ordered else None

    all_unresolved_t = sorted({
        s["unresolved"]["t"]
        for s in stages_by_visit.values()
        if s.get("unresolved") and "t" in s["unresolved"]
    })

    
    histology = extract_histology(rows, site=site_from_icd10("C56"))
    response_to_last_platinum = extract_response_to_last_platinum(rows, schemes)
    response_to_first_line = extract_response_to_first_line(rows, schemes)

    
    visits_with_drugs = sum(1 for v in ordered if v["mnn"])
    visits_without_drugs = len(ordered) - visits_with_drugs
    visits_without_sh = sum(
        1 for v in ordered
        if v["mnn"] and not any(_normalize_sh(s) for s in v["code_sh"])
    )

    
    mo_pairs = {
        (v.get("code_mo"), v.get("mo_name"), v.get("mo_name_full"))
        for v in ordered
        if v.get("code_mo") or v.get("mo_name")
    }
    mo_list = [
        {"code_mo": c, "mo_name": n, "mo_name_full": f}
        for (c, n, f) in sorted(mo_pairs, key=lambda x: (x[0] or "", x[1] or ""))
    ]

    
    result = {
        "patientId": rows[0]["npolis"],
        "sex": "Female",
        
        "diagnosis": {"icd10": "C56", "description": "Рак яичников"},
        "histology": histology,
        "relapse": {
            "type": relapse_type,
            "platinumFreeInterval": pfi_months,
        },
        "response_to_last_platinum": response_to_last_platinum,
        "response_to_first_line": response_to_first_line,
        "biomarkers": extract_biomarkers(rows),
        "_biomarkers_meta": extract_biomarkers_meta(rows),

        "currentTreatment": {
            "name":    ", ".join(last_scheme["mnn"]) if last_scheme else "",
            "code_sh": last_scheme["sh"] if last_scheme else [],
            "line":    last_scheme["lines"] if last_scheme else [],
        },
        "currentScheme": {
            "name":         ", ".join(last_scheme["mnn"]) if last_scheme else "",
            "code_sh":      last_scheme["sh"] if last_scheme else [],
            "code_sh_raw":  last_scheme["sh_raw"] if last_scheme else [],
            "line":         last_scheme["lines"] if last_scheme else [],
            "start":        _iso(last_scheme["start"]) if last_scheme else None,
            "end":          _iso(last_scheme["end"]) if last_scheme else None,
            "visits_count": len(last_scheme["visits"]) if last_scheme else 0,
        },
        "currentStage": current_stage,

        "_meta": {
            "visits_count": len(ordered),
            "schemes_count": len(schemes),
            "platinum_schemes_count": sum(1 for s in schemes if s["has_platinum"]),
            "platinum_history": platinum_history,
            "current_visit_dates": [
                _iso(ordered[-1]["date_start"]),
                _iso(ordered[-1]["date_end"]),
            ] if ordered else [None, None],
            "platinum_source_dates": (
                [_iso(platinum_source_scheme["start"]),
                 _iso(platinum_source_scheme["end"])]
                if platinum_source_scheme else None
            ),

            "missing_fields": sorted(set(
                _recompute_missing_fields(
                    histology, response_to_last_platinum, response_to_first_line
                ) + pfi_missing_fields
            )),

            "stage": {
                "unresolved_t_codes": all_unresolved_t,
                "visits_with_stage":  len(stages_by_visit),
                "visits_without_stage": len(ordered) - len(stages_by_visit),
            },

            "scheme_diagnostics": {
                "visits_with_drugs":    visits_with_drugs,
                "visits_without_drugs": visits_without_drugs,
                "visits_without_sh":    visits_without_sh,
                "avg_visits_per_scheme": round(visits_with_drugs / len(schemes), 2) if schemes else 0,
            },

            "pfi_diagnosis": pfi_diagnosis,
            "response_assessment": diagnose_response_evidence(
                rows, schemes, response_to_last_platinum
            ),
            "pfi_calculation": {
                "status": "UNKNOWN" if pfi_months is None else "CALCULATED",
                "start_date": pfi_start_date,
                "progression_date": None,
                "missing_fields": pfi_missing_fields,
                "reason": pfi_diagnosis,
                "policy": "PFI is not inferred from the start date of a subsequent treatment scheme",
            },
            "mo_list": mo_list,  
            "schemes": [_serialize_scheme(s) for s in schemes],
            "all_visits_summary": [
                _serialize_visit(v, stages_by_visit) for v in ordered
            ],
        },
    }

    
    prr_info = (prr_data or {}).get(result.get("patientId"))
    result["_meta"]["clinical_timeline"] = build_clinical_timeline(
        rows, schemes, prr_info
    )
    # Canonical PFI evidence object is the single source for patient-level and
    # per-scheme projections. It does not expose a numeric interval unless a
    # future, explicitly approved implementation can confirm both endpoints.
    pfi_evidence = build_pfi_evidence(
        result["_meta"]["clinical_timeline"].get("events", [])
    )
    result["_meta"]["pfi_evidence"] = pfi_evidence
    result["_meta"]["pfi_calculation"].update({
        "status": pfi_evidence["status"],
        "start_date": (pfi_evidence.get("start_endpoint") or {}).get("date"),
        "progression_date": (pfi_evidence.get("progression_endpoint") or {}).get("date"),
        "missing_fields": [
            "last_platinum_administration_date" if item == "last_platinum_administration_date"
            else "progression_date" if item == "confirmed_progression_date"
            else item
            for item in pfi_evidence["missing_requirements"]
        ],
        "reason": pfi_evidence["reason"],
        "policy": "Canonical pfi_evidence object; numeric PFI is unavailable until endpoints and calculation policy are confirmed",
    })
    # Keep confirmed endpoints separate from the operational proxy. The proxy
    # is intentionally exposed under a separate field and basis label.
    for scheme in result["_meta"].get("schemes", []):
        scheme["pfi_evidence_status"] = pfi_evidence["status"]
        scheme["pfi_evidence_ref"] = "_meta.pfi_evidence"
    pfi_proxy = build_pfi_proxy_candidate(schemes)
    proxy_months = (
        pfi_proxy.get("value_months")
        if pfi_proxy and pfi_proxy.get("status") == "CANDIDATE"
        else None
    )
    result["relapse"]["platinumFreeIntervalProxy"] = proxy_months
    result["relapse"]["typeProxy"] = (
        classify_relapse_by_pfi(proxy_months) if proxy_months is not None else None
    )
    result["_meta"]["pfi_proxy_candidate"] = pfi_proxy
    enrich_pipeline(result, prr_data)
    # Keep the complete candidate inventory for audit. The PFI proxy is also
    # consumed through the explicitly labeled adapted source policy above;
    # other candidates remain informational only.
    result["_meta"]["inference_candidates"] = build_inference_candidates(
        rows, schemes, result["_meta"].get("prr_event_linkage")
    )

    return result


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    """Build pipeline JSON from a patient source file and print a summary."""
    if not argv:
        print("Usage: python cpg_aggregator.py patient_<npolis>.json")
        return 1

    src = Path(argv[0])
    rows = json.loads(src.read_text(encoding="utf-8"))
    result = aggregate_cases(rows)
    if result is None:
        raise ValueError("The input file contains no patient records")

    out = src.with_name(src.stem.replace("_pipeline", "") + "_pipeline.json")
    out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"Записано {out}\n")

    meta = result["_meta"]
    print(f"Пациент: {result['patientId']}")
    print(f"Визитов: {meta['visits_count']}, "
          f"схем: {meta['schemes_count']}, "
          f"из них платиновых: {meta['platinum_schemes_count']}")
    print(f"PFI подтверждённый: {result['relapse']['platinumFreeInterval']}")
    proxy = result['relapse'].get('platinumFreeIntervalProxy')
    print(f"PFI ориентировочно: {proxy} мес. (до начала следующей схемы)"
          if proxy is not None else "PFI ориентировочно: нет оценки")
    print(f"Тип рецидива (оценочно): {result['relapse'].get('typeProxy') or 'не определён'}")
    cs = result.get("currentStage") or {}
    print(f"Текущая стадия: {cs.get('code') or '?'} "
          f"(T={cs.get('t') or '?'}, N={cs.get('n') or '?'}, M={cs.get('m') or '?'})")
    if meta["stage"]["unresolved_t_codes"]:
        print(f"Неразрешённые T-коды: {meta['stage']['unresolved_t_codes']}")
    print(f"Недостающие поля: {', '.join(meta['missing_fields']) or 'нет'}")
    print(f"Схемы-диагностика: {meta['scheme_diagnostics']}")
    if meta.get("mo_list"):
        print(f"МО пациента: {meta['mo_list']}")

    
    prr = result.get("_prr") or {}
    if prr.get("matched"):
        h = result.get("histology") or {}
        print(f"ПРР: matched=True (id_patient={prr.get('id_patient')}, "
              f"id_diagnoz={prr.get('id_diagnoz')}, "
              f"d_usdiag={prr.get('d_usdiag')})")
        print(f"     histology: code={h.get('code')!r} "
              f"source={h.get('source')!r} "
              f"grade={h.get('grade')!r} "
              f"grade_state={h.get('grade_state')!r}")
        sad = meta.get("stage_at_diagnosis") or {}
        if sad.get("figo"):
            print(f"     stage_at_diagnosis: figo={sad.get('figo')!r} "
                  f"(source={sad.get('source')!r})")
        if prr.get("evolution_warning"):
            print(f"     ⚠ evolution_warning: {prr.get('all_c56_diagnoses')}")
    else:
        print(f"ПРР: matched=False (reason={prr.get('reason') or 'not_matched'})")

    print("\n── Схемы ──")
    for i, s in enumerate(meta["schemes"], 1):
        flag = "💊" if s["has_platinum"] else "  "
        print(f"  {i}. {flag} {s['start']}..{s['end']} | "
              f"sh={','.join(s['sh']) or '—'} | "
              f"{', '.join(s['mnn'])} | "
              f"визитов: {len(s['visits'])} | "
              f"МО: {[m['mo_name'] for m in s.get('mo_list', [])] or '—'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
