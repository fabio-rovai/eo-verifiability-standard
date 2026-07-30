"""Fetch the Woodland Carbon Code published statistics (the register side).

Source: https://www.woodlandcarboncode.org.uk/statistics  (interim statistics tables)

We parse the two published tables we need:
  - "Number of projects on UK Land Carbon Registry"
  - "Area of projects on UK Land Carbon Registry"

Output: data/raw/wcc_register_statistics.json

Every number written out is scraped from the published page. Nothing is estimated.
"""

import json
import re
import sys
from html import unescape
from pathlib import Path

import requests

URL = "https://www.woodlandcarboncode.org.uk/statistics"
OUT = Path(__file__).resolve().parents[1] / "data" / "raw" / "wcc_register_statistics.json"

STATUSES = [
    "Under development",
    "Validated only",
    "Verified at year 5",
    "Self-assessed at year 15",
    "Total validated",
    "All projects",
]
COUNTRIES = ["England", "Wales", "Scotland", "Northern Ireland", "UK"]


def strip_html(html: str) -> str:
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", html)
    text = unescape(text)
    return re.sub(r"[ \t ]+", " ", text)


def num(tok: str) -> float:
    return float(tok.replace(",", ""))


def parse_block(text: str, anchor: str) -> dict:
    """Pull the status rows that follow `anchor` in the flattened page text."""
    i = text.find(anchor)
    if i < 0:
        raise SystemExit(f"anchor not found: {anchor!r}")
    window = text[i : i + 2000]
    out = {}
    for status in STATUSES:
        m = re.search(re.escape(status) + r"((?:\s+[\d,]+(?:\.\d+)?){5})", window)
        if not m:
            continue
        vals = [num(v) for v in m.group(1).split()]
        out[status] = dict(zip(COUNTRIES, vals))
    return out


def main() -> int:
    resp = requests.get(URL, timeout=60, headers={"User-Agent": "eo-verifiability-standard/0.1"})
    resp.raise_for_status()
    text = strip_html(resp.text)

    vintage = None
    m = re.search(r"provide data on Woodland Carbon Code projects up to ([0-9]{1,2} \w+ [0-9]{4})", text)
    if m:
        vintage = m.group(1)

    data = {
        "source_url": URL,
        "source_type": "published_statistics_table",
        "vintage_statement": vintage,
        "projects": parse_block(text, "Number of projects on UK Land Carbon Registry"),
        "area_ha": parse_block(text, "Area of projects on UK Land Carbon Registry"),
    }

    missing = [k for k in ("projects", "area_ha") if not data[k]]
    if missing:
        raise SystemExit(f"failed to parse tables: {missing}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=2))
    print(f"wrote {OUT}")
    print(f"  vintage: {vintage}")
    print(f"  projects, all: {data['projects'].get('All projects')}")
    print(f"  area ha, all:  {data['area_ha'].get('All projects')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
