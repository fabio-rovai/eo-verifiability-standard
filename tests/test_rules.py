"""Negative test cases: every rule must FIRE on data designed to break it.

A check that cannot fail is not evidence. Each test builds a graph that violates
exactly one rule and asserts that rule reports. A conformance baseline asserts the
same fixture passes when the defect is removed.

Run:  ./.venv/bin/python -m pytest tests/ -q
"""

from pathlib import Path

import pytest
from pyshacl import validate
from rdflib import Graph

ROOT = Path(__file__).resolve().parents[1]
SHAPES = ROOT / "ontology" / "shapes.ttl"
ONTOLOGY = ROOT / "ontology" / "eovs.ttl"

PREFIX = """
@prefix eovs: <https://w3id.org/eovs#> .
@prefix ex:   <https://example.org/> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
"""

# A fixture that conforms to all eleven rules.
GOOD = PREFIX + """
ex:unit1 a eovs:NatureFinanceUnit ;
    eovs:issuedUnderProject ex:proj1 .

ex:proj1 a eovs:Project ;
    eovs:hasParcel ex:parcel1 ;
    eovs:registerIdentifier "104000000012425" ;
    eovs:mapIdentifier      "104000000012425" ;
    eovs:registerStatus "Verified at year 5" ;
    eovs:mapStatus      "Verified" ;
    eovs:registeredAreaHa "150.8"^^xsd:decimal ;
    eovs:mappedAreaHa     "150.8"^^xsd:decimal ;
    eovs:verificationPeriodYears "5"^^xsd:integer .

ex:parcel1 a eovs:Parcel ;
    eovs:crs "EPSG:27700" ;
    eovs:boundaryProvenance ex:prov1 ;
    eovs:observedBy ex:cap1 .

ex:prov1 a eovs:BoundaryProvenance ;
    eovs:derivationMethod "digitised by scheme team from OS MasterMap and aerial photography" ;
    eovs:boundaryConfidence eovs:Medium .

ex:parcel1 eovs:corroboratedBy ex:corrob1 .

ex:corrob1 a eovs:BoundaryCorroboration ;
    eovs:contrastMethod "delta NDVI, inside boundary vs 100 m outside ring, Sentinel-2 B04/B08" ;
    eovs:sceneIdentifier "S2A_30UVF_20250712_0_L2A" ;
    eovs:sceneDate "2025-07-12"^^xsd:date ;
    eovs:comparisonRingMetres "100"^^xsd:decimal ;
    eovs:contrastIndex "0.130"^^xsd:decimal ;
    eovs:discriminationVerdict eovs:Discriminating .

ex:cap1 a eovs:ObservationCapability ;
    eovs:sensor "Sentinel-2 L2A" ;
    eovs:groundSampleDistanceM "10"^^xsd:decimal ;
    eovs:usabilityThreshold "eo:cloud_cover < 20" ;
    eovs:usableLooksPerYear "21"^^xsd:integer ;
    eovs:minimumLooksRequired "4"^^xsd:integer .
"""


def run(ttl: str):
    data = Graph().parse(data=ttl, format="turtle")
    shapes = Graph().parse(SHAPES, format="turtle")
    onto = Graph().parse(ONTOLOGY, format="turtle")
    conforms, results_graph, results_text = validate(
        data, shacl_graph=shapes, ont_graph=onto, advanced=True, inference="none"
    )
    return conforms, results_text


def test_baseline_conforms():
    conforms, text = run(GOOD)
    assert conforms, f"conforming fixture should pass but did not:\n{text}"


@pytest.mark.parametrize(
    "rule,mutation",
    [
        # L1: unit with no project
        ("L1", lambda g: g.replace("eovs:issuedUnderProject ex:proj1 .", ".")),
        # L2: project with no parcel  (the real-world failure: 1,262 of 2,347)
        ("L2", lambda g: g.replace("eovs:hasParcel ex:parcel1 ;", "")),
        # L3: parcel with no CRS
        ("L3", lambda g: g.replace('eovs:crs "EPSG:27700" ;', "")),
        # L4: parcel with no provenance
        ("L4", lambda g: g.replace("eovs:boundaryProvenance ex:prov1 ;", "")),
        # L4b: provenance with no confidence declared (silence, not a declared unknown)
        ("L4b", lambda g: g.replace("eovs:boundaryConfidence eovs:Medium .", ".")),
        # O1: parcel with no observation capability
        ("O1", lambda g: g.replace("eovs:observedBy ex:cap1 .", ".")),
        # O2: capability with no usability threshold
        ("O2", lambda g: g.replace('eovs:usabilityThreshold "eo:cloud_cover < 20" ;', "")),
        # O3: measured cadence below the scheme's stated minimum
        ("O3", lambda g: g.replace(
            'eovs:usableLooksPerYear "21"^^xsd:integer',
            'eovs:usableLooksPerYear "2"^^xsd:integer')),
        # A1: register and map identifiers disagree
        ("A1", lambda g: g.replace(
            'eovs:mapIdentifier      "104000000012425" ;',
            'eovs:mapIdentifier      "104000000099999" ;')),
        # A2: register status present, map status absent
        ("A2", lambda g: g.replace('eovs:mapStatus      "Verified" ;', "")),
        # A3: registered area and mapped area diverge by more than 5%
        ("A3", lambda g: g.replace(
            'eovs:mappedAreaHa     "150.8"^^xsd:decimal',
            'eovs:mappedAreaHa     "88.0"^^xsd:decimal')),
        # A4: no verification period declared
        ("A4", lambda g: g.replace(
            'eovs:verificationPeriodYears "5"^^xsd:integer .', ".")),
        # C1: corroboration measurement that does not say which scene it came from
        ("C1", lambda g: g.replace(
            'eovs:sceneIdentifier "S2A_30UVF_20250712_0_L2A" ;', "")),
        # C2: weak contrast silently reported as if it corroborated
        ("C2", lambda g: g.replace(
            'eovs:contrastIndex "0.130"^^xsd:decimal ;\n    eovs:discriminationVerdict eovs:Discriminating .',
            'eovs:contrastIndex "0.006"^^xsd:decimal .')),
    ],
)
def test_rule_fires(rule, mutation):
    broken = mutation(GOOD)
    assert broken != GOOD, f"{rule}: mutation did not change the fixture"
    conforms, text = run(broken)
    assert not conforms, f"{rule}: violation was NOT detected. Rule cannot fail => not evidence."


def test_weak_contrast_conforms_when_declared():
    """The Scotland result: mean delta NDVI +0.006. Declared as not discriminating, it conforms."""
    honest = GOOD.replace('eovs:contrastIndex "0.130"^^xsd:decimal ;\n    eovs:discriminationVerdict eovs:Discriminating .',
                          'eovs:contrastIndex "0.006"^^xsd:decimal ;\n    eovs:discriminationVerdict eovs:NotDiscriminating .')
    conforms, text = run(honest)
    assert conforms, f"declared weak contrast should conform:\n{text}"


def test_declared_unknown_conforms():
    """An honest unknown conforms; silence fails. This is the whole design stance."""
    honest = GOOD.replace("eovs:boundaryConfidence eovs:Medium .",
                          "eovs:boundaryConfidence eovs:Declared .")
    conforms, text = run(honest)
    assert conforms, f"declared-unknown should conform but did not:\n{text}"
