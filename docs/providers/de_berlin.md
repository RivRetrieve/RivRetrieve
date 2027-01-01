# Germany (Berlin): SenMVKU (Wasserportal Berlin)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_berlin` |
| Country | Germany (Berlin) |
| Published by | Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU) |
| Read from | Wasserportal Berlin `station.php` CSV and WaterML 2.0 XML downloads (`wasserportal.berlin.de/station.php`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 118 hosted surface-water gauges (918 selectable series). Availability depends on station and quantity |
| Station metadata | Station name, water-body name, gauge-zero elevation (`Pegelnullpunkt`, `m +NHN` on stage gauges), plus `Betreiber`, `Ausprägung`, `Flusskilometer`, and `Messstellenstatus` via `extra=True` (`rr.metadata_fields("de_berlin")`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (`robots.txt` returns HTTP 404). Inspect with `rr.policy("de_berlin")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by the publisher | [Datenlizenz Deutschland – Namensnennung – Version 2.0](https://www.govdata.de/dl-de/by-2-0) (`dl-de/by-2-0`) |
| Agency documentation | [Wasserportal Berlin](https://wasserportal.berlin.de/start.php), [Berlin Open Data CKAN record](https://datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin) |

Retrieve five days of daily mean discharge at station `5827700`, Sophienwerder on
the Spree:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_berlin",
    station="5827700",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2025-01-01", end="2025-01-05", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
```

Output:

```text
time,time_zone,value,unit
2025-01-01T00:00:00.000000,unknown,27.6,m3/s
2025-01-02T00:00:00.000000,unknown,28.4,m3/s
2025-01-03T00:00:00.000000,unknown,27.7,m3/s
2025-01-04T00:00:00.000000,unknown,29.0,m3/s
2025-01-05T00:00:00.000000,unknown,29.2,m3/s
5
()
```

The request returned five daily mean discharge values in m³/s with no issues. The
`time_zone` column is `"unknown"` because Wasserportal Berlin omits an explicit
time-zone statement across its download formats. `cache="bypass"` queries the live
portal instead of reading a local cache. This output was checked live on 2027-01-01;
a successful example does not guarantee continuous coverage across all stations or
dates. See [Usage](../usage.md) for general selection and result handling.

To inspect daily minimum water temperature with its exact intra-day occurrence
timestamp (`de_berlin.observation`) and source station attributes at station `141`,
MS Mühlendammschleuse on the Spree:

```python
import rivretrieve as rr

temp_min = rr.find(
    provider="de_berlin",
    station="141",
    quantity="temperature",
    frequency="P1D",
    statistic="min",
)

temp_result = rr.fetch(temp_min, start="2025-01-01", end="2025-01-03", cache="bypass")

annotated = (
    temp_result.to_polars(annotations=True)
    .select("time", "value", "unit", "occurrence_timestamp")
    .sort("time")
)
print(annotated.write_csv(), end="")

meta = rr.metadata(temp_min, extra=True).select(
    "station_name", "Betreiber", "Flusskilometer", "Messstellenstatus"
)
print(meta.write_csv(), end="")
```

Output:

```text
time,value,unit,occurrence_timestamp
2025-01-01T00:00:00.000000,3.71,degC,01.01.2025 09:15
2025-01-02T00:00:00.000000,3.78,degC,02.01.2025 23:45
2025-01-03T00:00:00.000000,3.29,degC,03.01.2025 23:45
station_name,Betreiber,Flusskilometer,Messstellenstatus
MS Mühlendammschleuse,Land Berlin,17.71,Inaktiv
```

## Who measures, and who publishes

Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU)
publishes Berlin's surface-water hydrological observations through Wasserportal
Berlin (`https://wasserportal.berlin.de/`), with technical operation by
Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen. No API key or account is
required.

Station identifiers (`station_id`) preserve Wasserportal Berlin's numeric
`Messstellennummer` verbatim (for example `"5827700"` for *Sophienwerder* or `"141"`
for *MS Mühlendammschleuse*). Coordinates are published in `EPSG:32633` (UTM Zone
33N) and transformed to `EPSG:4326` in the packaged catalogue.

The packaged catalogue holds 118 hosted surface-water gauges operated by three
authorities (`Betreiber` in `rr.metadata(..., extra=True)`):

- 65 Land Berlin surface-water level and discharge gauges (`ows` / `odf` / `owt`).
- 12 Land Berlin water-quality monitoring stations (`owq`) providing water
  temperature (`owt`) without stage or gauge-zero elevation.
- 40 federal Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) waterway
  gauges (`wws` / `wdf`) hosted directly on Wasserportal Berlin.
- 1 Land Mecklenburg-Vorpommern gauge (`5811000`, *Bolt OP* on the *Bolter Kanal*,
  `wws` / `wdf`).

Several portal categories are outside `de_berlin`'s current scope:

- 14 Brandenburg gauges listed with `GK4` links that redirect to Brandenburg's
  external portal instead of serving files from `wasserportal.berlin.de`.
- 56 periodic water-quality grab-sample stations (`opq`) and 39 bathing-water
  sites (`bgqs`).
- Groundwater, meteorology, and biological monitoring sections of Wasserportal
  Berlin.

`de_berlin` complements other German providers in RivRetrieve:

- All 40 WSV gauges in `de_berlin` also appear in
  [`de_pegelonline`](de_pegelonline.md) under separate UUID identifiers;
  `de_pegelonline` covers a rolling ~31-day high-resolution telemetry buffer,
  whereas `de_berlin` serves multi-decade daily and monthly records alongside a
  ~5-year 15-minute archive.
- Station `5827700` (*Sophienwerder*) also appears in [`de_niwis`](de_niwis.md) as
  `DESM_DEBE5827700`. Series remain separate across providers.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `stage` | `stage.tw.mean` | `P1D` | Mean | `m+NHN` | `m` |
| `stage` | `stage.mw.mean` | `P1M` | Mean | `m+NHN` | `m` |
| `stage` | `stage.ew` | `PT15M` | Mean | `m+NHN` | `m` |
| `discharge` | `discharge.tw.mean` | `P1D` | Mean | `m³/s` | `m3/s` |
| `discharge` | `discharge.mw.min` | `P1M` | Min | `m³/s` | `m3/s` |
| `discharge` | `discharge.mw.mean` | `P1M` | Mean | `m³/s` | `m3/s` |
| `discharge` | `discharge.mw.max` | `P1M` | Max | `m³/s` | `m3/s` |
| `discharge` | `discharge.ew` | `PT15M` | Mean | `m³/s` | `m3/s` |
| `temperature` | `owt.tw.min` | `P1D` | Min | `°C` | `degC` |
| `temperature` | `owt.tw.mean` | `P1D` | Mean | `°C` | `degC` |
| `temperature` | `owt.tw.max` | `P1D` | Max | `°C` | `degC` |
| `temperature` | `owt.mw.min` | `P1M` | Min | `°C` | `degC` |
| `temperature` | `owt.mw.mean` | `P1M` | Mean | `°C` | `degC` |
| `temperature` | `owt.mw.max` | `P1M` | Max | `°C` | `degC` |
| `temperature` | `owt.ew` | `PT15M` | Mean | `°C` | `degC` |

Monthly minimum and maximum stage (`Monatsminimum` and `Monatsmaximum` in the CSV
stage export) are intentionally excluded because Wasserportal Berlin rounds those
columns to whole metres (`1 m` precision). Daily and monthly mean stage are
retrieved from WaterML 2.0 XML (`smode=x`) at `0.01 m` precision, and 15-minute
stage is retrieved from CSV (`smode=c`) at `0.01 m` precision.

All 15-minute (`ew`) series carry `statistic="mean"`, matching Berlin's CKAN
dataset description (*arithmetisches Mittel der Messwerte über das Zeitintervall
von 15 Minuten*) and WaterML 2.0 `ConstPrec` (*Average in preceding interval*)
metadata.

When multiple statistics from the same multi-column CSV are requested for one
station (daily water temperature min/mean/max, monthly discharge min/mean/max, or
monthly water temperature min/mean/max), RivRetrieve downloads the file once and
splits each column into its corresponding series.

## Annotations

For minimum and maximum series that carry an occurrence-timestamp column in the
upstream CSV (`Zeitpunkt Minimum` and `Zeitpunkt Maximum` on daily water
temperature min/max, monthly discharge min/max, and monthly water temperature
min/max), RivRetrieve preserves the verbatim source timestamp string in the
declared observation annotation schema `de_berlin.observation`:

- `occurrence_timestamp` (`String`, nullable): verbatim `DD.MM.YYYY HH:MM`
  timestamp showing when the daily or monthly extreme occurred, or `None` when
  blank or on mean and 15-minute series.

Attach the column to observation frames with `result.to_polars(annotations=True)`
or read the annotation table directly with
`rr.annotations(result, schema="de_berlin.observation")`.

## Units, vertical datum, and missing values

- **Stage (`m+NHN` to `m`):** Wasserportal Berlin reports water levels as
  water-surface elevation in metres above the German height reference `NHN`
  (`vertical_reference="above_sea_level"`, `vertical_datum="NHN"`). All 106 stage
  gauges also publish their numeric gauge-zero altitude (`Pegelnullpunkt (m +NHN)`,
  not ground elevation) in `elevation_m` with `elevation_datum="NHN"` (null on the
  12 `owq` water-temperature-only stations). Catchment drainage area
  (`drainage_area_km2`) is not published by Wasserportal Berlin and remains null
  across all stations, and `Flusskilometer` carries no published unit suffix in
  the source table.
- **Discharge (`m³/s` to `m3/s`) and water temperature (`°C` to `degC`):** Numeric
  values are preserved with factor `1.0`. Genuine negative discharge values on
  regulated canals subject to reverse flow (for example at station `5811000`,
  *Bolt OP* on *Bolter Kanal*) are preserved verbatim.
- **Missing-value sentinels:** Wasserportal Berlin marks missing discharge and
  water-temperature readings with `-777`. For stage, the portal adds each
  station's `Pegelnullpunkt` to `-7.77 m`, producing a station-specific missing
  sentinel equal to `round(elevation_m - 7.77, 2)` (for example `52.23 m+NHN` at
  `5811000`, where `elevation_m` is `60.0`). RivRetrieve converts both `-777`
  and `round(elevation_m - 7.77, 2)` to null (`None`) values while preserving
  their timestamps in `result.data`.

## Time, coverage, and API behavior

Wasserportal Berlin publishes no explicit time-zone statement across its CSV and
WaterML 2.0 XML exports: 15-minute CSV series run on an unbroken fixed-CET
(UTC+01:00) grid with no daylight saving jump, while WaterML 2.0 XML stamps a
literal `+00:00` offset onto wall-clock dates. RivRetrieve therefore sets
`time_zone="unknown"` on every row and rejects UTC conversion: calling
`rr.to_utc(result)` raises `FatalContractError`. Naive `start` and `end` bounds
passed to `rr.fetch(...)` are matched directly against the source's naive
timestamps.

Several upstream behaviors affect retrieval and interpretation:

- **Historical reach:** Daily and monthly records span multiple decades at
  long-running stations (for example back to `1960-11-01` for daily discharge at
  `5827700`, *Sophienwerder*, and `1986-11-01` at `5803200`, *Tiefwerder*).
  15-minute (`ew`) series cover a rolling archive of roughly five years.
- **Long-span 15-minute requests and rolling retention:** When `sdatum` is sent
  on a 15-minute (`ew`) query, Wasserportal Berlin silently truncates the
  response at `sdatum + 1,825` days (`5 × 365` days), whereas omitting `sdatum`
  returns the complete retained ~5-year rolling window through the latest
  reading. RivRetrieve automatically omits `sdatum` for 15-minute spans of 1,800
  days or longer to prevent silent truncation, and leaves pre-retention or
  recent/future tail intervals unresolved so local caching never stores
  rolling-window cutoffs or future dates as empty.
- **Summer daylight saving duplicates:** On Land Berlin daily and monthly
  (`tw` / `mw`) routes, the portal emits two rows with identical values per
  calendar day or month during Central European Summer Time. RivRetrieve collapses
  identical duplicate rows and fails with `source.unsupported_structure` if
  conflicting values ever occur for the same date.
- **Daily-only WSV `ew` discharge stations:** Some WSV gauges (such as `582720`,
  *Berlin-Mühlendamm OP*) serve only one `00:00` timestamp per day under the
  15-minute discharge route, whereas other WSV and Land Mecklenburg-Vorpommern
  gauges (such as `580430`, *Ketzin*, and `5811000`, *Bolt OP*) provide genuine
  15-minute intervals. When an `ew` response lacks 15-minute cadence, RivRetrieve
  reports the series as unsupported with zero rows instead of mislabeling daily
  values as 15-minute data; request `frequency="P1D"` instead.
- **Availability limits:** A station being listed in the catalogue does not
  guarantee observations for every quantity, granularity, or requested period.
  Inspect [issues](../usage.md#issues) and `rr.series(result)` before interpreting
  an empty or partial result.

Wasserportal Berlin does not publish a numeric rate limit. Inspect RivRetrieve's
request policy offline with `rr.policy("de_berlin")`; see
[Request policies](../request-policies.md).

## Terms and citation

Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt publishes
Wasserportal Berlin under
[Datenlizenz Deutschland – Namensnennung – Version 2.0](https://www.govdata.de/dl-de/by-2-0)
(`dl-de/by-2-0`). In English, unofficially: any commercial and non-commercial use
(including copying, distribution, modification, and integration into other data
products) is permitted free of charge provided that source attribution is
included, modifications are noted, and the licence link is supplied. The portal's
Berlin Open Data CKAN record specifies the attribution template:

> Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]

`rr.describe("de_berlin")` records `"dl-de/by-2-0"` in `license` and the CKAN
attribution string verbatim in `citation`.

Suggested citation composed by RivRetrieve (fill in the bracketed dataset title,
station number, and access date):

> Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU).
> Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]
> (`https://wasserportal.berlin.de/`). Licensed under Datenlizenz Deutschland –
> Namensnennung – Version 2.0 (`https://www.govdata.de/dl-de/by-2-0`). Accessed
> [YYYY-MM-DD]. Changes by RivRetrieve: station coordinates transformed from
> EPSG:32633 to EPSG:4326, missing-value sentinels converted to nulls, and
> duplicate summer rows collapsed.

## Sources

Publisher pages checked on 2026-12-31:

- [Wasserportal Berlin](https://wasserportal.berlin.de/start.php): portal overview, station inventories (`messwerte.php`), station metadata pages, and `station.php` CSV / WaterML 2.0 XML observation downloads.
- [Wasserportal Berlin Impressum](https://wasserportal.berlin.de/impressum.php): publisher and technical-operator identification (SenMVKU / SenSBW).
- [Berlin Open Data CKAN record](https://datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin): official `dl-de/by-2-0` licence declaration, attribution text, and 15-minute mean description.
- [Datenlizenz Deutschland – Namensnennung – Version 2.0](https://www.govdata.de/dl-de/by-2-0): licence text on GovData.

The station count describes the packaged catalogue. The opening examples were
checked live on 2027-01-01 and verified against retained Wasserportal Berlin
responses. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider port record](https://github.com/RivRetrieve/RivRetrieve/issues/338)
retain source checks and scope notes.
