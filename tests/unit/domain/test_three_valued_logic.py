from clinical_pipeline.domain.enums import TruthStatus, OverallVerdict
from clinical_pipeline.domain.logic import conjunction_status, overall_verdict


def test_unknown_is_not_false():
    assert conjunction_status([TruthStatus.TRUE, TruthStatus.UNKNOWN]) == TruthStatus.UNKNOWN
    assert overall_verdict([TruthStatus.TRUE, TruthStatus.UNKNOWN]) == OverallVerdict.INSUFFICIENT_DATA


def test_explicit_false_is_non_compliant():
    assert overall_verdict([TruthStatus.TRUE, TruthStatus.FALSE]) == OverallVerdict.NON_COMPLIANT


def test_all_true_is_compliant():
    assert overall_verdict([TruthStatus.TRUE, TruthStatus.TRUE]) == OverallVerdict.COMPLIANT


def test_not_applicable_only_is_not_a_positive_verdict():
    assert overall_verdict([TruthStatus.NOT_APPLICABLE]) == OverallVerdict.INSUFFICIENT_DATA
