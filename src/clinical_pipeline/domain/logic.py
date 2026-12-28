"""Safe three-valued logic for clinical verification results."""
from __future__ import annotations

from .enums import TruthStatus, OverallVerdict


def conjunction_status(statuses: list[TruthStatus]) -> TruthStatus:
    """Combine condition statuses using conservative three-valued conjunction."""
    if not statuses:
        return TruthStatus.NOT_EVALUATED
    if TruthStatus.FALSE in statuses:
        return TruthStatus.FALSE
    if TruthStatus.UNKNOWN in statuses:
        return TruthStatus.UNKNOWN
    if TruthStatus.NOT_EVALUATED in statuses:
        return TruthStatus.NOT_EVALUATED
    applicable = [s for s in statuses if s != TruthStatus.NOT_APPLICABLE]
    if not applicable:
        return TruthStatus.NOT_APPLICABLE
    return TruthStatus.TRUE if all(s == TruthStatus.TRUE for s in applicable) else TruthStatus.UNKNOWN


def overall_verdict(statuses: list[TruthStatus]) -> OverallVerdict:
    """Aggregate statuses without converting missing evidence into non-compliance."""
    if not statuses or all(s == TruthStatus.NOT_EVALUATED for s in statuses):
        return OverallVerdict.INSUFFICIENT_DATA
    if TruthStatus.FALSE in statuses:
        return OverallVerdict.NON_COMPLIANT
    if any(s in (TruthStatus.UNKNOWN, TruthStatus.NOT_EVALUATED) for s in statuses):
        return OverallVerdict.INSUFFICIENT_DATA
    applicable = [s for s in statuses if s != TruthStatus.NOT_APPLICABLE]
    if not applicable:
        return OverallVerdict.INSUFFICIENT_DATA
    if all(s == TruthStatus.TRUE for s in applicable):
        return OverallVerdict.COMPLIANT
    return OverallVerdict.INSUFFICIENT_DATA
