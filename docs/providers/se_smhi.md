# Sweden: SMHI (HydroObs)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `se_smhi` |
| Country | Sweden |
| Published by | Swedish Meteorological and Hydrological Institute (SMHI) |
| Read from | Official SMHI Hydrological Observations Open Data REST API (`opendata-download-hydroobs.smhi.se/api/version/1.0/`) |
| Quantities | Discharge (daily, 15-minute, monthly), river water temperature (historical 1946 to 2003) |
| Stations in the catalogue | 878 river stations across 2,012 station-product pairs (297 active, 581 inactive in the 2026-12-21 snapshot). Availability depends on station, product, and period |
| Station metadata | Station name, drainage area (`catchmentSize`, km²), plus `catchmentName`, `catchmentNumber`, `owner`, `measuringStations`, and `active`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("se_smhi")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by SMHI | `Creative commons Erkännande 4.0 SE` (CC BY 4.0 SE); attribute SMHI and indicate changes |
| Agency documentation | [SMHI HydroObs Open Data](https://opendata.smhi.se/hydroobs/), [SMHI station resource docs](https://opendata.smhi.se/hydroobs/resources/station), [SMHI data resource docs](https://opendata.smhi.se/hydroobs/resources/data), [SMHI data terms](https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning), [SMHI data policy](https://www.smhi.se/data/om-smhis-data/smhis-datapolicy) |

Retrieve five days of daily discharge at station `2357`, Abisko in northern
Sweden:

```python
import rivretrieve as rr

selection = rr.find(
    provider="se_smhi",
    station="2357",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2024-01-01", end="2024-01-05", cache="bypass")

preview = (
    result.to_polars(annotations=True)
    .select("time", "time_zone", "value", "unit", "quality")
    .head(3)
)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit,quality
2024-01-01T00:00:00.000000,+02:00,21.7,m3/s,G
2024-01-02T00:00:00.000000,+02:00,21.6,m3/s,G
2024-01-03T00:00:00.000000,+02:00,21.2,m3/s,G
5
[('info', 'provenance.citation_not_established')]
```

The request returned five daily discharges in `m3/s` with fixed Swedish summer
time (`+02:00`) timestamps and SMHI's observation quality code (`G`, controlled
and approved) projected through `result.to_polars(annotations=True)`. The
preview shows the first three days.

The informational issue `provenance.citation_not_established` means the packaged
provider catalogue has no single prescribed verbatim citation string configured
because SMHI states CC BY 4.0 SE attribution guidance without a fixed citation
template. It does not indicate a transport, parsing, or data error, and
attribution remains required; see [Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, requests SMHI directly
without reading or writing a local cache. Passing `cache="reuse"` stores
downloaded archive observations locally so later queries inside that covered
span reuse cached data without contacting SMHI again. This output was checked
live on 2026-12-22. Source records can be revised over time, and five days of
data do not establish continuous coverage. See [Usage](../usage.md) for general
selection options and result handling.

## Who measures, and who publishes

The Swedish Meteorological and Hydrological Institute (*Sveriges meteorologiska
och hydrologiska institut*, SMHI) operates Sweden's national hydrological
monitoring network and publishes open surface-water observations through the
[SMHI HydroObs Open Data API](https://opendata.smhi.se/hydroobs/). The network
includes SMHI-operated gauges as well as stations operated by external owners
(such as hydropower companies, marked `owner="Extern"` in station metadata).

Access is open and requires no API key or registration. RivRetrieve filters the
packaged station and series catalogue offline and downloads CSV observation
files on demand from SMHI's API. Station identifiers are SMHI integer station
keys stored as strings without leading zeros, such as `"2357"` (Abisko) or
`"364"` (Hillared).

The packaged `se_smhi` catalogue (snapshot `2026-12-21`) covers `878` river
stations (`297` active and `581` inactive) across `2,012` station-product pairs.
Long-running daily and monthly discharge records reach back to `1851` (for
example station `20039`, Fäggeby E Norslund, starting `1851-11-08`), populated
15-minute discharge archives reach back to `1967` (station `364`, Hillared,
starting `1967-03-27`), and historical river water-temperature records span
`1946` to `2003` (starting `1946-04-01` at station `80025`, Junsterforsen
Temp). Lake water level (parameter `3`, *Vattenstånd*, covering ten large
Swedish lakes) and snow or ice parameters (`5` through `9`) are excluded from
RivRetrieve's river scope.

## What you can retrieve

RivRetrieve exposes SMHI's four in-scope river parameters as separate series
under namespace `se_smhi.hydroobs.v1`. The `Source field / variant` column lists
SMHI's numeric parameter identifier (`published_id` in `rr.series(...)`) and
Swedish parameter title:

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `1` (*Vattenföring (Dygn)*) | `P1D` | Unknown | m³/s | m3/s |
| `discharge` | `2` (*Vattenföring (15 min)*) | `PT15M` | Unknown | m³/s | m3/s |
| `discharge` | `10` (*Vattenföring (Månad)*) | `P1M` | Unknown | m³/s | m3/s |
| `temperature` | `4` (*Vattendragstemperatur*) | `P1D` | Unknown | °C | degC |

All four products have `variant` set to `null`. Select them with `quantity` and
`frequency` (`"P1D"`, `"PT15M"`, or `"P1M"`). Discharge is published in `m³/s`
and water temperature in `°C`, so RivRetrieve returns numeric values without
unit conversion (`m3/s` and `degC`).

Availability varies across gauges in the `2026-12-21` catalogue snapshot: `697`
stations list daily discharge (parameter `1`), `458` list 15-minute discharge
(parameter `2`), `681` list monthly discharge (parameter `10`), and `176` list
historical river water temperature (parameter `4`, all inactive, `1946` to
`2003`).

`statistic` remains unknown across all four products because SMHI's parameter
documentation, ISO 19139 metadata records, and CSV headers do not establish a
uniform aggregation statistic across the full historical record, which spans
19th-century manual readings and modern continuous loggers. Do not pass
`statistic="mean"` when searching `se_smhi`.

## Selecting and inspecting series

Use `rr.find`, `rr.pick`, `rr.series`, `rr.metadata`, and `rr.metadata_fields`
offline before fetching observations:

```python
import rivretrieve as rr

candidates = rr.series(rr.find(provider="se_smhi", station="2357"))
all_discharge = rr.find(provider="se_smhi", station="2357", quantity="discharge")

daily = rr.pick(all_discharge, frequency="P1D")
monthly = rr.pick(all_discharge, frequency="P1M")

metadata = rr.metadata(daily, extra=True)
fields = rr.metadata_fields("se_smhi")
```

Passing `frequency` to `rr.find` or `rr.pick` ensures `rr.fetch` downloads only
the time step needed. Station identifiers absent from the packaged catalogue
raise `UnknownStationError` offline during `rr.find(...)`.

## Station metadata and coordinates

Station coordinates in `rr.find(...)` use `EPSG:4326` across all `878` stations,
matching SMHI's INSPIRE/ISO 19139 metadata records. Six inactive stations
(`3`, `8`, `10325`, `10334`, `10434`, and `20008`) report `(0.0, 0.0)`
placeholders in SMHI's parameter JSON where SMHI's CSV headers leave coordinates
blank; RivRetrieve masks their `latitude` and `longitude` to `null` (while
retaining `crs="EPSG:4326"`) so those stations remain discoverable without false
locations.

Core and extra station metadata (`rr.metadata(selection)` and `extra=True`)
carry the following material caveats:

- **Drainage area (`drainage_area_km2`):** Mapped from `catchmentSize` (`km2`).
  RivRetrieve preserves SMHI's published numeric values verbatim, including
  `203` stations with `-9999.0` (SMHI's missing-area sentinel) and `1` station
  (`90050`) with `0.0`. Filter out `-9999.0` (and check `0.0`) before using
  `drainage_area_km2` in numerical analysis.
- **Basin vs. river name:** `catchmentName` identifies Sweden's main river basin
  (*huvudavrinningsområde*), which can differ from the local river at a
  tributary gauge. `water_body_name` therefore stays unmapped (`null`), and
  empty `catchmentName` strings are normalized to `null`.
- **Elevation:** SMHI's HydroObs station listings do not publish gauge
  elevation, so `elevation_m` and `elevation_datum` stay unmapped (`null`).
- **Owner labels:** The `176` historical water-temperature stations publish
  `owner="-"` where SMHI records no owner name; RivRetrieve preserves `"-"`
  verbatim.

Inspect `rr.metadata_fields("se_smhi")` or
[Fields by provider](../station-metadata.md#fields-by-provider) for the full
column list and field descriptions.

## Time, annotations, rolling updates, and missing data

Time-zone handling follows each SMHI parameter's published convention:

- **Daily discharge (parameter `1`) and river water temperature (parameter `4`):**
  SMHI publishes dates under `Datum (svensk sommartid)` in fixed Swedish summer
  time (`UTC+02:00`) year-round, meaning each calendar day begins at `22:00 UTC`
  the previous day without daylight-saving shifts. RivRetrieve labels each day
  at `YYYY-MM-DDT00:00:00` with `time_zone="+02:00"`, and `rr.to_utc(result)`
  shifts those timestamps `-2 hours` to UTC (`+00:00`).
- **15-minute discharge (parameter `2`):** SMHI publishes start-of-step UTC
  timestamps under `Datum Tid (UTC)`. RivRetrieve stamps rows with
  `time_zone="+00:00"`, preserving `96` 15-minute steps per day across Swedish
  spring and autumn daylight-saving transitions with no duplicated or skipped
  slots.
- **Monthly discharge (parameter `10`):** SMHI's CSV exports publish bare
  `YYYY-MM` labels (`Månad`), while station period metadata mixes `22:00:00Z`
  and `00:00:00Z` boundaries across stations. RivRetrieve places each month at
  `YYYY-MM-01T00:00:00` with `time_zone="unknown"` and selects whole calendar
  months overlapping the requested window; `rr.to_utc(result)` refuses
  `time_zone="unknown"` rather than guessing an offset.

Every retrieved observation row carries SMHI's verbatim quality code in the
`se_smhi.quality` observation annotation (`quality`, `String`), projected via
`result.to_polars(annotations=True)` or `result.to_pandas(annotations=True)`:

- `G` (*Grön* / Green): controlled and approved values.
- `Y` (*Gul* / Yellow): roughly controlled values (SMHI's ISO 19139 metadata
  also includes suspect or aggregated values).
- `O` (*Orange*): uncontrolled values (including rolling recent observations and
  all historical river water-temperature records).

RivRetrieve preserves `G`, `Y`, and `O` verbatim without filtering or ranking
observations.

SMHI serves full-history archives (`corrected-archive`) separately from rolling
recent feeds (`latest-day` and `latest-hour`). RivRetrieve reconciles these
periods automatically by product:

- **Historical windows:** Fetch `corrected-archive` only.
- **Recent 15-minute discharge windows:** Reconcile `corrected-archive`,
  `latest-day`, and `latest-hour`, deduplicating overlaps with deterministic
  precedence (`corrected-archive` over `latest-day` over `latest-hour`).
- **Recent daily discharge windows:** Reconcile `corrected-archive` and
  `latest-day` (preferring `corrected-archive` on overlap).
- **Monthly discharge and water temperature:** Read `corrected-archive` only,
  even for recent windows.

Missing data and empty archives remain explicit:

- SMHI omits missing timestamps rather than publishing placeholder rows, and
  RivRetrieve never fabricates missing rows.
- On inactive stations where rolling feeds return HTTP 404, RivRetrieve retains
  all observations from `corrected-archive` without failing the request.
- Some catalogued 15-minute stations (for example `1702`, `1969`, and `90038`)
  currently serve valid HTTP 200 header-only archive CSVs containing zero
  observation rows; RivRetrieve returns zero rows with an unresolved series
  outcome rather than claiming confirmed absence.
- SMHI's `corrected-archive` endpoint always returns a station's complete
  archive file regardless of the requested dates (up to ~59 MB uncompressed for
  multi-decade 15-minute stations such as `364`, transferred gzip-compressed).
  Pass `cache="reuse"` for repeated queries inside an already-fetched window so
  RivRetrieve reuses cached observations locally without re-downloading,
  honoring SMHI's fair-use guidance to avoid unnecessary repeated transfers. See
  [Request policies](../request-policies.md) and `rr.policy("se_smhi")` for
  transport policy inspection.

## Terms and citation

SMHI publishes HydroObs open data under the Swedish Creative Commons Attribution
4.0 licence (`Creative commons Erkännande 4.0 SE`, CC BY 4.0 SE). Users may reuse
and redistribute the data provided they attribute SMHI as the source and
indicate whether changes were made.

Both `rr.describe("se_smhi")` and `result.provenance` carry SMHI's verbatim
licence string:

- `license`: `Creative commons Erkännande 4.0 SE`
- `citation`: `null` (SMHI's terms specify attribution without a fixed verbatim
  citation string, which causes `rr.fetch` to emit the informational
  `provenance.citation_not_established` issue.)

**Suggested citation** (composed by RivRetrieve, not SMHI's own wording):

> Swedish Meteorological and Hydrological Institute (SMHI), Hydrological Observations Open Data (`https://opendata.smhi.se/hydroobs/`), station `<station_id>`, parameter `<parameter_id>`, period `<start>` to `<end>`, accessed `<YYYY-MM-DD>`.

## Sources

Official SMHI portals, documentation, and terms checked on 2026-12-21 and
2026-12-22:

- [SMHI HydroObs Open Data](https://opendata.smhi.se/hydroobs/): API overview,
  version `1.0` parameter structure, and period definitions (`corrected-archive`,
  `latest-day`, `latest-hour`).
- [SMHI station resource documentation](https://opendata.smhi.se/hydroobs/resources/station):
  station listing fields, active/inactive status, and archive CSV download paths.
- [SMHI data resource documentation](https://opendata.smhi.se/hydroobs/resources/data#quality-codes):
  CSV structure, timestamp headers, and `G`/`Y`/`O` quality-code definitions.
- [SMHI data usage terms](https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning)
  and [SMHI data policy](https://www.smhi.se/data/om-smhis-data/smhis-datapolicy):
  CC BY 4.0 SE licence, attribution requirements, and fair-use guidance against
  unnecessary repeated downloads.

Station (`878`) and series (`2,012`) counts describe the packaged catalogue
snapshot (`2026-12-21`). The opening example was verified live on `2026-12-22`
and does not establish continuous coverage. Retained source captures,
earliest-available reach checks, and observational cross-check reports are kept
in the
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme).
