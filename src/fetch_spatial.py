"""Fetch the open Woodland Carbon Code spatial dataset (the map side).

Source: Forest Research / Scottish Forestry, hosted ArcGIS FeatureServer.
Licence: Open Government Licence v3.0.  CRS: EPSG:27700 (OSGB36 / British National Grid).

  https://services9.arcgis.com/RCPJF8Z8BrfjscvL/arcgis/rest/services/
      Woodland_Carbon_Code_Projects_Read_Only_View/FeatureServer/0

Paginates with resultOffset (server maxRecordCount is 2000) and writes GeoJSON-ish
records with native-CRS geometry preserved, so areas can be recomputed from geometry
rather than trusted from the published Area_Ha attribute.

Output: data/raw/wcc_spatial.json
"""

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

SERVICE = (
    "https://services9.arcgis.com/RCPJF8Z8BrfjscvL/arcgis/rest/services/"
    "Woodland_Carbon_Code_Projects_Read_Only_View/FeatureServer/0"
)
OUT = Path(__file__).resolve().parents[1] / "data" / "raw" / "wcc_spatial.json"
PAGE = 1000


def query(**params):
    params.setdefault("f", "json")
    url = f"{SERVICE}/query?{urlencode(params)}"
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=120, headers={"User-Agent": "eo-verifiability-standard/0.1"})
            r.raise_for_status()
            payload = r.json()
            if "error" in payload:
                raise RuntimeError(payload["error"])
            return payload
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                raise
            print(f"  retry {attempt + 1} after {exc}", file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def main() -> int:
    count = query(where="1=1", returnCountOnly="true")["count"]
    print(f"server reports {count} features")

    features, offset = [], 0
    while offset < count:
        page = query(
            where="1=1",
            outFields="*",
            returnGeometry="true",
            outSR=27700,
            resultOffset=offset,
            resultRecordCount=PAGE,
        )
        got = page.get("features", [])
        if not got:
            break
        features.extend(got)
        offset += len(got)
        print(f"  fetched {len(features)}/{count}")

    if len(features) != count:
        print(f"WARNING: fetched {len(features)} but server reported {count}", file=sys.stderr)

    meta = query(where="1=0", outFields="*")
    out = {
        "source_service": SERVICE,
        "licence": "Open Government Licence v3.0",
        "crs": "EPSG:27700",
        "server_reported_count": count,
        "fetched_count": len(features),
        "fields": [f["name"] for f in meta.get("fields", [])],
        "features": features,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out))
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
