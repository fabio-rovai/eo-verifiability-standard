"""Compare the WCC register (published statistics) against the open spatial dataset.

Produces the locatability evidence: how much registered woodland-carbon project area,
and how many registered projects, have no published boundary.

Three independent measures, because each has a different failure mode:
  1. distinct Project_ID in the spatial layer vs project counts in the register
  2. published Area_Ha summed from the spatial layer vs register area
  3. area recomputed from geometry vs the published Area_Ha (an internal consistency check
     on the spatial layer itself)

Output: data/derived/join_analysis.json  and a printed report.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

from shapely.geometry import Polygon, MultiPolygon

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "data" / "raw" / "wcc_register_statistics.json"
SPA = ROOT / "data" / "raw" / "wcc_spatial.json"
OUT = ROOT / "data" / "derived" / "join_analysis.json"

COUNTRIES = ["England", "Wales", "Scotland", "Northern Ireland"]


def esri_to_shapely(geom):
    """ESRI polygon rings -> shapely. Outer rings are clockwise, holes anticlockwise."""
    rings = geom.get("rings") or []
    if not rings:
        return None
    polys, holes = [], []
    for ring in rings:
        if len(ring) < 4:
            continue
        p = Polygon(ring)
        if not p.is_valid:
            p = p.buffer(0)
        if p.is_empty:
            continue
        # signed area: ESRI outer rings clockwise => negative shoelace
        s = 0.0
        for i in range(len(ring) - 1):
            s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
        (holes if s > 0 else polys).append(p)
    if not polys:
        return None
    shell = MultiPolygon(polys) if len(polys) > 1 else polys[0]
    for h in holes:
        try:
            shell = shell.difference(h)
        except Exception:  # noqa: BLE001
            pass
    return shell


def main() -> int:
    reg = json.loads(REG.read_text())
    spa = json.loads(SPA.read_text())
    feats = spa["features"]

    ids_by_country = defaultdict(set)
    ids_by_status = defaultdict(set)
    polys_by_country = defaultdict(int)
    pub_area_by_country = defaultdict(float)
    geom_area_by_country = defaultdict(float)
    null_id = 0
    bad_geom = 0

    for f in feats:
        a = f["attributes"]
        country = (a.get("Country") or "UNKNOWN").strip()
        pid = (a.get("Project_ID") or "").strip()
        status = (a.get("Project_status") or "UNKNOWN").strip()

        polys_by_country[country] += 1
        pub_area_by_country[country] += float(a.get("Area_Ha") or 0.0)
        if pid:
            ids_by_country[country].add(pid)
            ids_by_status[status].add(pid)
        else:
            null_id += 1

        g = esri_to_shapely(f.get("geometry") or {})
        if g is None:
            bad_geom += 1
        else:
            geom_area_by_country[country] += g.area / 10_000.0  # m2 -> ha (EPSG:27700)

    reg_projects = reg["projects"]["All projects"]
    reg_area = reg["area_ha"]["All projects"]

    rows = []
    for c in COUNTRIES:
        rp = reg_projects.get(c, 0.0)
        ra = reg_area.get(c, 0.0)
        mapped_ids = len(ids_by_country.get(c, ()))
        pub_a = pub_area_by_country.get(c, 0.0)
        geo_a = geom_area_by_country.get(c, 0.0)
        rows.append(
            {
                "country": c,
                "registered_projects": rp,
                "mapped_distinct_project_ids": mapped_ids,
                "unmapped_projects": rp - mapped_ids,
                "pct_projects_unmapped": (rp - mapped_ids) / rp * 100 if rp else None,
                "polygons": polys_by_country.get(c, 0),
                "registered_area_ha": ra,
                "mapped_published_area_ha": round(pub_a, 1),
                "mapped_geometry_area_ha": round(geo_a, 1),
                "unmapped_area_ha": round(ra - pub_a, 1),
                "pct_area_unmapped": (ra - pub_a) / ra * 100 if ra else None,
                "published_vs_geometry_area_delta_pct": (pub_a - geo_a) / pub_a * 100 if pub_a else None,
            }
        )

    uk_reg_p = reg_projects.get("UK", 0.0)
    uk_map_p = len({pid for s in ids_by_country.values() for pid in s})
    uk_reg_a = reg_area.get("UK", 0.0)
    uk_pub_a = sum(pub_area_by_country.values())
    uk_geo_a = sum(geom_area_by_country.values())

    uk = {
        "country": "UK",
        "registered_projects": uk_reg_p,
        "mapped_distinct_project_ids": uk_map_p,
        "unmapped_projects": uk_reg_p - uk_map_p,
        "pct_projects_unmapped": (uk_reg_p - uk_map_p) / uk_reg_p * 100,
        "polygons": len(feats),
        "registered_area_ha": uk_reg_a,
        "mapped_published_area_ha": round(uk_pub_a, 1),
        "mapped_geometry_area_ha": round(uk_geo_a, 1),
        "unmapped_area_ha": round(uk_reg_a - uk_pub_a, 1),
        "pct_area_unmapped": (uk_reg_a - uk_pub_a) / uk_reg_a * 100,
        "published_vs_geometry_area_delta_pct": (uk_pub_a - uk_geo_a) / uk_pub_a * 100,
    }

    result = {
        "register_source": reg["source_url"],
        "register_vintage": reg["vintage_statement"],
        "spatial_source": spa["source_service"],
        "spatial_licence": spa["licence"],
        "polygons_total": len(feats),
        "polygons_with_null_project_id": null_id,
        "polygons_with_unparseable_geometry": bad_geom,
        "distinct_project_ids_total": uk_map_p,
        "status_vocabulary_spatial": sorted(ids_by_status.keys()),
        "status_vocabulary_register": sorted(
            k for k in reg["projects"] if k not in ("All projects", "Total validated")
        ),
        "by_country": rows,
        "uk": uk,
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))

    print(f"register vintage : {reg['vintage_statement']}")
    print(f"polygons         : {len(feats)}  (null Project_ID: {null_id}, bad geometry: {bad_geom})")
    print(f"distinct projects mapped: {uk_map_p}\n")
    hdr = f"{'country':<18}{'reg proj':>9}{'mapped':>8}{'unmapped':>9}{'%':>7}   {'reg ha':>10}{'mapped ha':>11}{'unmapped ha':>12}{'%':>7}"
    print(hdr)
    print("-" * len(hdr))
    for r in rows + [uk]:
        print(
            f"{r['country']:<18}{r['registered_projects']:>9,.0f}{r['mapped_distinct_project_ids']:>8,}"
            f"{r['unmapped_projects']:>9,.0f}{r['pct_projects_unmapped']:>6.1f}%   "
            f"{r['registered_area_ha']:>10,.0f}{r['mapped_published_area_ha']:>11,.0f}"
            f"{r['unmapped_area_ha']:>12,.0f}{r['pct_area_unmapped']:>6.1f}%"
        )
    print(f"\npublished Area_Ha vs geometry-derived area, UK: {uk['published_vs_geometry_area_delta_pct']:+.2f}%")
    print(f"spatial status vocabulary : {result['status_vocabulary_spatial']}")
    print(f"register status vocabulary: {result['status_vocabulary_register']}")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
