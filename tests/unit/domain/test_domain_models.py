from datetime import date

import pytest
from pydantic import ValidationError

from clinical_pipeline.domain.enums import EvidenceStatus, TruthStatus
from clinical_pipeline.domain.models import ClinicalFact, PatientRecord, RuleCheckResult


def test_unknown_is_explicit_and_not_false() -> None:
    check = RuleCheckResult(
        rule_id="example-rule",
        status=TruthStatus.UNKNOWN,
        explanation_code="MISSING_REQUIRED_FACT",
        message="Недостаточно данных",
        missing_concepts=["progression_date"],
    )
    assert check.status is TruthStatus.UNKNOWN
    assert check.status is not TruthStatus.FALSE


def test_fact_preserves_raw_value_and_provenance() -> None:
    fact = ClinicalFact(
        fact_id="f-1",
        concept="morphology_code",
        value="8461/3",
        raw_value="8461 / 3",
        status=EvidenceStatus.CONFIRMED,
    )
    assert fact.raw_value == "8461 / 3"


def test_treatment_cycle_count_cannot_be_negative() -> None:
    from clinical_pipeline.domain.models import TreatmentEpisode

    with pytest.raises(ValidationError):
        TreatmentEpisode(episode_id="e-1", cycle_count=-1)


def test_patient_source_coverage_is_explicit() -> None:
    patient = PatientRecord(
        patient_key="test-patient",
        source_coverage_start=date(2018, 1, 1),
        source_history_complete=False,
    )
    assert patient.source_history_complete is False
