"""Auditable source-adapted estimates for incomplete clinical data.

The legacy-style PFI proxy remains explicitly distinct from confirmed
clinical evidence. The adapted policy may use it for an operational rule
check, while retaining its proxy status and provenance in every output.
"""
from __future__ import annotations

from datetime import date
from typing import Any

SCHEMA_VERSION = "1.0"
RESPONSE_KEYS = ("response_to_last_platinum", "recist_response", "response")


def _date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _iso(value: Any) -> str | None:
    parsed = _date(value)
    return parsed.isoformat() if parsed else None


def build_pfi_proxy_candidate(schemes: list[dict] | None) -> dict | None:
    """Reproduce the old next-regimen-start heuristic as a non-clinical proxy.

    This is explicitly NOT PFI: the end anchor is the next scheme start, not a
    confirmed progression date. It must not be copied to ``relapse`` or used
    by the normative Rule Engine.
    """
    schemes = list(schemes or [])
    platinum = [
        (i, scheme) for i, scheme in enumerate(schemes)
        if scheme.get("has_platinum") is True
    ]
    if not platinum:
        return None
    index, source = platinum[-1]
    start = _date(source.get("last_administration_date")) or _date(source.get("end")) or _date(source.get("start"))
    next_scheme = next((s for s in schemes[index + 1:] if _date(s.get("start")) and (start is None or _date(s.get("start")) > start)), None)
    if not start or not next_scheme:
        return {
            "candidate_type": "PFI_PROXY",
            "status": "INCOMPLETE_CANDIDATE",
            "value_months": None,
            "start_date": start.isoformat() if start else None,
            "end_date": _iso(next_scheme.get("start")) if next_scheme else None,
            "end_anchor_type": "NEXT_SCHEME_START_PROXY",
            "clinical_fact": False,
            "rule_engine_eligible": False,
            "adapted_policy_eligible": False,
            "confidence": "LOW",
            "reason": "adapted_proxy_requires_last_platinum_date_and_a_later_scheme_start",
            "limitations": ["next_scheme_start_is_not_confirmed_progression_date", "not_a_KR547_PFI_value"],
        }
    end = _date(next_scheme.get("start"))
    if end is None:
        raise ValueError("A later scheme must have a valid start date")
    days = (end - start).days
    return {
        "candidate_type": "PFI_PROXY",
        "status": "CANDIDATE",
        "value_months": max(0, days // 30),
        "interval_days": days,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "end_anchor_type": "NEXT_SCHEME_START_PROXY",
        "start_source": "RSS.last_platinum_administration_date_or_scheme_end",
        "end_source": "RSS.next_scheme.start",
        "platinum_scheme_index": index,
        "next_scheme_index": schemes.index(next_scheme),
        "clinical_fact": False,
        "rule_engine_eligible": False,
        "adapted_policy_eligible": True,
        "rule_input_policy": "ADAPTED_NEXT_SCHEME_START_PROXY",
        "confidence": "LOW",
        "reason": "adapted_temporal_proxy_used_with_explicit_label",
        "limitations": ["next_scheme_start_is_not_confirmed_progression_date", "not_a_KR547_PFI_value", "30_day_month_approximation"],
    }


def build_unlinked_response_candidates(rows: list[dict] | None) -> list[dict]:
    """Preserve legacy response aliases that lack treatment/date linkage."""
    candidates = []
    for row_index, row in enumerate(rows or []):
        for field in RESPONSE_KEYS:
            value = row.get(field)
            if value in (None, ""):
                continue
            has_scheme_start = bool(_date(row.get("response_platinum_scheme_start")))
            has_scheme_id = row.get("response_platinum_scheme_id") not in (None, "")
            has_link = has_scheme_start or has_scheme_id
            has_date = bool(_date(row.get("response_assessment_date")))
            # Scheme-ID-only references are retained until a crosswalk can
            # resolve them to the grouped RSS scheme.
            if has_scheme_start and has_date:
                continue
            candidates.append({
                "candidate_type": "UNLINKED_RESPONSE",
                "status": "UNLINKED_CANDIDATE",
                "source": "RSS_INPUT_ROW",
                "source_row_index": row_index,
                "source_field": field,
                "raw_value": str(value),
                "assessment_date_candidate": _iso(row.get("response_assessment_date") or row.get("diag_date")),
                "scheme_link_present": has_link,
                "scheme_start_present": has_scheme_start,
                "scheme_id_present": has_scheme_id,
                "assessment_date_present": has_date,
                "clinical_fact": False,
                "rule_engine_eligible": False,
                "confidence": "LOW",
                "reason": "legacy_response_value_has_no_complete_scheme_link_and_assessment_date",
            })
    return candidates


def build_platinum_history_candidate(schemes: list[dict] | None) -> dict | None:
    """Describe source-level non-observation without asserting lifetime absence."""
    schemes = list(schemes or [])
    if any(scheme.get("has_platinum") is True for scheme in schemes):
        return None
    return {
        "candidate_type": "PLATINUM_NOT_OBSERVED",
        "status": "SOURCE_NON_OBSERVATION",
        "observed_platinum_schemes": 0,
        "source_scope": "ACCESSIBLE_RSS_TREATMENT_HISTORY",
        "clinical_fact": False,
        "rule_engine_eligible": False,
        "confidence": "LOW",
        "reason": "no_platinum_scheme_was_found_in_the_accessible_RSS_extract",
        "limitations": ["does_not_prove_no_platinum_in_lifetime_history", "coverage_period_is_not_verified"],
    }


def build_inference_candidates(
    rows: list[dict] | None,
    schemes: list[dict] | None,
    prr_matches: list[dict] | None = None,
) -> dict:
    """Build a stable, serializable inventory of heuristic candidates."""
    candidates: list[dict] = []
    pfi_proxy = build_pfi_proxy_candidate(schemes)
    if pfi_proxy:
        candidates.append(pfi_proxy)
    candidates.extend(build_unlinked_response_candidates(rows))
    platinum_observation = build_platinum_history_candidate(schemes)
    if platinum_observation:
        candidates.append(platinum_observation)
    for match in prr_matches or []:
        if match.get("temporal_platinum_candidates"):
            candidates.append({
                "candidate_type": "PRR_RSS_EPISODE_LINK",
                "status": "TEMPORAL_LINK_CANDIDATE",
                "source": "PRR_T_SOST_OPUH_PROC_AND_RSS_DRUG_ADMINISTRATION",
                "prr_source_record_id": match.get("source_record_id"),
                "event_date_candidate": match.get("date_detected"),
                "event_category_candidate": match.get("event_category_candidate"),
                "temporal_platinum_candidates": match.get("temporal_platinum_candidates"),
                "explicit_diagnosis_link_status": match.get("link_status"),
                "clinical_fact": False,
                "rule_engine_eligible": False,
                "confidence": "LOW",
                "reason": "temporal_proximity_generates_candidate_but_does_not_confirm_same_episode_or_progression",
            })
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "CANDIDATES_FOR_EXPERT_REVIEW",
        "candidate_count": len(candidates),
        "rule_engine_input": False,
        "candidates": candidates,
    }
