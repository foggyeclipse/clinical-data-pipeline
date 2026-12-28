#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared constants and helpers for pipeline modules."""

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────


PFI_SENSITIVE_MIN_MONTHS = 6

RELAPSE_PLATINUM_SENSITIVE = "PlatinumSensitive"
RELAPSE_PLATINUM_RESISTANT = "PlatinumResistant"


# ─────────────────────────────────────────────────────────────────────────────
# Public functions
# ─────────────────────────────────────────────────────────────────────────────

def classify_relapse_by_pfi(pfi_months: int) -> str:
    """Classify relapse type from the platinum-free interval."""
    if pfi_months >= PFI_SENSITIVE_MIN_MONTHS:
        return RELAPSE_PLATINUM_SENSITIVE
    return RELAPSE_PLATINUM_RESISTANT
