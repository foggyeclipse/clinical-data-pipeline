from pathlib import Path
from rdflib import Graph

ROOT = Path(__file__).resolve().parents[3]


def test_guideline_ontology_is_parseable():
    graph = Graph()
    graph.parse(ROOT / "ontology" / "cpg-ontology-v8.0.ttl", format="turtle")
    assert len(graph) > 0


def test_morphology_reference_assets_exist():
    refs = ROOT / "ontology" / "references"
    assert (refs / "icdo3_morphology.zip").is_file()
    assert (refs / "who_morphology.json").is_file()
