from __future__ import annotations

from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field

from .enums import EvidenceStatus, OverallVerdict, TruthStatus


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Provenance(StrictModel):
    source_system: str
    source_table: str | None = None
    source_field: str | None = None
    source_record_id: str | None = None
    observed_at: datetime | None = None
    valid_at: date | None = None
    transformation_id: str | None = None
    transformation_version: str | None = None


class ClinicalFact(StrictModel):
    fact_id: str
    concept: str
    value: str | int | float | bool | date | None
    raw_value: str | None = None
    status: EvidenceStatus = EvidenceStatus.CONFIRMED
    provenance: list[Provenance] = Field(default_factory=list)


class ClinicalEvent(StrictModel):
    event_id: str
    event_type: str
    event_date: date | None = None
    facts: list[ClinicalFact] = Field(default_factory=list)
    provenance: list[Provenance] = Field(default_factory=list)


class TreatmentEpisode(StrictModel):
    episode_id: str
    start_date: date | None = None
    end_date: date | None = None
    regimen_code: str | None = None
    drug_codes: list[str] = Field(default_factory=list)
    line_of_therapy: str | None = None
    cycle_count: int | None = Field(default=None, ge=0)
    events: list[ClinicalEvent] = Field(default_factory=list)


class PatientRecord(StrictModel):
    patient_key: str
    facts: list[ClinicalFact] = Field(default_factory=list)
    events: list[ClinicalEvent] = Field(default_factory=list)
    treatment_episodes: list[TreatmentEpisode] = Field(default_factory=list)
    source_coverage_start: date | None = None
    source_coverage_end: date | None = None
    source_history_complete: bool | None = None


class RuleCheckResult(StrictModel):
    rule_id: str
    status: TruthStatus
    explanation_code: str
    message: str
    evidence_fact_ids: list[str] = Field(default_factory=list)
    missing_concepts: list[str] = Field(default_factory=list)


class VerificationResult(StrictModel):
    patient_key: str
    overall_verdict: OverallVerdict
    checks: list[RuleCheckResult] = Field(default_factory=list)
    guideline_id: str
    guideline_version: str
    ontology_version: str
    run_id: str
