"""Conservative, provenance-preserving PFI evidence model.

This module deliberately does not infer a progression date or calculate a
clinical PFI. It builds an evidence object from source-event inventory and
validates status transitions without changing Rule Engine behavior.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

SCHEMA_VERSION = "1.0"
CALCULATION_POLICY_VERSION = "KR547_PFI_CALENDAR_MONTHS_V1"
VALID_STATUSES = {"CONFIRMED", "CANDIDATE", "UNKNOWN", "NOT_APPLICABLE", "REJECTED"}


def _date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _endpoint(event: dict, *, semantic_status: str, link_status: str) -> dict:
    return {
        "event_id": event.get("event_id"),
        "event_type": event.get("event_type"),
        "date": event.get("event_date"),
        "source": deepcopy(event.get("source") or {}),
        "diagnosis_link": {
            "status": link_status,
            "key_type": None,
            "source_value": None,
            "reason": "No documented PRR-RSS diagnosis/episode crosswalk is available",
        },
        "semantic_status": semantic_status,
        "validation": {"status": "PENDING", "review_reference": None},
    }


def build_pfi_evidence(events: list[dict] | None) -> dict:
    """Build patient-level PFI evidence without producing a numeric interval."""
    events = list(events or [])
    platinum_events = [
        e for e in events
        if e.get("event_type") == "PLATINUM_ADMINISTRATION"
        and _date(e.get("event_date")) is not None
    ]
    platinum_events.sort(key=lambda e: (_date(e.get("event_date")), str(e.get("event_id") or "")))
    start_event = platinum_events[-1] if platinum_events else None
    start_date = _date(start_event.get("event_date")) if start_event else None

    progression_candidates = []
    for event in events:
        if event.get("event_type") != "TUMOR_STATUS_DETECTION":
            continue
        if event.get("candidate_classification") != "progression_candidate":
            continue
        event_date = _date(event.get("event_date"))
        if event_date is None:
            continue
        # Pair each event with the latest platinum administration that precedes
        # that event. A later platinum course must not erase an earlier valid
        # temporal candidate for a different recurrence/progression episode.
        prior_platinum = []
        for item in platinum_events:
            platinum_date = _date(item.get("event_date"))
            if platinum_date is not None and platinum_date <= event_date:
                prior_platinum.append(item)
        if not prior_platinum:
            continue
        paired_start = prior_platinum[-1]
        candidate = _endpoint(
            event,
            semantic_status="source_candidate_not_clinically_adjudicated",
            link_status="UNKNOWN",
        )
        candidate["paired_platinum_endpoint"] = _endpoint(
            paired_start,
            semantic_status="source_fact_temporal_pair_only",
            link_status="CONFIRMED_WITHIN_RSS",
        )
        candidate["pairing_status"] = "TEMPORAL_CANDIDATE_ONLY"
        progression_candidates.append(candidate)
    progression_candidates.sort(key=lambda e: (e.get("date") or "", str(e.get("event_id") or "")))

    if start_event and progression_candidates:
        status = "CANDIDATE"
        reason = "progression_candidate_exists_but_clinical_adjudication_and_cross_registry_linkage_are_unverified"
    elif not start_event:
        status = "UNKNOWN"
        reason = "no_verified_platinum_administration_endpoint_in_accessible_event_inventory"
    else:
        status = "UNKNOWN"
        reason = "no_eligible_progression_endpoint_in_accessible_event_inventory"

    start_endpoint = (
        _endpoint(start_event, semantic_status="source_fact", link_status="CONFIRMED_WITHIN_RSS")
        if start_event else None
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "interval_days": None,
        "interval_months": None,
        "platinum_sensitivity": None,
        "start_endpoint": start_endpoint,
        "progression_endpoint": None,
        "progression_candidates": progression_candidates,
        "calculation": {
            "status": "NOT_CALCULATED",
            "policy_version": CALCULATION_POLICY_VERSION,
            "reason": "No confirmed progression endpoint; the KR-547 date-anchor formula is fixed in the implementation",
        },
        "missing_requirements": [
            item for item, missing in (
                ("last_platinum_administration_date", start_endpoint is None),
                ("confirmed_progression_date", True),
                # A crosswalk is required only when a source progression
                # candidate exists to link to the platinum treatment episode.
                ("same_diagnosis_episode_crosswalk", bool(progression_candidates)),
            ) if missing
        ],
        "reason": reason,
        "rule_engine_eligible": False,
    }


def validate_pfi_evidence(evidence: dict) -> list[str]:
    """Return invariant violations; an empty list means structurally valid."""
    errors: list[str] = []
    status = evidence.get("status")
    if status not in VALID_STATUSES:
        errors.append("invalid_status")
    if status != "CONFIRMED":
        if evidence.get("interval_days") is not None or evidence.get("interval_months") is not None:
            errors.append("non_confirmed_status_has_numeric_interval")
        if evidence.get("platinum_sensitivity") is not None:
            errors.append("non_confirmed_status_has_platinum_sensitivity")
        if evidence.get("rule_engine_eligible") is not False:
            errors.append("non_confirmed_status_is_rule_engine_eligible")
    else:
        if evidence.get("interval_days") is None or evidence.get("interval_months") is None:
            errors.append("confirmed_status_missing_numeric_interval")
        if not evidence.get("calculation", {}).get("policy_version"):
            errors.append("confirmed_status_missing_policy_version")
        if not evidence.get("start_endpoint") or not evidence.get("progression_endpoint"):
            errors.append("confirmed_status_missing_endpoint")
        if evidence.get("rule_engine_eligible") is not True:
            errors.append("confirmed_status_not_rule_engine_eligible")
    return errors


def transition_pfi_status(evidence: dict, target_status: str, *, review_reference: str | None = None) -> dict:
    """Apply only safe transitions supported by evidence and review metadata.

    Expert rejection is supported. Confirmation is intentionally blocked until
    the production contract contains both adjudicated endpoints and an approved
    calculation policy; this step does not invent either.
    """
    if target_status not in VALID_STATUSES:
        raise ValueError(f"Unsupported PFI status: {target_status}")
    result = deepcopy(evidence)
    current = result.get("status")
    if target_status == current:
        return result
    if target_status == "REJECTED":
        if current != "CANDIDATE" or not result.get("progression_candidates"):
            raise ValueError("REJECTED requires at least one active progression candidate")
        if not review_reference or not str(review_reference).strip():
            raise ValueError("REJECTED requires a non-empty expert review reference")
        result["status"] = "REJECTED"
        result["reason"] = "all_progression_candidates_rejected_by_expert_review"
        result["expert_review"] = {"decision": "REJECTED", "review_reference": str(review_reference).strip(),
                                   "scope": "all_progression_candidates_in_this_patient_pfi_object"}
        for candidate in result.get("progression_candidates", []):
            candidate["validation"] = {"status": "REJECTED", "review_reference": str(review_reference).strip()}
        result["interval_days"] = None
        result["interval_months"] = None
        result["platinum_sensitivity"] = None
        result["rule_engine_eligible"] = False
        result["calculation"] = {"status": "NOT_CALCULATED", "policy_version": None,
                                 "reason": "Rejected endpoint cannot be used for PFI"}
        return result
    if target_status == "CONFIRMED":
        raise ValueError("CONFIRMED is blocked until endpoint adjudication and diagnosis/episode linkage are implemented")
    raise ValueError(f"Transition {current!r} -> {target_status!r} is not enabled in this implementation step")
