"""Boundary corroboration: does the imagery agree that the mapped parcel is woodland?

Locatability asks whether a boundary exists. Observability asks whether a sensor can see it.
This asks the next question, which is the attributability leg: given a published boundary,
does Sentinel-2 actually show something different inside it from the land immediately
outside it?

Method, per parcel:
  1. take the published boundary (EPSG:27700) and reproject to the scene CRS
  2. pick the least-cloudy Sentinel-2 L2A scene in a growing-season window
  3. windowed read of B04 (red) and B08 (NIR) from the Cloud Optimised GeoTIFFs
  4. NDVI = (NIR - RED) / (NIR + RED), with the baseline 04.00 BOA offset handled
  5. compare mean NDVI INSIDE the polygon against a ring OUTSIDE it
  6. report delta NDVI

This is pixel-level processing, not catalogue metadata: it reads the rasters.

A parcel whose interior is indistinguishable from its surroundings is not corroborated by
observation. That is not proof the project is wrong: young planting, mixed land cover and
boundary generalisation all produce small deltas. It is a screening signal, and it is
exactly the signal a buyer of a carbon unit currently has no way to obtain.

Output: data/derived/boundary_corroboration.json
"""

import argparse
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import rasterio
import requests
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds
from pyproj import Transformer
from shapely.geometry import Polygon, MultiPolygon, mapping
from shapely.ops import transform as shp_transform

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "3")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "1")

ROOT = Path(__file__).resolve().parents[1]
SPA = ROOT / "data" / "raw" / "wcc_spatial.json"
OUT = ROOT / "data" / "derived" / "boundary_corroboration.json"
STAC = "https://earth-search.aws.element84.com/v1/search"

# Sentinel-2 processing baseline 04.00 (from 2022-01-25) adds a +1000 DN offset to BOA
# reflectance. NDVI is a ratio, so failing to remove it biases the result.
BOA_OFFSET_FROM = "2022-01-25"


def esri_to_shapely(geom):
    rings = geom.get("rings") or []
    polys, holes = [], []
    for ring in rings:
        if len(ring) < 4:
            continue
        s = 0.0
        for i in range(len(ring) - 1):
            s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
        p = Polygon(ring)
        if not p.is_valid:
            p = p.buffer(0)
        if p.is_empty:
            continue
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


def pick_scene(bbox, start, end, session, max_cloud):
    body = {
        "collections": ["sentinel-2-l2a"],
        "bbox": bbox,
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": max_cloud}},
        "limit": 100,
    }
    best = None
    for _ in range(5):
        r = session.post(STAC, json=body, timeout=90)
        r.raise_for_status()
        payload = r.json()
        for f in payload.get("features", []):
            cc = f["properties"].get("eo:cloud_cover")
            if cc is None:
                continue
            if best is None or cc < best["properties"]["eo:cloud_cover"]:
                best = f
        nxt = next((l for l in payload.get("links", []) if l.get("rel") == "next"), None)
        if not nxt or not nxt.get("body"):
            break
        body = nxt["body"]
    return best


def href(item, band):
    a = item["assets"].get(band) or {}
    h = a.get("href", "")
    if h.startswith("s3://"):
        h = h.replace("s3://sentinel-cogs/", "https://sentinel-cogs.s3.us-west-2.amazonaws.com/")
    return h


def read_ndvi(item, geom_bng, ring_m):
    """Return (ndvi_inside_mean, ndvi_outside_mean, n_in, n_out, scene_crs)."""
    red_url, nir_url = href(item, "red"), href(item, "nir")
    if not red_url or not nir_url:
        return None

    with rasterio.open(red_url) as src:
        crs = src.crs
        to_scene = Transformer.from_crs("EPSG:27700", crs.to_string(), always_xy=True).transform
        geom = shp_transform(to_scene, geom_bng)
        ring = geom.buffer(ring_m).difference(geom)
        minx, miny, maxx, maxy = ring.bounds
        win = from_bounds(minx, miny, maxx, maxy, src.transform)
        red = src.read(1, window=win).astype("float32")
        tr = src.window_transform(win)

    with rasterio.open(nir_url) as src2:
        nir = src2.read(1, window=win).astype("float32")

    if red.size == 0 or nir.size == 0 or red.shape != nir.shape:
        return None

    if item["properties"].get("datetime", "")[:10] >= BOA_OFFSET_FROM:
        red -= 1000.0
        nir -= 1000.0
    red[red <= 0] = np.nan
    nir[nir <= 0] = np.nan

    ndvi = (nir - red) / (nir + red)

    inside = ~geometry_mask([mapping(geom)], out_shape=ndvi.shape, transform=tr, invert=False)
    outside = ~geometry_mask([mapping(ring)], out_shape=ndvi.shape, transform=tr, invert=False)

    vin, vout = ndvi[inside], ndvi[outside]
    vin, vout = vin[~np.isnan(vin)], vout[~np.isnan(vout)]
    if vin.size < 10 or vout.size < 10:
        return None
    return float(np.mean(vin)), float(np.mean(vout)), int(vin.size), int(vout.size), crs.to_string()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=25)
    ap.add_argument("--start", default="2025-05-01")
    ap.add_argument("--end", default="2025-09-15")
    ap.add_argument("--cloud", type=float, default=10.0)
    ap.add_argument("--ring", type=float, default=100.0, help="outside comparison ring, metres")
    ap.add_argument("--min-ha", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=20260731)
    args = ap.parse_args()

    spa = json.loads(SPA.read_text())
    feats = [
        f for f in spa["features"]
        if (f["attributes"].get("Project_status") or "") in ("Validated", "Verified")
        and (f["attributes"].get("Area_Ha") or 0) >= args.min_ha
    ]
    by_country = {}
    for f in feats:
        by_country.setdefault(f["attributes"].get("Country"), []).append(f)
    rng = random.Random(args.seed)
    per = max(1, args.sample // max(1, len(by_country)))
    sample = []
    for c, g in sorted(by_country.items()):
        sample.extend(rng.sample(g, min(per, len(g))))

    print(f"boundary corroboration: {len(sample)} parcels >= {args.min_ha} ha, "
          f"{args.start} to {args.end}, cloud < {args.cloud}%, ring {args.ring} m\n")

    session = requests.Session()
    session.headers["User-Agent"] = "eo-verifiability-standard/0.2"

    records, failed = [], 0
    tf = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    for i, f in enumerate(sample, 1):
        a = f["attributes"]
        g = esri_to_shapely(f.get("geometry") or {})
        if g is None:
            failed += 1
            continue
        minx, miny, maxx, maxy = g.bounds
        lon1, lat1 = tf.transform(minx, miny)
        lon2, lat2 = tf.transform(maxx, maxy)
        bbox = [min(lon1, lon2), min(lat1, lat2), max(lon1, lon2), max(lat1, lat2)]
        try:
            item = pick_scene(bbox, args.start, args.end, session, args.cloud)
            if item is None:
                print(f"  [{i}/{len(sample)}] {a.get('Project_ID')}: no scene under {args.cloud}% cloud")
                failed += 1
                continue
            res = read_ndvi(item, g, args.ring)
        except Exception as exc:  # noqa: BLE001
            print(f"  [{i}/{len(sample)}] {a.get('Project_ID')} FAILED: {exc}", file=sys.stderr)
            failed += 1
            continue
        if res is None:
            failed += 1
            continue
        m_in, m_out, n_in, n_out, crs = res
        rec = {
            "project_id": a.get("Project_ID"),
            "country": a.get("Country"),
            "status": a.get("Project_status"),
            "area_ha": a.get("Area_Ha"),
            "scene": item["id"],
            "scene_date": item["properties"]["datetime"][:10],
            "scene_cloud": item["properties"].get("eo:cloud_cover"),
            "scene_crs": crs,
            "ndvi_inside": round(m_in, 4),
            "ndvi_outside": round(m_out, 4),
            "delta_ndvi": round(m_in - m_out, 4),
            "pixels_inside": n_in,
            "pixels_outside": n_out,
        }
        records.append(rec)
        print(f"  [{i}/{len(sample)}] {a.get('Country'):<17}{a.get('Project_ID'):<16}"
              f"{(a.get('Area_Ha') or 0):7.1f} ha  in={m_in:+.3f} out={m_out:+.3f} "
              f"delta={m_in - m_out:+.3f}  ({n_in} px)")

    if not records:
        print("no records", file=sys.stderr)
        return 1

    d = np.array([r["delta_ndvi"] for r in records])
    summary = {
        "parcels_measured": len(records),
        "parcels_failed": failed,
        "delta_ndvi_mean": round(float(d.mean()), 4),
        "delta_ndvi_median": round(float(np.median(d)), 4),
        "delta_ndvi_sd": round(float(d.std(ddof=1)), 4) if len(d) > 1 else None,
        "parcels_indistinguishable_abs_delta_lt_0.02": int((np.abs(d) < 0.02).sum()),
        "parcels_greener_inside": int((d > 0).sum()),
        "parcels_greener_outside": int((d < 0).sum()),
        "total_pixels_read": int(sum(r["pixels_inside"] + r["pixels_outside"] for r in records)),
    }
    result = {
        "method": "windowed COG read of Sentinel-2 L2A B04/B08; NDVI inside polygon vs outside ring",
        "boa_offset_handled": True,
        "window": {"start": args.start, "end": args.end},
        "max_cloud_cover": args.cloud,
        "ring_metres": args.ring,
        "min_area_ha": args.min_ha,
        "seed": args.seed,
        "summary": summary,
        "records": records,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2))

    print("\n--- summary ---")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
