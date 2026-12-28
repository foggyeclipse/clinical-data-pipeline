from pipeline.cpg_evidence import normalize_response_evidence, resolve_maintenance_evidence


def test_maintenance_explicit_boolean_has_source_provenance():
    result = resolve_maintenance_evidence(
        {"is_maintenance": True, "mnn": ["Олапариб"]}, True
    )
    assert result["value"] is True
    assert result["evidence_level"] == "EXPLICIT"
    assert result["source_field"] == "is_maintenance"


def test_maintenance_phase_mapping_is_auditable():
    result = resolve_maintenance_evidence(
        {"prim_etl": "Поддерживающая терапия", "mnn": ["Олапариб"]}, True
    )
    assert result["value"] is True
    assert result["evidence_level"] == "DERIVED"
    assert result["source_field"] == "prim_etl"
    assert result["method"] == "controlled_phase_mapping"


def test_olaparib_without_phase_evidence_remains_unknown():
    result = resolve_maintenance_evidence(
        {"mnn": ["Олапариб"], "start": "2024-01-01"}, True
    )
    assert result["value"] is None
    assert result["status"] == "UNKNOWN"


def test_non_maintenance_drug_is_not_applicable_to_maintenance_gate():
    result = resolve_maintenance_evidence({"mnn": ["Карбоплатин"]}, False)
    assert result["value"] is False
    assert result["status"] == "NOT_APPLICABLE"


def test_generic_response_requires_explicit_scheme_link_and_assessment_date():
    assert normalize_response_evidence({"response": "PartialResponse"}) is None


def test_recist_alias_is_accepted_with_explicit_linkage():
    result = normalize_response_evidence({
        "recist_response": "PartialResponse",
        "response_platinum_scheme_start": "2024-01-01",
        "response_assessment_date": "2024-04-01",
    })
    assert result is not None
    assert result["value"] == "PartialResponse"
    assert result["source_field"] == "recist_response"
    assert result["evidence_level"] == "EXPLICIT"


def test_ontology_declared_maintenance_is_sufficient_and_auditable():
    result = resolve_maintenance_evidence(
        {"mnn": ["Олапариб"]}, True, ontology_maintenance=True
    )
    assert result["value"] is True
    assert result["evidence_level"] == "ONTOLOGY"
    assert result["source_field"] == "ontology.isMaintenanceTherapy"


def test_explicit_maintenance_conflict_with_ontology_is_not_silently_resolved():
    result = resolve_maintenance_evidence(
        {"is_maintenance": False}, True, ontology_maintenance=True
    )
    assert result["value"] is None
    assert result["status"] == "CONFLICT"
