"""Tests for separate patient-history and latest-scheme verdicts."""

from rdflib import Graph

from pipeline import cpg_checker


def test_history_and_last_scheme_verdict_are_separate(monkeypatch):
    monkeypatch.setattr(cpg_checker, "build_catalog", lambda graph: {})
    outcomes = [
        {"index": 1, "verdict": cpg_checker.VERDICT_COMPLIANT,
         "mnn": ["карбоплатин"], "start": "2024-01-01", "end": "2024-03-01",
         "condition": "C1", "reason": "Соответствует"},
        {"index": 2, "verdict": cpg_checker.VERDICT_INSUFFICIENT,
         "mnn": ["олапариб"], "start": "2024-04-01", "end": "2024-06-01",
         "condition": "C2", "reason": "Недостаточно данных"},
    ]
    monkeypatch.setattr(
        cpg_checker, "evaluate_single_scheme",
        lambda data, scheme, index, graph, **kwargs: outcomes[index - 1],
    )
    data = {
        "diagnosis": {"icd10": "C56"},
        "_meta": {"schemes": [{"start": "2024-01-01"}, {"start": "2024-04-01"}]},
        "biomarkers": [],
    }

    result = cpg_checker.evaluate(data, Graph())

    assert result["history_verdict"] == cpg_checker.VERDICT_PARTIALLY_ASSESSED
    assert result["verdict"] == result["history_verdict"]
    assert result["last_scheme_verdict"] == cpg_checker.VERDICT_INSUFFICIENT
    assert result["last_scheme_index"] == 2


def test_last_scheme_can_be_compliant_while_history_is_insufficient(monkeypatch):
    monkeypatch.setattr(cpg_checker, "build_catalog", lambda graph: {})
    outcomes = [
        {"index": 1, "verdict": cpg_checker.VERDICT_INSUFFICIENT,
         "mnn": ["препарат A"], "start": "2024-01-01", "end": "2024-02-01",
         "condition": None, "reason": "Недостаточно данных"},
        {"index": 2, "verdict": cpg_checker.VERDICT_COMPLIANT,
         "mnn": ["препарат B"], "start": "2024-03-01", "end": "2024-04-01",
         "condition": "C1", "reason": "Соответствует"},
    ]
    monkeypatch.setattr(
        cpg_checker, "evaluate_single_scheme",
        lambda data, scheme, index, graph, **kwargs: outcomes[index - 1],
    )
    data = {
        "diagnosis": {"icd10": "C56"},
        "_meta": {"schemes": [{"start": "2024-01-01"}, {"start": "2024-03-01"}]},
        "biomarkers": [],
    }

    result = cpg_checker.evaluate(data, Graph())

    assert result["history_verdict"] == cpg_checker.VERDICT_PARTIALLY_ASSESSED
    assert result["last_scheme_verdict"] == cpg_checker.VERDICT_COMPLIANT
    assert result["last_scheme_index"] == 2


def test_non_compliant_history_keeps_highest_severity(monkeypatch):
    summary = {"non_compliant": 1, "insufficient_data": 1, "compliant": 1, "checked": 3}
    schemes = [
        {"verdict": cpg_checker.VERDICT_NON_COMPLIANT, "index": 1, "start": "2024-01-01", "reason": "Нарушение"},
        {"verdict": cpg_checker.VERDICT_INSUFFICIENT, "index": 2},
        {"verdict": cpg_checker.VERDICT_COMPLIANT, "index": 3},
    ]
    verdict, _ = cpg_checker._aggregate_verdict(schemes, summary)
    assert verdict == cpg_checker.VERDICT_NON_COMPLIANT


def test_history_with_only_insufficient_schemes_stays_insufficient():
    summary = {"non_compliant": 0, "insufficient_data": 2, "compliant": 0, "checked": 2}
    verdict, _ = cpg_checker._aggregate_verdict(
        [{"verdict": cpg_checker.VERDICT_INSUFFICIENT, "index": 1}], summary
    )
    assert verdict == cpg_checker.VERDICT_INSUFFICIENT
