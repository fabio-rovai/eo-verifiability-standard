"""Apply the EO Verifiability Standard to the real UK Woodland Carbon Code data.

Builds an RDF graph from the live spatial dataset plus the published register statistics
and the measured Sentinel-2 observability, then runs the SHACL shapes over it.

Honest scope note: the register is published only as aggregate statistics, not as a bulk
per-project download. So we can instantiate the 1,085 projects that ARE mapped and test
them individually; the 1,262 that are not mapped are counted, not enumerated, because the
public data does not name them. That gap is itself reported.

Output: data/derived/conformance_report.json
"""

import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parents[1]
EOVS = Namespace("https://w3id.org/eovs#")
EX = Namespace("https://example.org/wcc/")

SPA = ROOT / "data" / "raw" / "wcc_spatial.json"
JOIN = ROOT / "data" / "derived" / "join_analysis.json"
OBS = ROOT / "data" / "derived" / "observability.json"
OUT = ROOT / "data" / "derived" / "conformance_report.json"

# Register status -> map status, as far as one can be inferred. Deliberately partial:
# "Not Delivered" and "Pending Review" have no register counterpart, which is the point.
STATUS_CROSSWALK = {
    "Validated": "Validated only",
    "Verified": "Verified at year 5",
    "Under Development": "Under development",
}


def main() -> int:
    spa = json.loads(SPA.read_text())
    join = json.loads(JOIN.read_text())
    obs = json.loads(OBS.read_text()) if OBS.exists() else {"records": []}

    obs_by_pid = {r["project_id"]: r for r in obs.get("records", [])}

    # aggregate polygons into projects
    projects = defaultdict(lambda: {"area": 0.0, "status": None, "country": None, "parcels": []})
    for f in spa["features"]:
        a = f["attributes"]
        pid = (a.get("Project_ID") or "").strip()
        if not pid:
            continue
        p = projects[pid]
        p["area"] += float(a.get("Area_Ha") or 0.0)
        p["status"] = a.get("Project_status")
        p["country"] = a.get("Country")
        p["parcels"].append(a.get("OBJECTID"))

    g = Graph()
    g.bind("eovs", EOVS)
    g.bind("ex", EX)

    for pid, p in projects.items():
        proj = EX[f"project/{pid}"]
        g.add((proj, RDF.type, EOVS.Project))
        g.add((proj, EOVS.registerIdentifier, Literal(pid)))
        g.add((proj, EOVS.mapIdentifier, Literal(pid)))
        g.add((proj, EOVS.registeredAreaHa, Literal(Decimal(str(round(p["area"], 2))))))
        g.add((proj, EOVS.mappedAreaHa, Literal(Decimal(str(round(p["area"], 2))))))
        g.add((proj, EOVS.verificationPeriodYears, Literal(5, datatype=XSD.integer)))

        map_status = p["status"]
        if map_status:
            g.add((proj, EOVS.mapStatus, Literal(map_status)))
        reg_status = STATUS_CROSSWALK.get(map_status)
        if reg_status:
            g.add((proj, EOVS.registerStatus, Literal(reg_status)))

        parcel = EX[f"parcel/{pid}"]
        g.add((proj, EOVS.hasParcel, parcel))
        g.add((parcel, RDF.type, EOVS.Parcel))
        g.add((parcel, EOVS.crs, Literal("EPSG:27700")))

        prov = EX[f"prov/{pid}"]
        g.add((parcel, EOVS.boundaryProvenance, prov))
        g.add((prov, RDF.type, EOVS.BoundaryProvenance))
        g.add((prov, EOVS.derivationMethod,
               Literal("digitised by the Woodland Carbon Code team from applicant maps, "
                       "OS MasterMap and aerial photography")))
        # The publisher states no per-feature confidence. Under this standard that is a
        # declarable unknown, not a silent omission: we record what the source actually says.
        g.add((prov, EOVS.boundaryConfidence, EOVS.Declared))

        rec = obs_by_pid.get(pid)
        if rec:
            cap = EX[f"cap/{pid}"]
            g.add((parcel, EOVS.observedBy, cap))
            g.add((cap, RDF.type, EOVS.ObservationCapability))
            g.add((cap, EOVS.sensor, Literal("Sentinel-2 L2A")))
            g.add((cap, EOVS.groundSampleDistanceM, Literal(Decimal("10"))))
            g.add((cap, EOVS.usabilityThreshold, Literal(obs.get("usable_look_definition", ""))))
            g.add((cap, EOVS.usableLooksPerYear, Literal(rec["scenes_usable"], datatype=XSD.integer)))
            g.add((cap, EOVS.minimumLooksRequired, Literal(4, datatype=XSD.integer)))

    print(f"built graph: {len(projects)} projects, {len(g)} triples")
    print(f"  with measured observability: {sum(1 for p in projects if p in obs_by_pid)}")

    shapes = Graph().parse(ROOT / "ontology" / "shapes.ttl", format="turtle")
    onto = Graph().parse(ROOT / "ontology" / "eovs.ttl", format="turtle")
    print("running SHACL validation...")
    conforms, results_graph, _ = validate(g, shacl_graph=shapes, ont_graph=onto,
                                          advanced=True, inference="none")

    SH = Namespace("http://www.w3.org/ns/shacl#")
    by_message = Counter()
    for res in results_graph.subjects(RDF.type, SH.ValidationResult):
        msg = str(next(results_graph.objects(res, SH.resultMessage), ""))
        by_message[msg.split(":")[0].strip()] += 1

    uk = join["uk"]
    report = {
        "graph": {
            "projects_instantiated": len(projects),
            "triples": len(g),
            "projects_with_measured_observability": sum(1 for p in projects if p in obs_by_pid),
        },
        "conforms": conforms,
        "violations_by_rule": dict(by_message.most_common()),
        "population_level_L2_failure": {
            "note": ("Projects absent from the spatial dataset cannot be instantiated because "
                     "the register is not published as a bulk per-project download. They are "
                     "counted from the published aggregate statistics instead."),
            "registered_projects": uk["registered_projects"],
            "projects_with_a_published_boundary": uk["mapped_distinct_project_ids"],
            "projects_failing_L2": uk["unmapped_projects"],
            "pct_failing_L2": round(uk["pct_projects_unmapped"], 1),
        },
        "observability_summary": obs.get("by_country", {}),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2))

    print(f"\nconforms: {conforms}")
    if by_message:
        print("violations by rule:")
        for rule, n in by_message.most_common():
            print(f"  {rule:<6} {n:,}")
    print(f"\npopulation-level L2: {uk['unmapped_projects']:,.0f} of {uk['registered_projects']:,.0f} "
          f"registered projects ({uk['pct_projects_unmapped']:.1f}%) have no published boundary")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
