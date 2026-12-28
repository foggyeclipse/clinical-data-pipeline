"""Application adapter for the main data-processing pipeline."""
from __future__ import annotations

from pathlib import Path

from pipeline.cpg_aggregator import aggregate_cases
from pipeline.cpg_checker import evaluate, load_ontology


def aggregate(rows: list[dict], prr_data: dict | None = None) -> dict | None:
    """Aggregate source records into a unified patient representation."""
    return aggregate_cases(rows, prr_data)


def verify(patient_pipeline: dict, ontology_path: str | None = None) -> dict:
    """Run symbolic verification against the clinical ontology."""
    resolved_path = str(Path(ontology_path).expanduser()) if ontology_path else None
    return evaluate(patient_pipeline, load_ontology(resolved_path))
