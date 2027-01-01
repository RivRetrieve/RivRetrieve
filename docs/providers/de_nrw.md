# Germany (North Rhine-Westphalia): LANUK NRW OpenGeodata

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_nrw` |
| Country | Germany |
| Published by | Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW, formerly LANUV NRW until 1 April 2025) |
| Quantities | Checked sub-daily discharge and stage |
| Stations in the catalogue | 251 (all 251 with selectable checked series). Availability depends on period |
| Station metadata | Station name, catchment area (`km²`), and gauge-zero elevation (`m`, vertical datum unknown), plus nine extra attributes via `extra=True`. Inspect with `rr.metadata_fields("de_nrw")`; see [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit on `opengeodata.nrw.de` (bulk catchment-decade ZIP archives). Inspect with `rr.policy("de_nrw")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Access | Explicit 16-catchment LANUK NRW archive download, then local retrieval |
| Licence | Datenlizenz Deutschland – Zero – Version 2.0 (`dl-de/zero-2-0`); unrestricted reuse with no mandatory attribution. See [Terms and citation](#terms-and-citation) |
| Agency documentation | [OpenGeodata.NRW hydro archive](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/), [open.nrw discharge dataset](https://open.nrw/dataset/86fb0ea0-7f6e-462a-bad1-80496a5ac1ff), [open.nrw stage dataset](https://open.nrw/dataset/90dd4fb9-1182-455c-9154-ff465c1fe33d) |

First prepare the state archive. This transfers and compiles all 262 checked
catchment-decade ZIP archives across North Rhine-Westphalia's 16 river
catchments. Allow time and disk space for that operation; see
[Downloading the archive](#downloading-the-archive).

```python
import rivretrieve as rr

rr.download("de_nrw")
```

Then retrieve two days of checked stage and discharge at station
`2718193000100`, Ahrhütte-Neuhof on the Ahr:

```python
selection = rr.find(
    provider="de_nrw",
    station="2718193000100",
)

result = rr.fetch(
    selection, start="2024-01-01", end="2024-01-02", cache="bypass"
)

preview = (
    result.data.sort("unit", "time")
    .group_by("unit", maintain_order=True)
    .head(2)
    .select("time", "time_zone", "value", "unit")
)
print(preview.write_csv(float_precision=3), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,+01:00,0.312,m
2024-01-01T00:15:00.000000,+01:00,0.311,m
2024-01-01T00:15:00.000000,+01:00,1.664,m3/s
2024-01-01T00:30:00.000000,+01:00,1.668,m3/s
484
[('info', 'provenance.citation_not_established')]
```

The request returned 484 sub-daily rows across 1 and 2 January 2024 (both
endpoint dates included): stage converted from centimetres to metres (`m`) and
discharge in cubic metres per second (`m3/s`), all stamped at fixed Central
European Time (`+01:00`). The preview shows the first two rows for each unit
rounded to three decimal places.

No warning or error issues occurred. The single informational issue reports
that LANUK NRW prescribes no mandatory citation (`result.provenance.citation`
is `None`), consistent with `Datenlizenz Deutschland – Zero – Version 2.0`.
See [Terms and citation](#terms-and-citation).

For this bulk provider, `cache="bypass"` reads the compiled local store. This
example was checked against the 2026-12-31 OpenGeodata.NRW archive. A
successful example at one station and two-day window does not guarantee
continuous records at that gauge or statewide coverage. Run the snippets in
order in the same Python session, and see [Usage](../usage.md) for general
selection and result handling.

## Who measures, and who publishes

The *Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen* (LANUK NRW,
renamed from *Landesamt für Natur, Umwelt und Verbraucherschutz* / LANUV NRW
on 1 April 2025) operates North Rhine-Westphalia's state hydrometric network
and publishes checked surface-water archives anonymously through
[OpenGeodata.NRW](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/)
(hosted by IT.NRW). Older station metadata tables still display `LANUV` in
operator strings such as `LANUV, NRW`.

`de_nrw` reads the quality-checked (*geprüft*) `hydro/q/` discharge and
`hydro/w/` stage archives. Other folders published under
`oberflaechengewaesser/` fall outside this scope:

- **Excluded raw rolling data (`hygon/`):** LANUK NRW publishes unverified raw
  telemetry (*Hydrologische Rohdaten*) over a short rolling window (two months
  sub-daily and two years daily) without discharge. LANUK's `open.nrw`
  metadata warns that raw `hygon/` data may contain errors and gaps and are
  unsuitable for simulations, calculations, or analyses. `de_nrw` excludes
  `hygon/` completely.
- **Excluded non-hydrological and summary folders:** Bathing water, areal
  precipitation, derived flow statistics (`reg_abflusskennwerte`), water-body
  structure, and monitoring folders under `oberflaechengewaesser/` are
  excluded.

LANUK NRW releases checked stage archives with a delay of a few weeks to
months, and checked discharge archives after rating-curve verification (a few
months, longer at gauges affected by channel vegetation or backwater).

`de_nrw` complements the other German providers in RivRetrieve:

- [Germany (Nationwide): BfG / LAWA NIWIS (`de_niwis`)](de_niwis.md) carries
  daily means (`1991` to present) for 46 North Rhine-Westphalia gauges; 43 of
  those 46 match 13-digit station identifiers in `de_nrw` (the other three,
  `2787990000100`, `2788730000100`, and `9281700000200`, have no published CSVs
  in LANUK's `hydro/` archives).
- [Germany: PEGELONLINE (`de_pegelonline`)](de_pegelonline.md) provides
  rolling ~31-day sub-daily telemetry on WSV federal waterways running through
  North Rhine-Westphalia. Series remain separate across providers.

## Downloading the archive

`rr.download("de_nrw")` discovers every catchment-decade ZIP from
`hydro/q/index.json` and `hydro/w/index.json`, downloads all archives over
HTTPS with no credentials, and compiles them into one local observation store.
RivRetrieve never starts this download during `rr.fetch`. Without a compiled
store, retrieval returns an empty result with a `bulk.store_missing` warning
and an instruction to run `download`.

In the verified 2026-12-31 archive (refreshed upstream on 2026-12-25), the
262 compressed ZIP archives (130 discharge and 132 stage across 16 catchments)
totalled about 1.39 GiB across 338,049,145 observation rows. The compiled
local store occupied about 3.23 GB (236 annual Parquet partitions across 489
series), peak temporary disk usage during compilation reached about 8.51 GB,
and download plus compilation took about 55 minutes on the verification
machine. RivRetrieve checks for at least 12 GB of free working space before
downloading and compiling the store. Size and duration vary with archive
growth, network speed, and hardware.

Choose a cache location with `RIVRETRIEVE_CACHE_DIR` before preparing the
archive; see [cache configuration](../usage.md#cache-and-bulk-downloads).
After preparation, inspect the local store without downloading it again:

```python
status = rr.cache_status("de_nrw")

print(status.presence.value)
print(status.source_vintage)
```

Output for the verified copy:

```text
present
None
```

`status.source_vintage` remains `None` because OpenGeodata.NRW publishes
rolling per-file timestamps without a single dataset edition or release date.
RivRetrieve does not substitute HTTP timestamps, download dates, or latest
observation dates for an unestablished source vintage.

The same compiled copy serves later requests for all stations and periods.
Both `cache="bypass"` and `cache="reuse"` read it locally. `cache="refresh"`
is refused: run `rr.download("de_nrw")` explicitly to replace the local store
with a fresh download. Retrieval does not check for upstream updates. A
successful download replaces the store atomically, while a failed download or
malformed archive preserves any existing committed store.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `value[m³/s]` or `value[l/s]` in `hydro/q/` | Unknown | Unknown | m³/s or l/s | m3/s |
| `stage` | `value[cm]`, `value[mm]`, or `value[m]` in `hydro/w/` | Unknown | Unknown | cm, mm, or m | m |

RivRetrieve converts discharge from litres per second (`l/s`, published at 5
small headwater gauges) to cubic metres per second (`m3/s`), and stage from
centimetres (`cm`, 239 gauges) or millimetres (`mm`, 3 gauges) to metres (`m`).
One station (`2785710000100`, Hovestadt) publishes stage directly in metres.
Each station uses a single consistent native unit per quantity across its
archive history.

Because single station records mix historical daily `00:00:00` readings,
irregular chart breakpoints, and modern 5- to 15-minute logger observations
with inserted off-grid daily maxima, `frequency`, `statistic`, and
`temporal_support` remain `unknown`. Select series with `quantity="discharge"`
or `quantity="stage"`, without filtering on `frequency` or `statistic`.

A station being listed in the catalogue does not guarantee data for every
quantity or requested period. In the verified 2026-12-31 snapshot, the
packaged catalogue retains 251 stations (246 discharge, 243 stage; 238 both,
8 discharge-only, and 5 stage-only), spanning 1900 through late 2026. Start
and end dates vary widely across stations, and some decade archives contain
only `NA` placeholder rows for a given station. These counts and dates
reflect the verified snapshot and can change as LANUK updates the archive.

Station coordinates in the packaged catalogue come from three sources: 232
stations reprojected from LANUK's `Hydrologische-Stationen-NRW` table
(`EPSG:25832` to `EPSG:4326`), 12 post-2024 stations taken from
`OpenHygon-Pegel-Stationen_EPSG4326.txt` (`EPSG:4326`), and 7 historical
archive-only stations absent from both station tables (`crs="unknown"` with
null coordinates).

Packaged station metadata exposes `station_name`, drainage area (`EZG`, `km²`),
and gauge-zero elevation (`Nullpunkt`, `m`). Keep these metadata caveats in
mind:

- **Absent core fields:** Neither `water_body_name` nor `elevation_datum` is
  published in the station tables (`null` across all 251 stations). LANUK
  documents that gauge zero is tied to the official height reference system
  without stating `DHHN92` versus `DHHN2016` per station.
- **Verbatim numeric sentinels:** LANUK's station table contains literal `0.0`
  drainage areas on three gauges (`2745400000100`, `2764590000200`,
  `2850000000200`), literal `0.0 m` gauge-zero elevation on two gauges
  (`2721421000100`, `2764590000200`), and `9999.9 m` on one gauge
  (`2766424000100`, Rehringhausen). RivRetrieve preserves these published
  numbers verbatim without masking them.
- **Extra attributes:** Passing `extra=True` to `rr.metadata` exposes nine
  additional attributes (`Name`, `Betreiber`, `Datenpfleger`, `Zweck`,
  `Meldepegel`, `Errichtung`, `Kommune`, `Kreis`, and `GewS`, whose unit is
  undocumented). Inspect all field definitions offline with
  `rr.metadata_fields("de_nrw")`, or see
  [Station metadata](../station-metadata.md) and
  [Fields by provider](../station-metadata.md#fields-by-provider).

## Time, values, and store receipts

Modern and historical ISO-8601 observations across `1910` through `2026` carry
a fixed `+01:00` Central European Time offset year-round, with no summer
daylight-saving shift. One legacy file (`3448310000300`, Gravenhorst-Ostfeld,
`1900` to `1902`, three stage rows) omits any time-zone offset and is returned
with `time_zone="unknown"`. Always read `time` and `time_zone` together.

Because LANUK NRW archives combine 5- to 15-minute logger steps with inserted
off-grid peak breakpoints and sparser baseflow points, sampling density varies
with flow regime. When aggregating sub-daily `de_nrw` series to daily means,
use time-weighted (trapezoidal) integration over fixed `+01:00` calendar days;
unweighted arithmetic means of raw rows bias high during storm peaks.

Stage values represent water level above gauge zero
(`vertical_reference="gauge_zero"`, vertical datum unknown). Keep five value
behaviors distinct when reading retrieved series:

- **Zero measurements:** Exact `0.0` discharge and stage rows are preserved as
  numeric `0.0`.
- **Negative stage:** Negative stage values (for example `-0.04 m` at
  Gravenhorst-Ostfeld and `-0.059 m` at Ahrhütte-Neuhof) are genuine
  below-gauge-zero readings and are preserved verbatim.
- **Published nulls (`NA`):** When a CSV row carries `NA`, RivRetrieve
  preserves the row with `value = None` (`null` in `result.data`) and records
  `value_state = "published_null"` in optional `receipts=True` store excerpts.
- **Absent timestamps:** Timestamps with no CSV row emit no row in
  `result.data`. RivRetrieve never fills gaps.
- **Published duplicate timestamps:** Duplicate rows published inside an
  individual upstream CSV (such as `2799222000100`, Kranenburg, on
  `1977-04-12T15:36:00+01:00`, where `-77.7` cm is immediately followed by
  `NA`) are preserved verbatim without dropping or merging rows. Exact
  byte-identical CSV files repeated across adjacent decade ZIPs are
  deduplicated, and when a New-Year archive rollover leaves both a stale and
  a wider superseding same-start-year CSV for one station inside the same
  decade ZIP (such as `2020-2025` alongside `2020-2026`), RivRetrieve
  compiles only the wider-range file.

LANUK NRW `hydro/` CSVs carry no per-observation quality or approval columns
and no series-level note tables, so `rr.annotations(result)` is empty and
RivRetrieve makes no quality judgements. Passing `receipts=True` to `rr.fetch`
returns Parquet store excerpts (`store_excerpt`) retaining raw
`hydro.station_name` and `hydro.value` text columns; see
[receipts](../usage.md#receipts-optional).

## Terms and citation

Both `open.nrw` dataset records and their GDI-DE ISO 19139 metadata publish
the checked `hydro/q/` and `hydro/w/` archives under
[Datenlizenz Deutschland – Zero – Version 2.0 (`dl-de/zero-2-0`)](https://www.govdata.de/dl-de/zero-2-0):

> Datenlizenz Deutschland – Zero – Version 2.0
> Jede Nutzung ist ohne Einschränkungen oder Bedingungen zulässig.

Unofficial English translation: any use is permitted without restrictions or
conditions.

- **No mandatory attribution:** Both GDI-DE metadata records set `"quelle": ""`
  and prescribe no citation template. RivRetrieve therefore populates
  `result.provenance.license` with
  `"Datenlizenz Deutschland – Zero – Version 2.0"` and leaves
  `result.provenance.citation` as `None` (emitting the informational issue
  `provenance.citation_not_established`).
- **Software versus data licence:** RivRetrieve's MIT licence covers
  RivRetrieve's software only, never LANUK NRW data or packaged station
  metadata.

**Suggested citation** (composed by RivRetrieve for traceability; not
mandated by LANUK NRW):

> Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW),
> *Hydrologische Daten (geprüft)* (`hydro/q/` and `hydro/w/`), station
> `<station_id>`, retrieved via OpenGeodata.NRW
> (`https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/`)
> on `<date>` under Datenlizenz Deutschland – Zero – Version 2.0.

## Sources

Publisher pages and endpoints checked for the `de_nrw` port on 2026-12-31:

- [OpenGeodata.NRW checked hydrology archive (`hydro/`)](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/): `index.json`, `q/index.json`, `w/index.json`, station CSV and Shapefile ZIPs, and catchment-decade ZIP archives.
- [open.nrw checked discharge metadata (`86fb0ea0-7f6e-462a-bad1-80496a5ac1ff`)](https://open.nrw/dataset/86fb0ea0-7f6e-462a-bad1-80496a5ac1ff) and [open.nrw checked stage metadata (`90dd4fb9-1182-455c-9154-ff465c1fe33d`)](https://open.nrw/dataset/90dd4fb9-1182-455c-9154-ff465c1fe33d): dataset descriptions, update lag, and licence declarations.
- [GovData Datenlizenz Deutschland – Zero – Version 2.0](https://www.govdata.de/dl-de/zero-2-0): licence text.

The station counts, archive sizes, and worked example describe the verified
2026-12-31 archive snapshot. The worked example covers one station and two
days and does not certify continuous history or statewide coverage. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the source recordings, witness replay checks, independent E-STREAMS
comparison, and verification limits.
