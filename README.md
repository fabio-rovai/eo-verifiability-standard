# EO Verifiability Standard

[![Sponsor](https://img.shields.io/github/sponsors/fabio-rovai?label=Sponsor&logo=GitHub%20Sponsors&logoColor=EA4AAA&color=EA4AAA)](https://github.com/sponsors/fabio-rovai)

**Can a nature-finance unit be verified from space?**

A machine-checkable standard for the three things that must hold before satellite Earth
observation can verify a woodland carbon unit, a peatland carbon unit, a biodiversity net
gain unit, or any other payment-on-outcome environmental instrument:

**The problem is a crosswalk failure.** Three systems describe the same carbon unit and none
can be joined to the others: the **scheme register**, which issues units; the **spatial
dataset**, which holds boundaries; and the **EO catalogue**, which holds the imagery.

| | Failure point | The question |
|---|---|---|
| **L1-L4** | **Locatability** | Do we know where the ground is? |
| **O1-O3** | **Observability** | Can a sensor see that ground, at the cadence the scheme requires? |
| **A1-A4** | **Attributability** | Does the observation attach to the unit that was actually sold? |
| **C1-C2** | **Corroboration** | Does the imagery itself agree the boundary is what it claims? |

Thirteen SHACL rules. Every rule has a negative test case asserting it fires. A check that
cannot fail is not evidence.

---

## The headline finding

**1,262 of 2,347 registered UK Woodland Carbon Code projects (53.8%) have no published
boundary. They cannot be verified from satellite EO, because they cannot be located.**

Computed from two authoritative public sources, both fetched by scripts in this repository:

- **The register.** Woodland Carbon Code published statistics, "up to 31 March 2026":
  2,347 projects, 109,266 ha, 32.2 Mt CO2e projected.
- **The map.** The open spatial dataset (Forest Research / Scottish Forestry, Open
  Government Licence v3.0, EPSG:27700): 2,761 polygons resolving to **1,085 distinct
  Project_IDs**, 90,536 ha.

| | Registered projects | With a boundary | Unmapped | % unmapped | Registered ha | Mapped ha | % area unmapped |
|---|---|---|---|---|---|---|---|
| England | 1,001 | 340 | 661 | **66.0%** | 15,094 | 8,941 | 40.8% |
| Wales | 260 | 89 | 171 | **65.8%** | 3,661 | 3,002 | 18.0% |
| Scotland | 971 | 631 | 340 | 35.0% | 89,394 | 78,136 | 12.6% |
| Northern Ireland | 115 | 25 | 90 | **78.3%** | 1,117 | 456 | 59.2% |
| **UK** | **2,347** | **1,085** | **1,262** | **53.8%** | **109,266** | **90,536** | **17.1%** |

### The gap is concentrated in small projects

By area only 17.1% is unmapped; by project count 53.8% is. Both numbers are true and the
divergence is the point. Mapped projects average **83.4 ha**; unmapped projects average
**14.8 ha**. Large schemes get boundaries. Small ones do not.

That is the wrong way round for assurance. Smallholder and farm-scale woodland creation is
where additionality and permanence risk is highest, and where per-hectare monitoring cost is
worst, so it is exactly the cohort that most needs cheap satellite verification. It is the
cohort that cannot receive it.

### Two further defects

**The status vocabularies do not crosswalk.** The register uses Under development /
Validated only / Verified at year 5 / Self-assessed at year 15. The map uses Under
Development / Validated / Verified / **Not Delivered** / **Pending Review - Validation
(Participant)**. The last two have no register counterpart. Rule A2 fires on **17 projects**
whose lifecycle state cannot be reconciled between the two datasets.

**Boundaries are interpreted, not asserted.** From the publisher's own lineage statement:
> "The data capture is based on maps or shapefiles supplied by applicants for the Woodland
> Carbon Code. The maps are digitised by the Woodland Carbon Code team, who interpret the
> woodland creation boundaries using Ordnance Survey MasterMap, aerial photography,
> available grant scheme data and other relevant datasets as guidance."

The boundary against which any satellite observation would be judged is a third-party
interpretation. The schema publishes no per-feature confidence or derivation attribute. Under
this standard that is a **declarable unknown** (`eovs:Declared`), which conforms. Silent
omission does not.

## The honest negative result

**Observability is not the binding constraint. Locatability is.**

We measured real Sentinel-2 L2A availability over **60 parcels**, 15 in each nation, using
the Element 84 Earth Search STAC API, for the 12 months to 31 March 2026, counting
acquisitions with `eo:cloud_cover < 20`.

| Country | Parcels | Mean usable looks/yr | Mean months covered | Parcels with < 4 months |
|---|---|---|---|---|
| England | 15 | 33.5 | 9.5 / 12 | 0 |
| Wales | 15 | 33.1 | 7.7 / 12 | 0 |
| Scotland | 15 | 28.9 | 8.4 / 12 | 0 |
| Northern Ireland | 15 | 26.2 | 8.3 / 12 | 0 |

Individual parcels range from 8 to 97 usable looks. Every sampled parcel had usable imagery
in at least six months of the year. Scotland is the
cloudiest and England the clearest, as expected. **The satellites are not the problem.** Free,
public, 10 m imagery already observes UK woodland carbon projects roughly twice a month. The
constraint is that for more than half of registered projects there is no boundary to point
the imagery at.

## Corroboration: reading the pixels, not just the catalogue

C1-C2 consume a measurement made from the rasters themselves. For a stratified sample of
validated and verified parcels we take the published boundary, reproject it into the scene
CRS, do a windowed read of Sentinel-2 B04 and B08 from the Cloud Optimised GeoTIFFs, handle
the baseline 04.00 BOA offset, and compare mean NDVI **inside** the boundary against a 100 m
ring **outside** it.

**15 parcels, 48,187 pixels, 12 distinct scenes, two UTM zones, May to July 2025.**

| Result | Parcels | Share |
|---|---|---|
| Clearly greener inside (delta > 0.10) | 2 | 13% |
| Modestly greener inside (0.02 to 0.10) | 7 | 47% |
| Indistinguishable (abs delta < 0.02) | 4 | 27% |
| Greener **outside** than inside | 2 | 13% |

Mean delta NDVI **0.041**, median 0.0297, sd 0.0935.
By nation: England +0.096, Northern Ireland +0.043, Wales +0.035, **Scotland +0.006**.

**6 of 15 parcels are not meaningfully greener than the land around them.**

**This is not evidence of wrongdoing, and the standard says so in the vocabulary.** Young
planting, already-vegetated uplands, boundary generalisation and early-season acquisition all
suppress contrast. The correct conclusion is narrower and more useful: **a greenness check
alone cannot corroborate a woodland carbon unit.** That is precisely why the semantic layer
matters. Rule **C2** exists to stop a weak contrast being reported as if it corroborated
anything: if the contrast is at or below the discrimination threshold, the record must
declare `eovs:NotDiscriminating` or `eovs:Inconclusive`. Silence fails; an honest
"the imagery does not settle this" conforms.

## Reproduce it

```bash
python3.11 -m venv .venv
./.venv/bin/pip install requests rdflib pyshacl shapely pyproj pytest

./.venv/bin/python src/fetch_register.py     # scrape WCC published statistics
./.venv/bin/python src/fetch_spatial.py      # pull 2,761 polygons from the live FeatureServer
./.venv/bin/python src/analyse_join.py       # the locatability finding
./.venv/bin/python src/observability.py --sample 60   # real Sentinel-2 catalogue query
./.venv/bin/python src/apply_standard.py     # SHACL conformance over the real data
./.venv/bin/python src/boundary_corroboration.py --sample 32 --cloud 25   # pixel-level NDVI
./.venv/bin/python -m pytest tests/ -q       # 17 tests: every rule fires on its negative case
```

`data/raw/` is not committed (53 MB); the fetch scripts regenerate it. `data/derived/`
holds the computed results.

## What is verified, and what is not

- **Verified.** Polygon geometry is internally consistent: area recomputed from geometry
  differs from the published `Area_Ha` by **-0.21%** across 2,761 features, with zero null
  Project_IDs and zero unparseable geometries. The register table self-reconciles
  (1,440 + 907 = 2,347 projects; 63,799 + 45,467 = 109,266 ha).
- **Not verified.** The register is published only as aggregate statistics, not as a bulk
  per-project download. The 1,262 unmapped projects are therefore **counted, not
  enumerated**: we cannot name them. `apply_standard.py` instantiates only the 1,085
  mapped projects and reports the rest at population level.
- **Vintage mismatch.** Register figures are to 31 March 2026; the spatial layer was queried
  30 July 2026 and refreshes quarterly. Some part of the gap may be timing rather than
  absence. This cannot be resolved from public data alone.
- **O1 count is a sampling artefact, not a finding.** `apply_standard.py` reports O1
  violations simply because observability was measured for a sample, not all 1,085 projects. It is not
  evidence that those parcels are unobservable.
- **Group projects.** `Group_ID` / `Group_name` may allow one registration to map to many
  polygons or the reverse. Quantifying this needs the register's group structure, which is
  not published.

## Falsifiability

If Forest Research publishes the missing boundaries, or a project-to-polygon crosswalk, or a
per-feature provenance attribute, the numbers move and the checks re-run. That is the
intended outcome. This is a standard for measuring a gap, not an argument that the gap is
permanent.

## Prior art in this line of work

This transplants the three-failure-point structure of the
[Parametric Payout Assurance Standard](https://github.com/fabio-rovai/payout-assurance-standard)
from index insurance to nature finance. There, the differentiated contribution was
**pre-event payability**: checking that a payout could physically reach a named household
before the event, rather than auditing the payout afterwards. Here the equivalent is
**locatability**: checking that a unit's ground can be found before anyone tries to measure
carbon on it.

The reusable thesis in both: **assurance belongs on the payer, and must be machine-checkable
from what is already published.** Nothing new is asked of the landowner.

## Licence

Standard and documentation: **CC BY 4.0**. Code: **Apache-2.0**.

Source data is Crown copyright / Open Government Licence v3.0 (spatial dataset) and
Woodland Carbon Code published statistics. Neither is redistributed here; the fetch scripts
retrieve them from source.

---

## Sponsor

If this work is useful to you, you can support its continued development through [GitHub Sponsors](https://github.com/sponsors/fabio-rovai).
