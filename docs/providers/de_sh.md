# Germany (Schleswig-Holstein): LfU SH Pegel

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_sh` |
| Country | Germany (Schleswig-Holstein) |
| Published by | Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH) |
| Read from | Static observation CSVs (`hsi-sh.de/pegel/download/`), indexed via the Schleswig-Holstein Open Data portal (`opendata.schleswig-holstein.de`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 514 state gauges (735 station-quantity pairs: 221 discharge, 514 stage). Availability depends on station, quantity, and period |
| Station metadata | Station name, water-body name, drainage area (`km²`), and extra operational, waterway, and verbatim gauge-zero attributes (`rr.metadata_fields("de_sh")`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit on `hsi-sh.de` (`/robots.txt` returns HTTP 404); `opendata.schleswig-holstein.de` declares `Crawl-delay: 10` for catalogue capture. Inspect with `rr.policy("de_sh")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.de) (`LfU-SH`) for CKAN `Pegel` datasets and observation CSVs; [Datenlizenz Deutschland Namensnennung 2.0](https://www.govdata.de/dl-de/by-2-0) (`dl-by-de/2.0`, `LLUR-SH`) for the frozen 2020-01-22 predecessor `pegel-stammdaten` supplement (465/514 stations) |
| Agency documentation | [Schleswig-Holstein Open Data (LfU Pegel)](https://opendata.schleswig-holstein.de/dataset?organization=lfu&tags=Pegel), [Abfluss schema](https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json), [Wasserstand schema](https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json), [Hochwasser-Sturmflut-Information SH (HSI)](https://hsi-sh.de/) |

Retrieve five days of daily mean discharge at station `114069`, Treia on the Treene:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_sh",
    station="114069",
    quantity="discharge",
)

result = rr.fetch(selection, start="2024-01-01", end="2024-01-05", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,unknown,23.694,m3/s
2024-01-02T00:00:00.000000,unknown,22.977,m3/s
2024-01-03T00:00:00.000000,unknown,36.763,m3/s
2024-01-04T00:00:00.000000,unknown,45.959,m3/s
2024-01-05T00:00:00.000000,unknown,33.681,m3/s
5
[('info', 'provenance.license_not_established'), ('info', 'provenance.citation_not_established')]
```

The request returned five daily mean discharge values in `m3/s`. The
`time_zone` column is `"unknown"` because LfU SH's discharge CSV schema omits a
time zone. The two informational issues (`provenance.license_not_established` and
`provenance.citation_not_established`) reflect that `de_sh` combines two open
licences across its catalogue and omits the `license` and `citation` keys from
`rr.describe("de_sh")` (`result.provenance.license` and
`result.provenance.citation` are `None`); they do not indicate a retrieval
failure. `cache="bypass"`
queries `hsi-sh.de` directly without reading or writing a local cache. This output
was checked on 2026-12-31 against a retained response; a successful example does
not guarantee continuous coverage at other dates or stations. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH, formerly LLUR)
publishes Schleswig-Holstein's state gauging datasets through the Schleswig-Holstein
Open Data portal (`opendata.schleswig-holstein.de`, CKAN organization `lfu`, tag
`Pegel`). Each CKAN dataset links directly to static observation CSVs at
`https://hsi-sh.de/pegel/download/{mstnr}_{q|w}_messwerte.csv`, accompanied by
official Frictionless table schemas (`pegel-abfluss.json` and
`pegel-wasserstand.json`). No credentials or API key are required.

Station identifiers (`station_id`) use Schleswig-Holstein's 6-digit numeric gauge
code (`mstnr`, such as `"114069"` for *Treia*). Native coordinates come directly
from CKAN `extras.spatial` in WGS84 (`EPSG:4326`), so RivRetrieve performs no
coordinate reprojection. Station `114511` (*Bottschlotter See*) publishes a
Null-Island `(0.0, 0.0)` sentinel in CKAN, so RivRetrieve masks its `latitude` and
`longitude` to null and sets `crs="unknown"`.

The packaged catalogue holds 514 state gauges (221 with discharge and 514 with
stage, totaling 735 station-quantity pairs) after metadata-only exclusion of 106
explicitly marine-tagged stations (103 tagged `Nordsee`, including `111091` via
the predecessor LLUR supplement, plus 3 tagged `Salzwasserbiotop Beltringharde`).
The retained catalogue covers inland rivers, canals, *Binnenpegel*, estuarine
river gauges, inland lakes, and coastal lagoons that carry no `Nordsee` tag.

`de_sh` overlaps [`de_niwis`](de_niwis.md) on 7 curated `DESH` gauges (`114064`,
`114068`, `114069`, `114075`, `114105`, `114314`, and `114333`) and has zero
station overlap with [`de_pegelonline`](de_pegelonline.md), which covers federal
waterways operated by WSV.

Unlisted `hsi-sh.de` portal routes (`hsidata/`, `hsidatajahr/`, and `stamm_csv/`)
fall under the restrictive [HSI Impressum](https://hsi-sh.de/impressum.html)
(non-commercial use, no modification) and are excluded from `de_sh`.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `abfluss` / `mw` | `P1D` | Mean | `m3/s` | `m3/s` |
| `discharge` | `abfluss` / `ew` | Unknown | Unknown | `m3/s` | `m3/s` |
| `stage` | `wasserstand` / `mw` | `P1D` | Mean | `cm` | `m` |
| `stage` | `wasserstand` / `ew` | Unknown | Unknown | `cm` | `m` |
| `stage` | `wasserstand` / `thw` | Unknown | Maximum | `cm` | `m` |
| `stage` | `wasserstand` / `tlw` | Unknown | Minimum | `cm` | `m` |

Each CSV carries a `valueType` column (`mw` daily mean, `ew` single reading,
`thw` tidal high water, `tlw` tidal low water) that can contain multiple variants
in the same station file. Because `valueType` is discovered from the downloaded CSV
rather than listed in the CKAN catalogue, offline `rr.series(selection)` displays
product-level placeholders (`published_id` is `None`), and concrete variants appear
in `rr.series(result)` after `rr.fetch(...)` for filtering with
`rr.pick(result, variant=...)`. Although LfU SH's Frictionless schema and
RivRetrieve's parser admit all four `valueType` codes for both CSV families,
retained discharge captures contained `mw` daily means, while tidal `thw` and
`tlw` extremes occur on tidal stage gauges.

RivRetrieve keeps discharge in cubic metres per second (`m3/s`) and converts stage
from centimetres (`cm`) to metres (`m`, divided by 100).

Inspect available series placeholders, station metadata, declared metadata fields,
and the request policy offline before fetching:

```python
treia = rr.find(provider="de_sh", station="114069")

series_table = rr.series(treia).select(
    "published_id", "quantity", "frequency", "statistic", "source_unit", "unit"
)
station_info = rr.metadata(treia, extra=True).select(
    "station_name", "water_body_name", "drainage_area_km2", "pnp", "betriebsstatus"
)
metadata_schema = rr.metadata_fields("de_sh")
request_policy = rr.policy("de_sh")
```

Two stage-elevation caveats matter when interpreting `de_sh` data:

- **Stage observation vertical reference:** Stage series leave `vertical_reference`
  and `vertical_datum` unset (`None`) because Schleswig-Holstein mixes centimetres
  above local gauge zero (*Pegelnullpunkt*, `PNP`) and centimetres above sea level
  across stations without a uniform machine-readable datum flag.
- **Station metadata `pnp` vs. core elevation:** Core `elevation_m` and
  `elevation_datum` are left null in `rr.metadata(...)` because the predecessor
  LLUR `pegel-stammdaten` table publishes neither a unit nor a vertical datum
  (`NHN` versus `NN`) for `pnp` and records `0.0` on 136 stations. RivRetrieve
  preserves `pnp` and `pnp_gueltig_ab` verbatim as extra fields in
  `rr.metadata(..., extra=True)`. Inspect all declared fields and source scopes
  with `rr.metadata_fields("de_sh")` or
  [Fields by provider](../station-metadata.md#fields-by-provider).

## Stage variants, source annotations, and time zones

Retrieve a historical stage window at station `114488` (*Poggensee*) spanning a
transition from `ew` single readings to `mw` daily means, pick the `mw` variant,
attach `wasserstand_status`, and convert timestamps to UTC:

```python
poggensee = rr.find(provider="de_sh", station="114488", quantity="stage")
stage_result = rr.fetch(poggensee, start="2016-01-01", end="2016-01-14", cache="bypass")

print(
    rr.series(stage_result)
    .select("variant", "frequency", "statistic", "source_unit", "unit")
    .write_csv(),
    end="",
)

daily_stage = rr.pick(stage_result, variant="mw")
print(
    daily_stage.to_polars(annotations=True)
    .select("time", "time_zone", "value", "unit", "wasserstand_status")
    .write_csv(),
    end="",
)

utc_stage = rr.to_utc(daily_stage)
print(utc_stage.data.select("time", "time_zone", "value", "unit").write_csv(), end="")
```

Output:

```text
variant,frequency,statistic,source_unit,unit
mw,P1D,mean,cm,m
ew,,,cm,m
time,time_zone,value,unit,wasserstand_status
2016-01-13T00:00:00.000000,+01:00,1.95,m,1
2016-01-14T00:00:00.000000,+01:00,1.92,m,1
time,time_zone,value,unit
2016-01-12T23:00:00.000000,+00:00,1.95,m
2016-01-13T23:00:00.000000,+00:00,1.92,m
```

- **Time zones:** Stage CSVs declare fixed Central European Time (`Zeit[MEZ]`,
  `+01:00` year-round with no daylight-saving shift), so `rr.to_utc(...)` shifts
  stage timestamps cleanly to `+00:00`. Discharge CSVs publish `Zeit` without a
  time zone, so `time_zone` stays `"unknown"` and calling `rr.to_utc(...)` on a
  discharge result raises `FatalContractError`.
- **Quality-assurance status annotations and unmeasured slots:** Both CSV families
  publish an integer status column (`abfluss_status` or `wasserstand_status`:
  `0` = *nicht qualitätsgesichert* / unverified, `1` = *qualitätsgesichert* /
  verified) alongside explicit `"null"` value slots. Static CSVs are re-exported
  daily and unverified `status=0` rows can be revised later. RivRetrieve omits
  `"null"` slots from `result.data` while preserving every measured and unmeasured
  slot in observation-annotation schemas `de_sh.abfluss_observations` and
  `de_sh.wasserstand_observations`:
  - `result.to_polars(annotations=True)` joins the status column onto measured rows.
  - `rr.annotations(result)` summarizes available annotation fields, including
    `unmeasured_count`.
  - `rr.annotations(result, schema="de_sh.wasserstand_observations")` (or
    `"de_sh.abfluss_observations"`) returns every slot, including unmeasured
    `"null"` rows (`measured=False`, such as `2026-12-04` at station `114488`).
- **Validation lag, unresolved tails, and missing files:** Active `abfluss` series
  depend on validated rating curves and frequently lag 1 to 9 years behind
  `wasserstand` or end at the last validated date. When a requested window extends
  past a lagging `abfluss` or retired (`stillgelegt`) gauge's last published row,
  RivRetrieve marks the uncovered tail as `unresolved` in `rr.series(result)`
  rather than caching it as permanently empty. If a station CSV returns HTTP 404,
  RivRetrieve reports a failed retrieval and does not cache an empty window.
- **Request policy:** `hsi-sh.de` returns HTTP 404 on `/robots.txt` and states no
  numeric rate limit for observation downloads; `opendata.schleswig-holstein.de`
  declares `Crawl-delay: 10` for catalogue capture. Inspect the active policy with
  `rr.policy("de_sh")` or see [Request policies](../request-policies.md).

## Terms and citation

`de_sh` combines two open German public-sector licences across its packaged
catalogue and runtime observations:

- **Creative Commons Attribution 4.0 International (`CC BY 4.0`, `LfU-SH`):**
  Applies to all LfU SH CKAN `Pegel` datasets (including `station_name`,
  `water_body_name`, `betriebsstatus`, `contact_name`, and `EPSG:4326`
  coordinates), the official Frictionless schemas, and the observation CSVs at
  `https://hsi-sh.de/pegel/download/` across all 514 stations. Attribution must
  credit `LfU-SH`, link to the licence, and indicate modifications.
- **Datenlizenz Deutschland Namensnennung 2.0 (`dl-by-de/2.0`, `LLUR-SH`):**
  Applies to the frozen 2020-01-22 predecessor `pegel-stammdaten` metadata table
  from Landesamt für Landwirtschaft, Umwelt und ländliche Räume (LLUR-SH), which
  supplies five supplementary attributes (`einzugsgebiet`, `gewaesserfolge`,
  `stillgelegtAm`, `pnp`, and `pnp_gueltig_ab`) on 465 of the 514 stations.
  Attribution must credit `LLUR-SH`, link to `dl-by-de/2.0`, and indicate changes.

Because two open licences apply across the catalogue and neither defines a single
fixed citation string, `rr.describe("de_sh")` omits the `license` and `citation`
keys (`result.provenance.license` and `result.provenance.citation` are `None`),
which triggers the two informational provenance issues on `rr.fetch(...)`.

Suggested citation composed by RivRetrieve (fill in the bracketed date):

> Landesamt für Umwelt des Landes Schleswig-Holstein (LfU-SH). Pegel Open Data
> (`https://opendata.schleswig-holstein.de/`, `https://hsi-sh.de/pegel/download/`),
> licensed under CC BY 4.0 (`https://creativecommons.org/licenses/by/4.0/`);
> supplementary station metadata from LLUR-SH (`pegel-stammdaten`, 2020-01-22),
> licensed under Datenlizenz Deutschland Namensnennung 2.0
> (`https://www.govdata.de/dl-de/by-2-0`). Accessed [YYYY-MM-DD]. Changes: stage
> converted from cm to m.

## Sources

- [Schleswig-Holstein Open Data portal, LfU Pegel datasets](https://opendata.schleswig-holstein.de/dataset?organization=lfu&tags=Pegel)
- [LfU SH Frictionless schema for discharge (`pegel-abfluss.json`)](https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json)
- [LfU SH Frictionless schema for stage (`pegel-wasserstand.json`)](https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json)
- [Hochwasser-Sturmflut-Information Schleswig-Holstein (HSI)](https://hsi-sh.de/)
- [HSI Impressum (exclusion boundary for unlisted portal routes)](https://hsi-sh.de/impressum.html)
- [Creative Commons Attribution 4.0 International (`CC BY 4.0`)](https://creativecommons.org/licenses/by/4.0/deed.de)
- [Datenlizenz Deutschland Namensnennung 2.0 (`dl-by-de/2.0`)](https://www.govdata.de/dl-de/by-2-0)
