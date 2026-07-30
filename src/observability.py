"""Observability: can a mapped parcel actually be OBSERVED by satellite EO?

Locatability (analyse_join.py) asks whether we know where the ground is.
Observability asks the next question: given that we know where it is, does usable
satellite imagery of that ground actually exist, at what cadence?

We query the free, no-auth Element 84 Earth Search STAC API for Sentinel-2 L2A scenes
intersecting each sampled parcel over a 12-month window, and count acquisitions under a
cloud-cover threshold. No pixels are downloaded; scene metadata is sufficient to answer
"how many usable looks per year does this parcel get".

This is a real EO computation against real Sentinel-2 catalogue metadata.

Output: data/derived/observability.json
"""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

import requests
from pyproj import Transformer
from shapely.geometry import Polygon, MultiPolygon

ROOT = Path(__file__).resolve().parents[1]
SPA = ROOT / "data" / "raw" / "wcc_spatial.json"
OUT = ROOT / "data" / "derived" / "observability.json"

STAC = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
TRANSFORMER = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)


def esri_to_shapely(geom):
    rings = geom.get("rings") or []
    polys = []
    for ring in rings:
        if len(ring) < 4:
            continue
        s = 0.0
        for i in range(len(ring) - 1):
            s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
        if s > 0:  # hole
            continue
        p = Polygon(ring)
        if not p.is_valid:
            p = p.buffer(0)
        if not p.is_empty:
            polys.append(p)
    if not polys:
        return None
    return MultiPolygon(polys) if len(polys) > 1 else polys[0]


def bbox_wgs84(geom_bng):
    minx, miny, maxx, maxy = geom_bng.bounds
    lon1, lat1 = TRANSFORMER.transform(minx, miny)
    lon2, lat2 = TRANSFORMER.transform(maxx, maxy)
    return [min(lon1, lon2), min(lat1, lat2), max(lon1, lon2), max(lat1, lat2)]


def search_scenes(bbox, start, end, session):
    """Return (scenes, matched) where scenes is a deduplicated list of
    (scene_id, datetime, cloud_cover) for Sentinel-2 L2A over bbox.

    Earth Search v1 paginates via a `next` link whose `body` must be POSTed verbatim
    (the pagination key is "next", not "token"). Scenes are deduplicated by STAC id
    as a belt-and-braces guard against pagination faults: if paging ever loops, the
    dedup keeps the count honest instead of silently multiplying it.
    """
    body = {
        "collections": [COLLECTION],
        "bbox": bbox,
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": 100,
    }
    seen, matched = {}, None
    for _ in range(50):  # page guard
        r = session.post(STAC, json=body, timeout=90)
        r.raise_for_status()
        payload = r.json()
        if matched is None:
            matched = (payload.get("context") or {}).get("matched")
        for feat in payload.get("features", []):
            props = feat.get("properties", {})
            seen[feat["id"]] = (feat["id"], props.get("datetime"), props.get("eo:cloud_cover"))
        nxt = next((l for l in payload.get("links", []) if l.get("rel") == "next"), None)
        if not nxt or not nxt.get("body"):
            break
        body = nxt["body"]
    return list(seen.values()), matched


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=40, help="parcels to sample")
    ap.add_argument("--start", default="2025-04-01")
    ap.add_argument("--end", default="2026-03-31")
    ap.add_argument("--cloud", type=float, default=20.0, help="max cloud cover %% for a usable look")
    ap.add_argument("--seed", type=int, default=20260730)
    args = ap.parse_args()

    spa = json.loads(SPA.read_text())
    feats = [f for f in spa["features"] if (f["attributes"].get("Project_status") or "") in ("Validated", "Verified")]

    # stratify by country so Scotland does not dominate the sample
    by_country = {}
    for f in feats:
        by_country.setdefault(f["attributes"].get("Country"), []).append(f)
    rng = random.Random(args.seed)
    per = max(1, args.sample // max(1, len(by_country)))
    sample = []
    for country, group in sorted(by_country.items()):
        sample.extend(rng.sample(group, min(per, len(group))))

    print(f"sampling {len(sample)} parcels across {len(by_country)} countries")
    print(f"window {args.start} to {args.end}, usable look = cloud cover < {args.cloud}%\n")

    session = requests.Session()
    session.headers["User-Agent"] = "eo-verifiability-standard/0.1"

    records = []
    for i, f in enumerate(sample, 1):
        a = f["attributes"]
        g = esri_to_shapely(f.get("geometry") or {})
        if g is None:
            continue
        bbox = bbox_wgs84(g)
        try:
            scenes, matched = search_scenes(bbox, args.start, args.end, session)
        except Exception as exc:  # noqa: BLE001
            print(f"  [{i}/{len(sample)}] {a.get('Project_ID')} FAILED: {exc}", file=sys.stderr)
            continue
        if matched is not None and len(scenes) != matched:
            print(
                f"    NOTE {a.get('Project_ID')}: fetched {len(scenes)} distinct scenes but "
                f"API matched={matched}",
                file=sys.stderr,
            )
        usable = [s for s in scenes if s[2] is not None and s[2] < args.cloud]
        months = sorted({s[1][:7] for s in usable})
        rec = {
            "project_id": a.get("Project_ID"),
            "country": a.get("Country"),
            "status": a.get("Project_status"),
            "area_ha": a.get("Area_Ha"),
            "bbox_wgs84": [round(v, 5) for v in bbox],
            "scenes_matched_api": matched,
            "scenes_distinct": len(scenes),
            "scenes_usable": len(usable),
            "distinct_months_with_usable_look": len(months),
            "months": months,
        }
        records.append(rec)
        print(
            f"  [{i}/{len(sample)}] {a.get('Country'):<17} {a.get('Project_ID'):<12} "
            f"{(a.get('Area_Ha') or 0):7.1f} ha  scenes={len(scenes):>4} usable={len(usable):>4} "
            f"months={len(months):>2}/12"
        )

    if not records:
        print("no records produced", file=sys.stderr)
        return 1

    by_c = {}
    for r in records:
        by_c.setdefault(r["country"], []).append(r)

    summary = {}
    for c, rs in sorted(by_c.items()):
        n = len(rs)
        summary[c] = {
            "parcels": n,
            "mean_usable_scenes": round(sum(r["scenes_usable"] for r in rs) / n, 1),
            "mean_months_covered": round(sum(r["distinct_months_with_usable_look"] for r in rs) / n, 1),
            "parcels_with_fewer_than_4_months": sum(1 for r in rs if r["distinct_months_with_usable_look"] < 4),
        }

    all_months = Counter()
    for r in records:
        for m in r["months"]:
            all_months[m[5:]] += 1

    result = {
        "stac_api": STAC,
        "collection": COLLECTION,
        "window": {"start": args.start, "end": args.end},
        "usable_look_definition": f"eo:cloud_cover < {args.cloud}",
        "sample_seed": args.seed,
        "parcels_sampled": len(records),
        "by_country": summary,
        "usable_looks_by_calendar_month": dict(sorted(all_months.items())),
        "records": records,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))

    print("\n--- observability summary ---")
    for c, s in summary.items():
        print(
            f"  {c:<18} n={s['parcels']:<3} mean usable scenes={s['mean_usable_scenes']:>6} "
            f"mean months covered={s['mean_months_covered']:>4}/12  "
            f"parcels with <4 months: {s['parcels_with_fewer_than_4_months']}"
        )
    print("\n  usable looks by calendar month (all parcels):")
    for m, n in sorted(all_months.items()):
        print(f"    {m}: {'#' * min(n, 60)} {n}")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
