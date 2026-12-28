#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify aggregated patient data against the clinical ontology."""

from typing import Any

import json
import os
import re
import sys
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.plugins.sparql import prepareQuery

from .cpg_common import classify_relapse_by_pfi
from .cpg_evidence import resolve_maintenance_evidence


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

ONTOLOGY_FILENAME = "cpg-ontology-v8.0.ttl"
ONTOLOGY_ENV_VAR = "CPG_ONTOLOGY_PATH"

CPG_NS = "https://nsi.rosminzdrav.ru/ontology/cpg#"


VERDICT_COMPLIANT = "COMPLIANT"
VERDICT_NON_COMPLIANT = "NON_COMPLIANT"
VERDICT_INSUFFICIENT = "INSUFFICIENT_DATA"
VERDICT_PARTIALLY_ASSESSED = "PARTIALLY_ASSESSED"
VERDICT_NOT_APPLICABLE = "NOT_APPLICABLE"
VERDICT_SKIPPED = "SKIPPED"

VERDICT_LABEL = {
    VERDICT_COMPLIANT:      "СООТВЕТСТВУЕТ",
    VERDICT_NON_COMPLIANT:  "НЕ СООТВЕТСТВУЕТ",
    VERDICT_INSUFFICIENT:   "НЕДОСТАТОЧНО ДАННЫХ",
    VERDICT_PARTIALLY_ASSESSED: "ЧАСТИЧНО ОЦЕНЕНА",
    VERDICT_NOT_APPLICABLE: "НЕ ПРИМЕНИМО",
    VERDICT_SKIPPED:        "ПРОПУЩЕНО",
}


VERDICT_PRIORITY = (VERDICT_NON_COMPLIANT, VERDICT_INSUFFICIENT, VERDICT_COMPLIANT)


MATCH = "MATCH"
NO_MATCH = "NO_MATCH"
APPLICABILITY_UNKNOWN = "APPLICABILITY_UNKNOWN"


MISSING_LINE = "line_context"
MISSING_PFI = "relapse.platinumFreeInterval"
MISSING_RESPONSE = "response_to_last_platinum"
MISSING_RESPONSE_FIRST = "response_to_first_line"
MISSING_RELAPSE_TYPE = "relapse.type"
MISSING_MAINTENANCE = "maintenance_status"
MISSING_PLATINUM_HISTORY = "platinum_history.status"
MISSING_STAGE = "currentStage.code"
MISSING_HISTOLOGY = "histology.code"
MISSING_HISTOLOGY_MAPPING_REVIEW = "histology.mapping_review"
MISSING_GRADE = "histology.grade"
MISSING_BIOMARKERS = "biomarkers"
MISSING_PRIOR_PLATINUM_BEVACIZUMAB = "prior_platinum_with_bevacizumab"


RESPONSE_OBJECTIVE_TARGET = "ObjectiveResponse"
RESPONSE_OBJECTIVE = frozenset({"CompleteResponse", "PartialResponse"})


REGIMEN_TO_DRUGS = {
    "Regimen_Olaparib_maintenance": [
        {"олапариб"},
    ],
    "Regimen_Paclitaxel_Carboplatin": [
        {"паклитаксел", "карбоплатин"},
        {"паклитаксел", "цисплатин"},
        {"доцетаксел",  "цисплатин"},
    ],
    "Regimen_PlatinumCombo": [
        {"карбоплатин",  "паклитаксел"},
        {"карбоплатин",  "гемцитабин"},
        {"карбоплатин",  "доксорубицин"},
        {"цисплатин",    "иринотекан"},
        {"оксалиплатин", "гемцитабин"},
        {"оксалиплатин", "капецитабин"},
        {"оксалиплатин", "фторурацил"},
    ],
    "Regimen_NonPlatinumMono": [
        {"гемцитабин"},
        {"паклитаксел"},
        {"топотекан"},
        {"доксорубицин"},
        {"винорелбин"},
        {"этопозид"},
        {"пеметрексед"},
        {"циклофосфамид"},
        {"циклофосфамид", "метотрексат"},
    ],
    "Regimen_EndocrineMaintenance_OC": [
        {"летрозол"},
        {"анастрозол"},
        {"тамоксифен"},
    ],
}


CHEMO_REGIMENS = {
    "Regimen_Paclitaxel_Carboplatin",
    "Regimen_PlatinumCombo",
    "Regimen_NonPlatinumMono",
}


MONO_REGIMENS = {"Regimen_NonPlatinumMono"}

CYTOTOXIC_DRUGS = {
    "карбоплатин", "цисплатин", "оксалиплатин",
    "паклитаксел", "доцетаксел",
    "гемцитабин", "капецитабин", "фторурацил", "5-фу",
    "доксорубицин", "эпирубицин",
    "иринотекан", "топотекан",
    "винорелбин", "этопозид", "пеметрексед",
    "метотрексат", "циклофосфамид", "митомицин",
}


MAINTENANCE_DRUGS = {"олапариб", "бевацизумаб"}

LINE_URI_TO_NUMBERS = {
    "FirstLine":           {1},
    "FirstLineSupportive": {1},
    "SecondLine":          {2},
    "ThirdLine":           {3},
    "SubsequentLines":     {2, 3, 4, 5, 6},
    "RelapseTherapy":      {2, 3, 4, 5, 6},
    "MaintenanceLine":     {1, 2, 3, 4, 5, 6},
    "AdjuvantLine":        {1},
    "NeoadjuvantLine":     {1},
}

BIOMARKER_STATUS_MAP = {
    "BiomarkerMutated":  "Mutated",
    "BiomarkerWildType": "WildType",
    "BiomarkerPositive": "Positive",
    "BiomarkerNegative": "Negative",
    
    "BiomarkerPerformedPositive":  "Mutated",
    "BiomarkerPerformedNegative":  "WildType",
    "BiomarkerPerformedNoResult":  "Unknown",
    "BiomarkerNotPerformed":       "Unknown",
    "BiomarkerUnknownIfPerformed": "Unknown",
}

RELAPSE_TYPE_MAP = {
    "PlatinumSensitiveRelapse":  "PlatinumSensitive",
    "PlatinumResistantRelapse":  "PlatinumResistant",
    "PlatinumRefractoryRelapse": "PlatinumRefractory",
}

SPARQL_FIND_ALL_REGIMEN_CONDITIONS = """
PREFIX cpg:  <https://nsi.rosminzdrav.ru/ontology/cpg#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?condition ?conditionLabel ?regimen ?regimenLabel WHERE {
  ?condition a cpg:ClinicalCondition ;
             cpg:requiresTreatmentRegimen ?regimen ;
             rdfs:label ?conditionLabel .
  ?regimen rdfs:label ?regimenLabel .
}
"""

SPARQL_FIND_CONTRAINDICATIONS = """
PREFIX cpg:  <https://nsi.rosminzdrav.ru/ontology/cpg#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?condition ?conditionLabel WHERE {
  ?condition a cpg:ContraindicationCondition ;
             rdfs:label ?conditionLabel .
}
"""


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

def _local_name(uri) -> str:
    """Return the local part of a URI."""
    return str(uri).split("#")[-1]


def _chemo_only(mnn_set: set) -> set:
    """Return chemotherapy components, excluding targeted and biological agents."""
    return {m for m in mnn_set if m in CYTOTOXIC_DRUGS}


def _uris(g: Graph, subject_uri: str, property_name: str) -> list[str]:
    """Return local names of all objects for a cpg property."""
    s = URIRef(subject_uri)
    p = URIRef(CPG_NS + property_name)
    return [_local_name(o) for o in g.objects(s, p)]


def _one_uri(g: Graph, subject_uri: str, property_name: str) -> str | None:
    """Return the first property object local name, if present."""
    vals = _uris(g, subject_uri, property_name)
    return vals[0] if vals else None


def _one_str(g: Graph, subject_uri: str, property_name: str) -> str | None:
    """Return the first property literal as a string, if present."""
    s = URIRef(subject_uri)
    p = URIRef(CPG_NS + property_name)
    for o in g.objects(s, p):
        return str(o)
    return None


def _one_int(g: Graph, subject_uri: str, property_name: str) -> int | None:
    """Return the first property value that can be converted to an integer."""
    s = URIRef(subject_uri)
    p = URIRef(CPG_NS + property_name)
    for o in g.objects(s, p):
        try:
            return int(o)
        except (ValueError, TypeError):
            continue
    return None


def _one_bool(g: Graph, subject_uri: str, property_name: str) -> bool | None:
    """Read an xsd:boolean value, or return None when absent."""
    s = URIRef(subject_uri)
    p = URIRef(CPG_NS + property_name)
    for o in g.objects(s, p):
        return str(o).strip().lower() in ("true", "1")
    return None


def _normalize_stage(s) -> str | None:
    """Stage_OC_IIIC → 'IIIC'; Stage_OC_III_unspecified → 'III'."""
    if not s:
        return None
    s = str(s).split("#")[-1]
    if s.startswith("Stage_OC_"):
        s = s[len("Stage_OC_"):]
    if s.endswith("_unspecified"):
        s = s[:-len("_unspecified")]
    return s


def _stage_rank(stage_str) -> int | None:
    """Map a clinical stage to its coarse ordinal rank."""
    if not stage_str:
        return None
    s = str(stage_str).upper()
    for prefix, rank in (("IV", 4), ("III", 3), ("II", 2), ("I", 1)):
        if s.startswith(prefix):
            return rank
    return None


def _stage_at_least(patient_stage, min_stage) -> bool | None:
    """Check whether the patient stage meets the minimum stage."""
    p = _stage_rank(_normalize_stage(patient_stage))
    m = _stage_rank(_normalize_stage(min_stage))
    if p is None or m is None:
        return None
    return p >= m


def _stage_at_most(patient_stage, max_stage) -> bool | None:
    """Check whether the patient stage does not exceed the maximum stage."""
    p = _stage_rank(_normalize_stage(patient_stage))
    m = _stage_rank(_normalize_stage(max_stage))
    if p is None or m is None:
        return None
    return p <= m


def _grade_matches(g: Graph | None, patient_grade: str, target_grade: str) -> bool:
    """Check the patient grade against the target grade hierarchy."""
    if not patient_grade or not target_grade:
        return False
    if patient_grade == target_grade:
        return True
    if g is None:
        return patient_grade == "G3" and target_grade == "HighGrade"

    target_uri = URIRef(CPG_NS + target_grade)
    implies = URIRef(CPG_NS + "impliesGradeLevel")

    visited = set()
    queue = [URIRef(CPG_NS + patient_grade)]
    while queue:
        current = queue.pop(0)
        if current in visited:
            continue
        visited.add(current)
        if current == target_uri:
            return True
        for nxt in g.objects(current, implies):
            if nxt not in visited:
                queue.append(nxt)
    return False


def _response_satisfies(response: str, target: str) -> bool:
    """Check whether the observed treatment response meets the requirement."""
    if target == RESPONSE_OBJECTIVE_TARGET and response in RESPONSE_OBJECTIVE:
        return True
    return response == target


def _is_maintenance_scheme(scheme: dict, prev_scheme: dict | None) -> bool | None:
    """Resolve maintenance from explicit, traceable phase evidence only.

    Temporal adjacency to platinum and the drug identity alone do not prove
    maintenance intent. Controlled source phase fields may be normalized.
    """
    mnn = {str(m).lower() for m in scheme.get("mnn", [])}
    evidence = resolve_maintenance_evidence(
        scheme, bool(mnn & MAINTENANCE_DRUGS)
    )
    return evidence["value"]


def _line_matches(required_line_uri: str, scheme_lines: list) -> bool | None:
    """Match the required treatment line against the scheme lines."""
    
    
    
    
    if not required_line_uri:
        return True
    required_nums = LINE_URI_TO_NUMBERS.get(required_line_uri)
    if required_nums is None:
        return None
    # ``line`` is a candidate set, not a set of simultaneously confirmed
    # treatment lines. More than one value means that line assignment is
    # ambiguous; an intersection must not turn that ambiguity into a match.
    if len(scheme_lines) != 1:
        return None
    try:
        observed_line = int(scheme_lines[0])
    except (TypeError, ValueError):
        return None
    return observed_line in required_nums


def _effective_set(regimen_uri: str, given_mnn_set: set) -> set:
    """Return the scheme components used for regimen matching."""
    if regimen_uri in CHEMO_REGIMENS:
        return _chemo_only(given_mnn_set)
    return given_mnn_set


def _regimen_subset_matches(regimen_uri: str, given_mnn_set: set) -> bool:
    """Check whether the scheme covers an allowed regimen combination."""
    alternatives = REGIMEN_TO_DRUGS.get(regimen_uri)
    if not alternatives:
        return False
    target = _effective_set(regimen_uri, given_mnn_set)
    if not target:
        return False
    if regimen_uri in MONO_REGIMENS:
        return any(alt == target for alt in alternatives)
    return any(alt.issubset(target) for alt in alternatives)


def _regimen_overlaps(regimen_uri: str, given_mnn_set: set) -> bool:
    """Check whether the scheme overlaps an allowed regimen combination."""
    alternatives = REGIMEN_TO_DRUGS.get(regimen_uri)
    if not alternatives:
        return False
    target = _effective_set(regimen_uri, given_mnn_set)
    if not target:
        return False
    return any(alt & target for alt in alternatives)


def _gene_matches(patient_gene: str, target_genes: list[str]) -> bool:
    """Match an explicitly named biomarker; do not expand group labels."""
    gene = str(patient_gene or "").strip().upper()
    if not gene:
        return False
    normalized_targets = {str(t or "").strip().upper() for t in target_genes}
    return gene in normalized_targets


def _biomarker_matches_requirement(patient_gene: str,
                                   target_genes: list[str]) -> bool:
    """Apply the source-adapted combined BRCA interpretation only to BRCA1/2 rules."""
    normalized_targets = {str(t or "").strip().upper() for t in target_genes}
    if (str(patient_gene or "").strip().upper() == "BRCA"
            and {"BRCA1", "BRCA2"}.issubset(normalized_targets)):
        return True
    return _gene_matches(patient_gene, target_genes)


def _priority_condition(cond_item: tuple, g: Graph, data: dict,
                        scheme_line: list) -> tuple:
    """Build a sort key for conditions with missing evidence."""
    cond_req = get_condition_requirements(g, cond_item[0]["uri"])
    score = 0

    if cond_req.get("biomarkers"):
        target_genes = cond_req["biomarkers"]
        target_status = BIOMARKER_STATUS_MAP.get(
            str(cond_req.get("biomarker_status") or ""))
        for b in data.get("biomarkers", []):
            if _biomarker_matches_requirement(b.get("gene"), target_genes):
                if target_status and b.get("status") == target_status:
                    score += 10
                    break

    if cond_req.get("applies_to_line") and scheme_line:
        if _line_matches(cond_req["applies_to_line"], scheme_line) is True:
            score += 5

    return (-score, len(cond_item[1]))


def _resolve_ontology_path(path: str | None) -> Path:
    """Resolve the ontology file path."""
    candidates = []
    if path:
        candidates.append(Path(path))
    if os.environ.get(ONTOLOGY_ENV_VAR):
        candidates.append(Path(os.environ[ONTOLOGY_ENV_VAR]))
    project_root = Path(__file__).resolve().parents[1]
    candidates += [
        project_root / "ontology" / ONTOLOGY_FILENAME,
        Path(ONTOLOGY_FILENAME),
        Path(__file__).resolve().parent / ONTOLOGY_FILENAME,
        Path("Материалы") / ONTOLOGY_FILENAME,
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        f"Ontology file {ONTOLOGY_FILENAME} not found; checked: "
        + ", ".join(str(c) for c in candidates)
    )


# ─────────────────────────────────────────────────────────────────────────────
# Public ontology functions
# ─────────────────────────────────────────────────────────────────────────────

def load_ontology(path: str | None = None) -> Graph:
    """Load the clinical guideline ontology into an RDFLib graph."""
    g = Graph()
    g.parse(str(_resolve_ontology_path(path)), format="turtle")
    return g


def find_all_regimen_conditions(g: Graph) -> list[dict]:
    """Query all guideline conditions that require a specific treatment scheme."""
    q = prepareQuery(SPARQL_FIND_ALL_REGIMEN_CONDITIONS)
    query_rows: Any = g.query(q)
    return [
        {
            "uri":           str(row.condition),
            "id":            _local_name(row.condition),
            "label":         str(row.conditionLabel),
            "regimen":       _local_name(row.regimen),
            "regimen_label": str(row.regimenLabel),
        }
        for row in query_rows
    ]


def find_contraindications(g: Graph) -> list[dict]:
    """Query all guideline contraindications."""
    q = prepareQuery(SPARQL_FIND_CONTRAINDICATIONS)
    query_rows: Any = g.query(q)
    return [
        {
            "uri":   str(row.condition),
            "id":    _local_name(row.condition),
            "label": str(row.conditionLabel),
        }
        for row in query_rows
    ]


def get_condition_requirements(g: Graph, condition_uri: str) -> dict:
    """Extract requirements for a positive condition."""
    return {
        "biomarkers":       _uris(g, condition_uri, "requiresBiomarker"),
        "biomarker_status": _one_uri(g, condition_uri, "requiresBiomarkerStatus"),
        "requires_hrd_positive": _one_bool(
            g, condition_uri, "requiresHRDPositive"),
        "requires_prior_platinum_with_bevacizumab": _one_bool(
            g, condition_uri, "requiresPriorPlatinumWithBevacizumab"),
        "histology":        _uris(g, condition_uri, "requiresHistology"),
        "histology_mappings": _uris(g, condition_uri, "allowsHistologyMapping"),
        "tumor_grade":      _one_uri(g, condition_uri, "requiresTumorGrade"),
        "response":         _one_uri(g, condition_uri, "requiresResponseToLastPlatinumTherapy"),
        "response_first":   _one_uri(g, condition_uri, "requiresResponseToFirstLineTherapy"),
        "relapse_type":     _one_uri(g, condition_uri, "hasRelapseType"),
        "min_pfi":          _one_int(g, condition_uri, "requiresMinPlatinumFreeIntervalMonths"),
        "strictly_more_than_pfi": _one_int(
            g, condition_uri, "requiresStrictlyMoreThanPlatinumFreeIntervalMonths"),
        "max_pfi":          _one_int(g, condition_uri, "hasMaximumPlatinumFreeIntervalMonths"),
        "min_stage":        _one_uri(g, condition_uri, "requiresMinStage"),
        "applies_to_line":  _one_uri(g, condition_uri, "appliesToLine"),
        "icd10":            _one_str(g, condition_uri, "appliesToICD10"),
        "is_maintenance_condition": _one_bool(
            g, condition_uri, "isMaintenanceCondition"),
        "guideline_reference": _one_str(g, condition_uri, "hasGuidelineReference"),
        "requires_text":       _one_str(g, condition_uri, "requiresText"),
    }


def get_contraindication_requirements(g: Graph, condition_uri: str) -> dict:
    """Extract requirements for a contraindication."""
    return {
        "contraindicated_regimen":       _one_uri(g, condition_uri, "contraindicatesRegimen"),
        "contraindicated_regimen_class": _one_uri(g, condition_uri, "contraindicatesRegimenClass"),
        "relapse_types":                 _uris(g, condition_uri, "hasRelapseType"),
        "max_pfi":                       _one_int(g, condition_uri, "hasMaximumPlatinumFreeIntervalMonths"),
        "max_stage":                     _one_uri(g, condition_uri, "hasMaximumStage"),
        "min_stage":                     _one_uri(g, condition_uri, "requiresMinStage"),  
        "max_cycles":                    _one_int(g, condition_uri, "hasMaximumTherapyCycles"),
        "requires_no_platinum_in_history": _one_bool(
            g, condition_uri, "requiresNoPlatinumInHistory"),
        "applies_to_line":               _one_uri(g, condition_uri, "appliesToLine"),
        "checks_line":                   _one_bool(g, condition_uri, "checksLine"),  
        "icd10":                         _one_str(g, condition_uri, "appliesToICD10"),
        "excludes_maintenance_therapy": _one_bool(
            g, condition_uri, "excludesMaintenanceTherapy"),
        "guideline_reference":          _one_str(g, condition_uri, "hasGuidelineReference"),
        "requires_text":                _one_str(g, condition_uri, "requiresText"),
    }


def build_catalog(g: Graph) -> dict:
    """Build the condition and contraindication catalog from the ontology."""
    conditions = []
    for cond in find_all_regimen_conditions(g):
        req = get_condition_requirements(g, cond["uri"])
        req["regimen"] = cond["regimen"]
        conditions.append((cond, req))
    contraindications = [
        (contra, get_contraindication_requirements(g, contra["uri"]))
        for contra in find_contraindications(g)
    ]
    return {"conditions": conditions, "contraindications": contraindications}


# ─────────────────────────────────────────────────────────────────────────────
# Public matching functions
# ─────────────────────────────────────────────────────────────────────────────

def match_requirements(requirements: dict[str, Any], data: dict[str, Any],
                       scheme_line: list[Any] | None = None,
                       given_mnn_set: set[Any] | None = None,
                       g: Graph | None = None) -> tuple[str, list[str]]:
    """Evaluate a positive clinical guideline condition."""
    missing = []
    scheme_line = scheme_line or []
    given_mnn_set = given_mnn_set or set()
    relapse = data.get("relapse") or {}

    
    if requirements.get("icd10"):
        patient_icd = (data.get("diagnosis") or {}).get("icd10", "")
        if not patient_icd.startswith(requirements["icd10"]):
            return NO_MATCH, []

    
    # First resolve hard scope gates (diagnosis, regimen, line). Only then
    # evaluate whether a maintenance-specific condition can apply.
    if requirements.get("regimen"):
        if not _regimen_subset_matches(requirements["regimen"], given_mnn_set):
            return NO_MATCH, []

    if requirements["applies_to_line"]:
        lm = _line_matches(requirements["applies_to_line"], scheme_line)
        if lm is None:
            return APPLICABILITY_UNKNOWN, [MISSING_LINE]
        elif lm is False:
            return NO_MATCH, []

    if requirements.get("is_maintenance_condition"):
        maintenance_status = data.get(
            "_maintenance_status", data.get("_is_maintenance")
        )
        if maintenance_status is False:
            return NO_MATCH, []
        if maintenance_status is not True:
            return APPLICABILITY_UNKNOWN, sorted(set(missing + [MISSING_MAINTENANCE]))

    
    if requirements["biomarkers"]:
        biomarkers = data.get("biomarkers", [])
        target_genes = requirements["biomarkers"]

        
        relevant_biomarkers = [
            b for b in biomarkers
            if _biomarker_matches_requirement(b.get("gene"), target_genes)
        ]

        if not relevant_biomarkers:
            
            bm_meta = data.get("_biomarkers_meta") or {}
            state = bm_meta.get("brca_state")
            if state == "PerformedNoResult":
                missing.append("biomarkers (тест заказан, результат не получен)")
            elif state == "NoRecord":
                missing.append("biomarkers (нет записи о BRCA-тесте)")
            else:
                missing.append(MISSING_BIOMARKERS)
        else:
            target_status = BIOMARKER_STATUS_MAP.get(
                requirements["biomarker_status"])
            is_brca_pair_rule = {"BRCA1", "BRCA2"}.issubset(
                {str(gene).strip().upper() for gene in target_genes}
            )
            combined_brca_statuses = {
                b.get("status") for b in relevant_biomarkers
                if str(b.get("gene") or "").strip().upper() == "BRCA"
            } if is_brca_pair_rule else set()
            if target_status == "WildType":
                if "Mutated" in combined_brca_statuses:
                    return NO_MATCH, []
                if combined_brca_statuses == {"WildType"}:
                    missing_genes = []
                else:
                    missing_genes = []
                    # A general BRCA WT result is interpreted at the BRCA1/2
                    # group level only when the rule itself names both genes.
                    for gene in target_genes:
                        gene_records = [
                            b for b in biomarkers
                            if _gene_matches(b.get("gene"), [gene])
                        ]
                        if any(b.get("status") == "Mutated" for b in gene_records):
                            return NO_MATCH, []
                        if not any(b.get("status") == "WildType" for b in gene_records):
                            missing_genes.append(gene)
                if missing_genes:
                    missing.append(
                        "biomarkers (не подтверждён WildType для "
                        + "/".join(missing_genes) + ")"
                    )
            elif target_status == "Mutated":
                # For a combined BRCA1/BRCA2 requirement, a confirmed mutation
                # in either gene is sufficient. However, a negative result in one gene
                # does not rule out a mutation in the other gene
                # when its result is unknown or unavailable.
                if any(b.get("status") == "Mutated" for b in relevant_biomarkers):
                    pass
                elif combined_brca_statuses == {"WildType"}:
                    return NO_MATCH, []
                else:
                    unresolved_genes = []
                    for gene in target_genes:
                        gene_records = [
                            b for b in biomarkers
                            if _gene_matches(b.get("gene"), [gene])
                        ]
                        if not gene_records or not any(
                            b.get("status") == "WildType" for b in gene_records
                        ):
                            unresolved_genes.append(gene)
                    if unresolved_genes:
                        missing.append(
                            "biomarkers (не установлен статус мутации для "
                            + "/".join(unresolved_genes) + ")"
                        )
                    else:
                        return NO_MATCH, []
            else:
                found = any(
                    target_status and b.get("status") == target_status
                    for b in relevant_biomarkers
                )
                if not found:
                    return NO_MATCH, []

    if requirements.get("requires_prior_platinum_with_bevacizumab"):
        current_start = str(data.get("_current_scheme_start") or "")
        prior_schemes = (data.get("_meta") or {}).get("schemes", [])
        has_prior_combo = False
        for prior in prior_schemes:
            prior_start = str(prior.get("start") or "")
            prior_lines = prior.get("line") or prior.get("lines") or []
            try:
                first_line = 1 in {int(x) for x in prior_lines}
            except (TypeError, ValueError):
                first_line = False
            drugs = {str(x).strip().casefold() for x in (prior.get("mnn") or [])}
            has_bevacizumab = any("бевацизумаб" in x or "bevacizumab" in x for x in drugs)
            if (prior.get("has_platinum") is True and first_line and has_bevacizumab
                    and prior_start and current_start and prior_start < current_start):
                has_prior_combo = True
                break
        if not has_prior_combo:
            missing.append(MISSING_PRIOR_PLATINUM_BEVACIZUMAB)

    
    if requirements.get("requires_hrd_positive"):
        hrd_marker = next(
            (b for b in data.get("biomarkers", [])
             if str(b.get("gene", "")).upper() == "HRD"),
            None,
        )
        if not hrd_marker:
            if "HRD" not in missing:
                missing.append("HRD")
        elif hrd_marker.get("status") in {"WildType", "Negative"}:
            return NO_MATCH, []
        elif hrd_marker.get("status") not in {"Mutated", "Positive"}:
            # An uninterpretable or unavailable HRD result is not equivalent to
            # a confirmed HRD-negative status.
            missing.append("HRD (результат не интерпретирован)")

    
    if requirements.get("histology_mappings"):
        
        
        raw_code = (data.get("histology") or {}).get("code")
        code_match = re.fullmatch(r"\s*(\d{4})\s*/\s*([0-6])\s*", str(raw_code or ""))
        if not raw_code or not code_match:
            missing.append(MISSING_HISTOLOGY if not raw_code else MISSING_HISTOLOGY_MAPPING_REVIEW)
        elif g is None:
            
            missing.append(MISSING_HISTOLOGY_MAPPING_REVIEW)
        else:
            code = f"{code_match.group(1)}/{code_match.group(2)}"
            allowed_uris = {
                URIRef(CPG_NS + name) for name in requirements["histology_mappings"]
            }
            code_pred = URIRef(CPG_NS + "hasICDOCodeValue")
            status_pred = URIRef(CPG_NS + "hasMappingStatus")
            topo_pred = URIRef(CPG_NS + "hasApplicableTopography")
            approved_statuses = {
                URIRef(CPG_NS + "Status_GuidelineDefined"),
                URIRef(CPG_NS + "Status_ExpertApproved"),
            }
            diagnosis_icd = re.sub(r"[^A-Z0-9]", "", str((data.get("diagnosis") or {}).get("icd10") or "").upper())
            expected_topography = (
                "Topography_Ovary" if diagnosis_icd.startswith("C56") else
                "Topography_Peritoneum" if diagnosis_icd.startswith("C48") else
                "Topography_FallopianTube" if diagnosis_icd.startswith("C570") else
                "Topography_Breast" if diagnosis_icd.startswith("C50") else
                "Topography_Colorectal" if diagnosis_icd.startswith(("C18", "C19", "C20")) else
                None
            )

            allowed_codes = set()
            for mapping_uri in allowed_uris:
                mapping_code = next(g.objects(mapping_uri, code_pred), None)
                mapping_status = next(g.objects(mapping_uri, status_pred), None)
                mapping_topography = next(g.objects(mapping_uri, topo_pred), None)
                if (mapping_code is not None
                        and str(mapping_status) in {str(x) for x in approved_statuses}
                        and (expected_topography is None or mapping_topography is None
                             or _local_name(mapping_topography) == expected_topography)):
                    allowed_codes.add(str(mapping_code))

            all_code_mappings = list(g.subjects(code_pred, Literal(code)))
            context_mappings = []
            for mapping_uri in all_code_mappings:
                mapping_topography = next(g.objects(mapping_uri, topo_pred), None)
                if (expected_topography is None or mapping_topography is None
                        or _local_name(mapping_topography) == expected_topography):
                    context_mappings.append(mapping_uri)

            if code in allowed_codes:
                pass
            elif not context_mappings:
                missing.append(MISSING_HISTOLOGY_MAPPING_REVIEW)
            else:
                statuses = {
                    _local_name(status)
                    for mapping_uri in context_mappings
                    for status in g.objects(mapping_uri, status_pred)
                }
                
                
                if not statuses & {"Status_GuidelineDefined", "Status_ExpertApproved"}:
                    missing.append(MISSING_HISTOLOGY_MAPPING_REVIEW)
                else:
                    return NO_MATCH, []
    elif requirements["histology"]:
        
        code = (data.get("histology") or {}).get("code")
        if not code:
            missing.append(MISSING_HISTOLOGY)
        else:
            code_norm = code.replace("/", "_")
            if not any(code_norm in t for t in requirements["histology"]):
                return NO_MATCH, []

    
    if requirements["tumor_grade"]:
        grade = (data.get("histology") or {}).get("grade")
        if not grade:
            missing.append(MISSING_GRADE)
        elif not _grade_matches(g, grade, requirements["tumor_grade"]):
            return NO_MATCH, []

    
    if requirements["response"]:
        response = data.get("response_to_last_platinum")
        if not response:
            missing.append(MISSING_RESPONSE)
        elif not _response_satisfies(response, requirements["response"]):
            return NO_MATCH, []

    
    if requirements["response_first"]:
        response_first = data.get("response_to_first_line")
        if not response_first:
            missing.append(MISSING_RESPONSE_FIRST)
        elif not _response_satisfies(response_first, requirements["response_first"]):
            return NO_MATCH, []

    
    if requirements["relapse_type"]:
        relapse_type = relapse.get("type")
        if not relapse_type:
            missing.append(MISSING_RELAPSE_TYPE)
        else:
            target = RELAPSE_TYPE_MAP.get(requirements["relapse_type"])
            if target and relapse_type != target:
                return NO_MATCH, []

    
    if requirements["min_pfi"] is not None:
        pfi = relapse.get("platinumFreeInterval")
        if pfi is None:
            missing.append(MISSING_PFI)
        elif pfi < requirements["min_pfi"]:
            return NO_MATCH, []

    if requirements.get("strictly_more_than_pfi") is not None:
        pfi = relapse.get("platinumFreeInterval")
        if pfi is None:
            if MISSING_PFI not in missing:
                missing.append(MISSING_PFI)
        elif pfi <= requirements["strictly_more_than_pfi"]:
            return NO_MATCH, []

    
    if requirements.get("max_pfi") is not None:
        pfi = relapse.get("platinumFreeInterval")
        if pfi is None:
            if MISSING_PFI not in missing:
                missing.append(MISSING_PFI)
        elif pfi > requirements["max_pfi"]:
            return NO_MATCH, []

    
    if requirements["min_stage"]:
        stage = (data.get("currentStage") or {}).get("code")
        at_least = _stage_at_least(stage, requirements["min_stage"])
        if at_least is None:
            missing.append(MISSING_STAGE)
        elif not at_least:
            return NO_MATCH, []

    return MATCH, missing


def match_contraindication(req: dict[str, Any], data: dict[str, Any],
                           given_mnn_set: set[Any] | None = None,
                           scheme: dict[str, Any] | None = None,
                           is_maintenance: bool | None = False,
                           prior_platinum_status: str = "UNKNOWN",
                           has_prior_platinum: bool | None = None
                           ) -> tuple[bool, str | None, list[str]]:
    """Evaluate a contraindication using conjunction of its requirements."""
    given_mnn_set = given_mnn_set or set()
    scheme = scheme or {}
    relapse = data.get("relapse") or {}
    missing = []

    # Resolve rule applicability to diagnosis and drug first.
    # Missing maintenance evidence must not block a scheme to which
    # the contraindication does not apply.
    if req.get("icd10"):
        patient_icd = (data.get("diagnosis") or {}).get("icd10", "")
        if not patient_icd.startswith(req["icd10"]):
            return False, None, []

    regimen_uri = req.get("contraindicated_regimen")
    if regimen_uri and not _regimen_subset_matches(regimen_uri, given_mnn_set):
        return False, None, []

    checked = []

    
    
    
    
    
    if req.get("checks_line") and req.get("applies_to_line"):
        lm = _line_matches(req["applies_to_line"], scheme.get("line", []))
        if lm is None:
            return False, None, [MISSING_LINE]
        if lm is False:
            return False, None, []
        checked.append("line")

    # Maintenance est évalué seulement après confirmation de la portée du
    # diagnostic, du régime et, le cas échéant, de la ligne.
    if req.get("excludes_maintenance_therapy"):
        if is_maintenance is True:
            return False, None, []
        if is_maintenance is None:
            # This contraindication explicitly excludes maintenance therapy.
            # Until maintenance status is known, PFI/relapse criteria are not
            # yet applicable and must not be reported as missing evidence.
            return False, None, [MISSING_MAINTENANCE]

    
    if req.get("max_cycles"):
        if not _chemo_only(given_mnn_set):
            return False, None, []
        cycles = scheme.get("cycles_count", 0)
        if cycles <= req["max_cycles"]:
            return False, None, []
        return True, (f"схема ХТ длительностью {cycles} циклов "
                      f"(максимум {req['max_cycles']} курсов по КР-547)"), []

    
    
    
    
    if req.get("requires_no_platinum_in_history"):
        regimen_uri = req.get("contraindicated_regimen")
        if not regimen_uri or not _regimen_subset_matches(regimen_uri, given_mnn_set):
            return False, None, []
        if has_prior_platinum is True:
            prior_platinum_status = "PRESENT"
        elif has_prior_platinum is False and prior_platinum_status == "UNKNOWN":
            # A legacy default value is not evidence of absence.
            prior_platinum_status = "UNKNOWN"
        if prior_platinum_status == "PRESENT":
            return False, None, []
        if prior_platinum_status != "ABSENT":
            missing.append(MISSING_PLATINUM_HISTORY)
            return False, None, missing
        drug_names = set()
        for alt in REGIMEN_TO_DRUGS.get(regimen_uri, []):
            drug_names.update(alt)
        drug_label = ", ".join(sorted(drug_names)) or regimen_uri
        return True, (f"назначен {drug_label} без предшествующей "
                      f"платиносодержащей ХТ (КР-547, разд. 3.4, стр. 38)"), []

    
    
    
    if req.get("min_stage"):
        stage = (data.get("currentStage") or {}).get("code")
        at_least = _stage_at_least(stage, req["min_stage"])
        if at_least is not True:
            return False, None, []
        checked.append("min_stage")

    
    if req["max_pfi"] is not None:
        pfi = relapse.get("platinumFreeInterval")
        if pfi is None:
            missing.append(MISSING_PFI)
        elif pfi >= req["max_pfi"]:
            return False, None, []
        else:
            checked.append("pfi")

    if req["relapse_types"]:
        relapse_type = relapse.get("type")
        if not relapse_type:
            if MISSING_RELAPSE_TYPE not in missing:
                missing.append(MISSING_RELAPSE_TYPE)
        else:
            target_relapse = {RELAPSE_TYPE_MAP.get(rt) for rt in req["relapse_types"]}
            target_relapse.discard(None)
            if relapse_type not in target_relapse:
                return False, None, []
            checked.append("relapse_type")

    if req.get("max_stage"):
        stage = (data.get("currentStage") or {}).get("code")
        if _stage_at_most(stage, req["max_stage"]) is not True:
            return False, None, []
        checked.append("max_stage")

    if not checked and not missing:
        return False, None, []

    regimen_uri = req["contraindicated_regimen"]
    if not regimen_uri:
        return False, None, []
    if not _regimen_subset_matches(regimen_uri, given_mnn_set):
        return False, None, []
    if missing:
        return False, None, missing

    alternatives = REGIMEN_TO_DRUGS.get(regimen_uri, [])
    if alternatives:
        drug_names = set()
        for alt in alternatives:
            drug_names.update(alt)
        drug_name = ", ".join(sorted(drug_names))
    else:
        drug_name = regimen_uri

    parts = []
    if "line" in checked:
        line_vals = ", ".join(str(x) for x in (scheme.get("line") or []))
        parts.append(f"линия = {line_vals}")
    if "min_stage" in checked:
        stage = (data.get("currentStage") or {}).get("code")
        parts.append(f"стадия = {stage} (показано с {req['min_stage']})")
    if "pfi" in checked:
        parts.append(f"PFI = {relapse.get('platinumFreeInterval')} мес. "
                     f"(требуется ≥ {req['max_pfi']} мес.)")
    if "relapse_type" in checked:
        parts.append(f"тип рецидива = {relapse.get('type')}")
    if "max_stage" in checked:
        stage = (data.get("currentStage") or {}).get("code")
        parts.append(f"стадия = {stage} (олапариб показан только при III–IV)")

    return True, f"назначен {drug_name} при " + ", ".join(parts), []


# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────

def _ontology_maintenance_for_scheme(g: Graph, given_mnn_set: set) -> bool | None:
    """Return maintenance semantics declared for the matched ontology regimen."""
    values = set()
    for regimen_uri, alternatives in REGIMEN_TO_DRUGS.items():
        if any(alt.issubset(given_mnn_set) for alt in alternatives):
            value = _one_bool(g, CPG_NS + regimen_uri, "isMaintenanceTherapy")
            if value is not None:
                values.add(value)
    return next(iter(values)) if len(values) == 1 else None


def evaluate_single_scheme(data: dict, scheme: dict, index: int, g: Graph,
                           is_last: bool = False,
                           prev_scheme: dict | None = None,
                           catalog: dict | None = None) -> dict:
    """Evaluate one treatment scheme, checking contraindications before conditions."""
    if catalog is None:
        catalog = build_catalog(g)

    given_mnn_list = scheme.get("mnn", [])
    given_mnn_set = {m.lower() for m in given_mnn_list}
    given_str = ", ".join(given_mnn_list)
    scheme_line = scheme.get("line", [])

    ontology_maintenance = _ontology_maintenance_for_scheme(g, given_mnn_set)
    maintenance_evidence = resolve_maintenance_evidence(
        scheme,
        bool({str(m).lower() for m in given_mnn_list} & MAINTENANCE_DRUGS),
        ontology_maintenance=ontology_maintenance,
    )
    is_maintenance = maintenance_evidence["value"]

    
    
    
    
    
    all_schemes = (data.get("_meta") or {}).get("schemes", [])
    current_start = scheme.get("start")
    has_prior_platinum = any(
        s.get("has_platinum") is True
        and s.get("start")
        and current_start
        and s["start"] < current_start
        for s in all_schemes
    )
    if has_prior_platinum:
        prior_platinum_status = "PRESENT"
    else:
        history_status = ((data.get("_meta") or {}).get("platinum_history") or {}).get("status")
        prior_platinum_status = "ABSENT" if history_status == "ABSENT" else "UNKNOWN"

    base = {
        "index":         index,
        "sh":            scheme.get("sh", []),
        "mnn":           given_mnn_list,
        "start":         scheme.get("start"),
        "end":           scheme.get("end"),
        "pfi_at_scheme": scheme.get("pfi_at_scheme"),
        "pfi_basis": scheme.get("pfi_at_scheme_basis"),
        "cycles_count":  scheme.get("cycles_count", 0),
        "grouping_evidence": scheme.get("grouping_evidence", {}),
        "line":          scheme_line,
        "line_confidence": ("explicit" if len(scheme_line) == 1 else
                            "unknown" if not scheme_line else
                            "ambiguous"),
        "is_maintenance": is_maintenance,
        "maintenance_evidence": maintenance_evidence,
        "has_prior_platinum": has_prior_platinum,
        "prior_platinum_status": prior_platinum_status,
        "all_checks":     [],
        "missing_fields": [],
    }

    if not given_mnn_set:
        base.update({
            "verdict":   VERDICT_SKIPPED,
            "condition": None,
            "reason":    "Схема без лекарственных препаратов",
        })
        return base

    pfi_at = scheme.get("pfi_at_scheme")
    relapse_type_at = classify_relapse_by_pfi(pfi_at) if pfi_at is not None else None

    overall = data.get("relapse") or {}

    
    scheme_data_hist = {
        **data,
        "relapse": {"type": relapse_type_at, "platinumFreeInterval": pfi_at},
        "currentTreatment": {"name": given_str},
        "_is_maintenance": is_maintenance,
        "_maintenance_status": is_maintenance,
        "_current_scheme_start": current_start,
    }
    scheme_data_overall = {
        **data,
        "relapse": {
            "type": overall.get("typeProxy") or overall.get("type"),
            "platinumFreeInterval": (
                overall.get("platinumFreeIntervalProxy")
                if overall.get("platinumFreeIntervalProxy") is not None
                else overall.get("platinumFreeInterval")
            ),
        },
        "currentTreatment": {"name": given_str},
        "_is_maintenance": is_maintenance,
        "_maintenance_status": is_maintenance,
        "_current_scheme_start": current_start,
    }

    
    all_checks = []
    matched_contraindications = []
    contraindication_insufficient = []
    contraindication_applicability_unknown = []
    insufficient = []
    applicability_unknown = []
    for contra, req in catalog["contraindications"]:
        matched, reason, missing = match_contraindication(
            req, scheme_data_hist, given_mnn_set, scheme,
            is_maintenance=is_maintenance,
            prior_platinum_status=prior_platinum_status,
        )
        unknown_maintenance_gate = bool(
            missing == [MISSING_MAINTENANCE]
            and req.get("excludes_maintenance_therapy")
            and is_maintenance is None
        )
        unknown_line_gate = MISSING_LINE in missing
        unknown_applicability = unknown_maintenance_gate or unknown_line_gate
        applicability_missing = (
            [MISSING_MAINTENANCE] if unknown_maintenance_gate else
            [MISSING_LINE] if unknown_line_gate else []
        )
        check_result = (MATCH if matched else
                        APPLICABILITY_UNKNOWN if unknown_applicability else
                        "INSUFFICIENT" if missing else NO_MATCH)
        all_checks.append({
            "condition_id":        contra["id"],
            "condition_label":     contra["label"],
            "condition_type":      "contraindication",
            "regimen":             req.get("contraindicated_regimen"),
            "result":              check_result,
            "applicability_status": "UNKNOWN" if unknown_applicability else
                                     "CONFIRMED" if matched or missing else
                                     "NOT_ESTABLISHED",
            "applicability_missing_fields": applicability_missing,
            "missing_fields":      [] if unknown_applicability else missing,
            "guideline_reference": req.get("guideline_reference"),
            "requires_text":       req.get("requires_text"),
            "applies_to_icd10":    req.get("icd10"),
        })
        if matched:
            matched_contraindications.append({"id": contra["id"], "reason": reason})
        elif unknown_applicability:
            contraindication_applicability_unknown.append((contra, applicability_missing))
            applicability_unknown.append((contra, applicability_missing))
        elif missing:
            contraindication_insufficient.append((contra, missing))

    
    applicable = []
    for cond, req in catalog["conditions"]:
        match_status, missing = match_requirements(
            req, scheme_data_overall, scheme_line, given_mnn_set, g=g
        )
        if match_status == APPLICABILITY_UNKNOWN:
            applicability_unknown.append((cond, missing))
            all_checks.append({
                "condition_id":        cond["id"],
                "condition_label":     cond["label"],
                "condition_type":      "positive",
                "regimen":             cond["regimen"],
                "result":              APPLICABILITY_UNKNOWN,
                "applicability_status": "UNKNOWN",
                "applicability_missing_fields": missing,
                "missing_fields":      [],
                "guideline_reference": req.get("guideline_reference"),
                "requires_text":       req.get("requires_text"),
                "applies_to_icd10":    req.get("icd10"),
            })
        elif missing:
            insufficient.append((cond, missing))
            all_checks.append({
                "condition_id":        cond["id"],
                "condition_label":     cond["label"],
                "condition_type":      "positive",
                "regimen":             cond["regimen"],
                "result":              "INSUFFICIENT",
                "applicability_status": "CONFIRMED",
                "applicability_missing_fields": [],
                "missing_fields":      missing,
                "guideline_reference": req.get("guideline_reference"),
                "requires_text":       req.get("requires_text"),
                "applies_to_icd10":    req.get("icd10"),
            })
        elif match_status == MATCH:
            applicable.append(cond)
            all_checks.append({
                "condition_id":        cond["id"],
                "condition_label":     cond["label"],
                "condition_type":      "positive",
                "regimen":             cond["regimen"],
                "result":              "MATCH",
                "applicability_status": "CONFIRMED",
                "applicability_missing_fields": [],
                "missing_fields":      [],
                "guideline_reference": req.get("guideline_reference"),
                "requires_text":       req.get("requires_text"),
                "applies_to_icd10":    req.get("icd10"),
            })
        else:
            all_checks.append({
                "condition_id":        cond["id"],
                "condition_label":     cond["label"],
                "condition_type":      "positive",
                "regimen":             cond["regimen"],
                "result":              "NO_MATCH",
                "applicability_status": "NOT_ESTABLISHED",
                "applicability_missing_fields": [],
                "missing_fields":      [],
                "guideline_reference": req.get("guideline_reference"),
                "requires_text":       req.get("requires_text"),
                "applies_to_icd10":    req.get("icd10"),
            })

    
    if matched_contraindications:
        matched_contraindications.sort(key=lambda x: x["id"])
        ids = ", ".join(c["id"] for c in matched_contraindications)
        reasons = "; ".join(
            f"[{c['id']}] {c['reason']}" for c in matched_contraindications
        )
        base.update({
            "verdict":   VERDICT_NON_COMPLIANT,
            "condition": ids,
            "reason":    f"Назначение не соответствует КР-547: {reasons}",
            "all_checks": all_checks,
        })
        return base

    
    applicable_overlapping = [
        c for c in applicable if _regimen_overlaps(c["regimen"], given_mnn_set)
    ]
    applicable_nonoverlapping = [
        c for c in applicable if not _regimen_overlaps(c["regimen"], given_mnn_set)
    ]

    
    for cond in applicable_overlapping:
        if _regimen_subset_matches(cond["regimen"], given_mnn_set):
            if contraindication_insufficient or contraindication_applicability_unknown:
                unresolved, missing = (
                    contraindication_insufficient[0]
                    if contraindication_insufficient
                    else contraindication_applicability_unknown[0]
                )
                base.update({
                    "verdict":        VERDICT_INSUFFICIENT,
                    "condition":      unresolved["id"],
                    "reason":         (f"Невозможно подтвердить соответствие: применимость "
                                       f"условия «{unresolved['id']}» не установлена "
                                       f"или не хватает данных: {', '.join(missing)}"),
                    "all_checks":     all_checks,
                    "missing_fields": missing,
                    "applicability_unknown": [
                        {"condition_id": item[0]["id"], "missing_fields": item[1]}
                        for item in applicability_unknown
                    ],
                })
                return base
            base.update({
                "verdict":   VERDICT_COMPLIANT,
                "condition": cond["id"],
                "reason":    f"Назначенная схема соответствует КР-547: {cond['regimen_label']}",
                "all_checks": all_checks,
            })
            return base

    
    if (applicable_nonoverlapping and not insufficient
            and not contraindication_insufficient
            and not contraindication_applicability_unknown
            and not applicability_unknown):
        recommended = [c["regimen_label"] for c in applicable_nonoverlapping]
        recommended_ids = [c["id"] for c in applicable_nonoverlapping]
        base.update({
            "verdict":   VERDICT_NON_COMPLIANT,
            "condition": ", ".join(recommended_ids),
            "reason":    f"Показано: {recommended}, назначено: {given_str}",
            "all_checks": all_checks,
        })
        return base

    
    if insufficient or contraindication_insufficient or applicability_unknown:
        if insufficient:
            insufficient.sort(key=lambda it: _priority_condition(
                it, g, data, scheme_line))
            cond = insufficient[0][0]
        elif contraindication_insufficient:
            cond = contraindication_insufficient[0][0]
        else:
            cond = applicability_unknown[0][0]
        all_missing = sorted({
            field
            for _, fields in (insufficient + contraindication_insufficient + applicability_unknown)
            for field in fields
        })
        base.update({
            "verdict":        VERDICT_INSUFFICIENT,
            "condition":      cond["id"],
            "reason":         (f"Для оценки схемы не хватает данных: {', '.join(all_missing)}. "
                               f"Неопределённая применимость условий: "
                               f"{len(applicability_unknown)}" if applicability_unknown else
                               f"Для оценки одного или нескольких применимых условий "
                               f"не хватает данных: {', '.join(all_missing)}"),
            "all_checks":     all_checks,
            "missing_fields": all_missing,
            "applicability_unknown": [
                {"condition_id": item[0]["id"], "missing_fields": item[1]}
                for item in applicability_unknown
            ],
        })
        return base

    
    base.update({
        "verdict":   VERDICT_NOT_APPLICABLE if is_last else VERDICT_SKIPPED,
        "condition": None,
        "reason":    ("Ни одно условие КР-547 не применимо к этой схеме"
                      if is_last
                      else "Ни одно условие КР-547 не применимо к этой схеме (не последняя схема)"),
        "all_checks": all_checks,
    })
    return base


def _aggregate_verdict(scheme_verdicts: list[dict], summary: dict) -> tuple[str, str]:
    """Build the patient-level verdict and its rationale from scheme results."""
    if summary["non_compliant"] > 0:
        first_bad = next(
            v for v in scheme_verdicts if v["verdict"] == VERDICT_NON_COMPLIANT)
        return VERDICT_NON_COMPLIANT, (
            f"Найдено {summary['non_compliant']} схем, "
            f"не соответствующих КР. Первое нарушение — "
            f"схема {first_bad['index']} ({first_bad['start']}): "
            f"{first_bad['reason']}")
    if summary["insufficient_data"] > 0 and summary["compliant"] > 0:
        return VERDICT_PARTIALLY_ASSESSED, (
            f"В истории есть подтверждённое соответствие по "
            f"{summary['compliant']} схемам; ещё "
            f"{summary['insufficient_data']} схем требуют дополнительных данных. "
            "Частичная оценка не означает соответствия всей истории.")
    if summary["insufficient_data"] > 0:
        return VERDICT_INSUFFICIENT, (
            f"Проверено {summary['checked']} схем, "
            f"{summary['insufficient_data']} — с недостатком данных.")
    if summary["compliant"] > 0:
        n = summary["compliant"]
        word = "схема соответствует" if n == 1 else "схемы соответствуют"
        return VERDICT_COMPLIANT, f"{n} {word} КР-547"
    if summary["not_applicable"] > 0:
        return VERDICT_NOT_APPLICABLE, "Ни одно условие КР-547 не применимо к пациенту"
    return VERDICT_NOT_APPLICABLE, "В истории пациента нет схем, подлежащих проверке"


def evaluate(data: dict[str, Any], g: Graph) -> dict[str, Any]:
    """Evaluate all treatment schemes for one patient."""
    result: dict[str, Any] = {"checked": {}}
    relapse = data.get("relapse") or {}

    icd = (data.get("diagnosis") or {}).get("icd10", "")
    result["checked"]["diagnosis"] = icd
    if not icd.startswith("C56"):
        result["verdict"] = VERDICT_NOT_APPLICABLE
        result["history_verdict"] = VERDICT_NOT_APPLICABLE
        result["last_scheme_verdict"] = VERDICT_NOT_APPLICABLE
        result["reason"] = f"Диагноз {icd} не относится к C56 (рак яичников)"
        result["history_reason"] = result["reason"]
        result["last_scheme_reason"] = result["reason"]
        result["last_scheme_index"] = None
        return result

    schemes = (data.get("_meta") or {}).get("schemes", [])
    if not schemes:
        result["verdict"] = VERDICT_NOT_APPLICABLE
        result["history_verdict"] = VERDICT_NOT_APPLICABLE
        result["last_scheme_verdict"] = VERDICT_NOT_APPLICABLE
        result["reason"] = "В pipeline-JSON нет данных о схемах"
        result["history_reason"] = result["reason"]
        result["last_scheme_reason"] = "Последняя схема отсутствует"
        result["last_scheme_index"] = None
        return result

    brca = next((b for b in data.get("biomarkers", [])
                 if str(b.get("gene", "")).upper().startswith("BRCA")), None)
    hist = data.get("histology") or {}
    result["checked"].update({
        "brca":           brca.get("status") if brca else None,
        "pfi":            (relapse.get("platinumFreeIntervalProxy")
                            if relapse.get("platinumFreeIntervalProxy") is not None
                            else relapse.get("platinumFreeInterval")),
        "pfi_basis":      (
            "Оценка: последнее введение платины → начало следующей схемы"
            if relapse.get("platinumFreeIntervalProxy") is not None else
            "Подтверждённое клиническое значение"
            if relapse.get("platinumFreeInterval") is not None else
            "Подтверждённое значение отсутствует"
        ),
        "relapse_type":   relapse.get("typeProxy") or relapse.get("type"),
        "histology_code": hist.get("code"),
        "grade":          hist.get("grade"),
        "response":       data.get("response_to_last_platinum"),
        "stage":          (data.get("currentStage") or {}).get("code"),
    })

    catalog = build_catalog(g)
    scheme_verdicts = [
        evaluate_single_scheme(
            data, s, i + 1, g,
            is_last=(i == len(schemes) - 1),
            prev_scheme=schemes[i - 1] if i >= 1 else None,
            catalog=catalog,
        )
        for i, s in enumerate(schemes)
    ]

    def _count(verdict: str) -> int:
        return sum(1 for v in scheme_verdicts if v["verdict"] == verdict)

    check_results = [
        check.get("result")
        for scheme_result in scheme_verdicts
        for check in scheme_result.get("all_checks", [])
    ]
    summary = {
        "total":             len(scheme_verdicts),
        "checked":           len(scheme_verdicts) - _count(VERDICT_SKIPPED),
        "skipped":           _count(VERDICT_SKIPPED),
        "compliant":         _count(VERDICT_COMPLIANT),
        "non_compliant":     _count(VERDICT_NON_COMPLIANT),
        "insufficient_data": _count(VERDICT_INSUFFICIENT),
        "not_applicable":    _count(VERDICT_NOT_APPLICABLE),
        "maintenance_schemes": sum(1 for v in scheme_verdicts if v.get("is_maintenance")),
        "checks": {
            "match": check_results.count(MATCH),
            "no_match": check_results.count(NO_MATCH),
            "insufficient": check_results.count("INSUFFICIENT"),
            "applicability_unknown": check_results.count(APPLICABILITY_UNKNOWN),
        },
    }

    # The history verdict includes all applicable schemes and excludes SKIPPED.
    history_verdict, history_reason = _aggregate_verdict(scheme_verdicts, summary)

    # The aggregator orders schemes chronologically, so the final record
    # represents the latest scheme. Do not replace the full history verdict
    # with the verdict for the latest scheme alone.
    last_scheme = scheme_verdicts[-1]
    last_summary = {
        "total": 1,
        "checked": 0 if last_scheme["verdict"] == VERDICT_SKIPPED else 1,
        "skipped": int(last_scheme["verdict"] == VERDICT_SKIPPED),
        "compliant": int(last_scheme["verdict"] == VERDICT_COMPLIANT),
        "non_compliant": int(last_scheme["verdict"] == VERDICT_NON_COMPLIANT),
        "insufficient_data": int(last_scheme["verdict"] == VERDICT_INSUFFICIENT),
        "not_applicable": int(last_scheme["verdict"] == VERDICT_NOT_APPLICABLE),
    }
    last_scheme_verdict, last_scheme_reason = _aggregate_verdict(
        [last_scheme], last_summary
    )

    result["reason"] = history_reason
    result["verdict"] = history_verdict  # временный алиас для обратной совместимости
    result["history_verdict"] = history_verdict
    result["history_reason"] = history_reason
    result["last_scheme_verdict"] = last_scheme_verdict
    result["last_scheme_reason"] = last_scheme_reason
    result["last_scheme_index"] = last_scheme.get("index")
    result["schemes_verdicts"] = scheme_verdicts
    result["summary"] = summary

    condition_ids = []
    for v in scheme_verdicts:
        if v.get("condition"):
            for cid in str(v["condition"]).split(","):
                cid = cid.strip()
                if cid and cid not in condition_ids:
                    condition_ids.append(cid)
    result["condition"] = ", ".join(condition_ids)

    verdict_scheme = None
    for target in VERDICT_PRIORITY:
        verdict_scheme = next(
            (v for v in scheme_verdicts if v["verdict"] == target), None)
        if verdict_scheme:
            break

    last = scheme_verdicts[-1]
    result["given_last_scheme"] = ", ".join(last["mnn"])
    if verdict_scheme is not None:
        result["given_for_verdict"] = ", ".join(verdict_scheme["mnn"])
        result["verdict_scheme_index"] = verdict_scheme["index"]
    else:
        result["given_for_verdict"] = ""
        result["verdict_scheme_index"] = ""

    return result


# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────

def print_report(filename: str, data: dict, result: dict) -> None:
    """Print the patient verification report."""
    sep = "=" * 70
    relapse = data.get("relapse") or {}
    print("\n" + sep)
    print(f"СЦЕНАРИЙ: {filename}")
    print(sep)
    print(f"Пациент: {data.get('patientId', 'N/A')}")
    print(f"Диагноз: {(data.get('diagnosis') or {}).get('description', 'N/A')}")
    stage = data.get("currentStage") or {}
    if stage:
        print(f"Текущая стадия: {stage.get('code') or '?'} "
              f"(T={stage.get('t') or '?'}, N={stage.get('n') or '?'}, M={stage.get('m') or '?'})")
    print(f"Тип рецидива (оценка): {result['checked'].get('relapse_type') or 'не определён'}")
    pfi_value = result["checked"].get("pfi")
    pfi_basis = result["checked"].get("pfi_basis") or ""
    pfi_label = f"{pfi_value} мес." if pfi_value is not None else "нет оценки"
    print(f"PFI, ориентировочно: {pfi_label} ({pfi_basis})")
    print(f"Статус BRCA: {result['checked'].get('brca') or 'не тестировался'}")
    print("-" * 70)

    schemes_verdicts = result.get("schemes_verdicts", [])
    if schemes_verdicts:
        print("── История схем ──")
        for v in schemes_verdicts:
            mnn_str = ", ".join(v["mnn"]) if v["mnn"] else "—"
            sh_str = ",".join(v["sh"]) if v["sh"] else "—"
            line_str = f"L={','.join(str(x) for x in v['line'])}" if v["line"] else "L=?"
            lc_str = f"[{v.get('line_confidence', '?')}]"
            pfi_str = (f"PFI={v['pfi_at_scheme']}"
                       if v.get("pfi_at_scheme") is not None else "PFI=n/a")
            cyc_str = f"cycles={v.get('cycles_count', 0)}"
            maint_str = " [MAINT]" if v.get("is_maintenance") else ""
            verdict_str = VERDICT_LABEL.get(v["verdict"], v["verdict"])
            print(f"  [{v['index']:2d}] {v['start'] or '?'}..{v['end'] or '?'} | "
                  f"sh={sh_str} | {line_str} {lc_str} | {cyc_str} | {mnn_str}{maint_str}")
            print(f"        {pfi_str} | {verdict_str} | {v['reason']}")
        print("-" * 70)

        s = result["summary"]
        print(f"Схем всего: {s['total']}, проверено: {s['checked']}, пропущено: {s['skipped']}")
        print(f"  из них maintenance:      {s.get('maintenance_schemes', 0)}")
        print(f"  ✅ СООТВЕТСТВУЕТ:        {s['compliant']}")
        print(f"  ❌ НЕ СООТВЕТСТВУЕТ:     {s['non_compliant']}")
        print(f"  ⏸️  НЕДОСТАТОЧНО ДАННЫХ: {s['insufficient_data']}")
        print(f"  ➖ НЕ ПРИМЕНИМО:         {s['not_applicable']}")
        print("-" * 70)

    print(f"ИТОГОВЫЙ ВЕРДИКТ: {VERDICT_LABEL[result['verdict']]}")
    print(f"Обоснование: {result['reason']}")
    print(sep + "\n")


def run_scenario(filename: str, g: Graph | None = None) -> dict:
    """Evaluate one pipeline JSON file and print its report."""
    if g is None:
        g = load_ontology()
    with open(filename, "r", encoding="utf-8") as f:
        data = json.load(f)
    result = evaluate(data, g)
    print_report(filename, data, result)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    """Evaluate pipeline JSON files supplied as command-line arguments."""
    if not argv:
        print("Specify one or more pipeline JSON files.")
        return 1

    g = load_ontology()
    for f in argv:
        try:
            run_scenario(f, g)
        except FileNotFoundError:
            print(f"Error: file not found: {f}")
        except Exception as e:  
            print(f"Failed to process {f}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
