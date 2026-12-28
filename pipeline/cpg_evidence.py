"""Deterministic, auditable evidence normalization for clinical facts.

This module does not infer clinical outcomes from temporal coincidence. It only
normalizes explicit source values and preserves the source key used.
"""
from __future__ import annotations

import re
from typing import Any


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold())


_MAINTENANCE_TRUE = {
    "maintenance", "maintenance therapy", "maintenance treatment",
    "поддерживающая", "поддерживающая терапия", "поддерживающее лечение",
    "поддерживающий этап", "поддерживающая фаза",
}
_MAINTENANCE_FALSE = {
    "induction", "induction therapy", "chemotherapy", "active treatment",
    "лечебная", "лечебная терапия", "химиотерапия", "индукционная терапия",
}


def resolve_maintenance_evidence(
    scheme: dict, maintenance_drug: bool, ontology_maintenance: bool | None = None
) -> dict:
    """Resolve maintenance only from explicit, interpretable source evidence.

    An ontology regimen explicitly declared as maintenance is sufficient
    semantic evidence: this is a property of the selected regimen, not an
    inference from drug sequence. Explicit source values that contradict the
    ontology are surfaced as a conflict rather than silently preferred.
    """
    for key in ("is_maintenance", "maintenance"):
        value = scheme.get(key)
        if isinstance(value, bool):
            if ontology_maintenance is not None and value != ontology_maintenance:
                return {
                    "status": "CONFLICT", "value": None,
                    "evidence_level": "CONFLICT", "source_field": key,
                    "source_value": value, "method": "explicit_ontology_conflict",
                }
            return {
                "status": "CONFIRMED", "value": value,
                "evidence_level": "EXPLICIT", "source_field": key,
                "source_value": value, "method": "explicit_boolean",
            }
        if isinstance(value, (int, str)):
            token = _norm(value)
            if token in {"1", "true", "yes", "да", "1.0"}:
                if ontology_maintenance is False:
                    return {"status": "CONFLICT", "value": None,
                            "evidence_level": "CONFLICT", "source_field": key,
                            "source_value": value, "method": "explicit_ontology_conflict"}
                return {"status": "CONFIRMED", "value": True,
                        "evidence_level": "EXPLICIT", "source_field": key,
                        "source_value": value, "method": "normalized_boolean"}
            if token in {"0", "false", "no", "нет", "0.0"}:
                if ontology_maintenance is True:
                    return {"status": "CONFLICT", "value": None,
                            "evidence_level": "CONFLICT", "source_field": key,
                            "source_value": value, "method": "explicit_ontology_conflict"}
                return {"status": "CONFIRMED", "value": False,
                        "evidence_level": "EXPLICIT", "source_field": key,
                        "source_value": value, "method": "normalized_boolean"}

    for key in ("therapy_phase", "treatment_phase", "treatment_intent", "prim_etl"):
        value = scheme.get(key)
        token = _norm(value)
        if not token:
            continue
        if token in _MAINTENANCE_TRUE:
            if ontology_maintenance is False:
                return {"status": "CONFLICT", "value": None,
                        "evidence_level": "CONFLICT", "source_field": key,
                        "source_value": value, "method": "phase_ontology_conflict"}
            return {"status": "CONFIRMED", "value": True,
                    "evidence_level": "DERIVED", "source_field": key,
                    "source_value": value, "method": "controlled_phase_mapping"}
        if token in _MAINTENANCE_FALSE:
            if ontology_maintenance is True:
                return {"status": "CONFLICT", "value": None,
                        "evidence_level": "CONFLICT", "source_field": key,
                        "source_value": value, "method": "phase_ontology_conflict"}
            return {"status": "CONFIRMED", "value": False,
                    "evidence_level": "DERIVED", "source_field": key,
                    "source_value": value, "method": "controlled_phase_mapping"}

    if ontology_maintenance is not None:
        return {"status": "CONFIRMED", "value": ontology_maintenance,
                "evidence_level": "ONTOLOGY", "source_field": "ontology.isMaintenanceTherapy",
                "source_value": ontology_maintenance, "method": "ontology_regimen_semantics"}

    if not maintenance_drug:
        return {"status": "NOT_APPLICABLE", "value": False,
                "evidence_level": "DERIVED", "source_field": None,
                "source_value": None, "method": "drug_not_in_maintenance_set"}
    return {"status": "UNKNOWN", "value": None,
            "evidence_level": "UNKNOWN", "source_field": None,
            "source_value": None, "method": "no_explicit_phase_evidence"}


def normalize_response_evidence(row: dict) -> dict | None:
    """Normalize response aliases only when linked to a named treatment.

    Linkage requires scheme start (or scheme identifier) and assessment date;
    an unlinked generic response is deliberately ignored.
    """
    response = None
    source_field = None
    for key in ("response_to_last_platinum", "recist_response", "response"):
        value = row.get(key)
        if value not in (None, ""):
            response, source_field = value, key
            break
    if response is None:
        return None
    scheme_start = row.get("response_platinum_scheme_start")
    scheme_id = row.get("response_platinum_scheme_id")
    assessment_date = row.get("response_assessment_date")
    if not (scheme_start or scheme_id) or not assessment_date:
        return None
    return {
        "value": response,
        "source_field": source_field,
        "scheme_start": scheme_start,
        "scheme_id": scheme_id,
        "assessment_date": assessment_date,
        "evidence_level": "EXPLICIT",
        "linkage_method": "explicit_scheme_reference_and_assessment_date",
    }
