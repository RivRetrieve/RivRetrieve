# Germany (Rhineland-Palatinate): LfU RLP Wasserportal

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_rlp` |
| Country | Germany |
| Published by | Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP |
| Read from | LfU RLP REST API v01 (`restdienste.rlp-umwelt.de/webservices/lfu/v01/`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 138 state river gauges. Availability depends on station and quantity |
| Station metadata | Station name, water-body name, gauge-zero elevation (`m`), and verbatim gauge-zero text (`pnp` in `extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("de_rlp")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Creative Commons Namensnennung 4.0 International](https://creativecommons.org/licenses/by/4.0/deed.de) (`CC BY 4.0`) on [Wasserportal Lizenz & Quellenangaben](https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben) |
| Agency documentation | [Wasserportal RLP](https://wasserportal.rlp-umwelt.de/), [REST-Dienste für Messwerte (draft)](https://wasserportal.rlp-umwelt.de/service/testseite-rest) |

Retrieve five days of daily mean discharge at station `2718040300`, Altenahr on the Ahr:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_rlp",
    station="2718040300",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2026-12-14", end="2026-12-18", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-12-14T00:00:00.000000,unknown,5.35,m3/s
2026-12-15T00:00:00.000000,unknown,4.59,m3/s
2026-12-16T00:00:00.000000,unknown,3.87,m3/s
2026-12-17T00:00:00.000000,unknown,3.42,m3/s
2026-12-18T00:00:00.000000,unknown,3.23,m3/s
5
[('info', 'provenance.citation_not_established')]
```

The request returned five daily mean discharge values in m³/s. The `time_zone`
column is `"unknown"` because LfU RLP's REST documentation does not declare a time
zone for these endpoints. The informational issue
`provenance.citation_not_established` means the packaged provider catalogue has no
fixed publisher citation string; it does not mean retrieval failed. `cache="bypass"`
requests the live API instead of reading a local cache. This output was checked on
2026-12-19 against a retained response; because REST v01 serves rolling operational
raw data, a later run can reflect revised values or roll past older dates. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

Landesamt für Umwelt Rheinland-Pfalz (LfU RLP) and the *Datenzentrale der
Wasserwirtschaft Rheinland-Pfalz* operate and publish Rhineland-Palatinate's state
river gauging network (*Landespegel*) through Wasserportal RLP and its REST service
at `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/`. No API key or account is
required.

Station identifiers (`station_id`) use LfU RLP's 10-digit numeric gauge code
(`messstelleNr`, such as `"2718040300"`). The packaged catalogue holds all 138 state
river gauges published by `/P/info/messstellen` (129 gauges had observations across
the four rolling routes during catalogue inspection; 9 gauges carry unknown
availability across all four routes). Native coordinates are published in UTM Zone
32N (`EPSG:25832`, `rechtswert` and `hochwert`) and reprojected to `EPSG:4326` in the
packaged catalogue.

The 138 state gauges do not overlap with Germany's federal waterway gauges in
[`de_pegelonline`](de_pegelonline.md). Several separate LfU RLP channels are outside
`de_rlp`'s scope:

- 23 gauges listed only in LfU RLP's GeoServer WFS layer (`messstellen:pegel`) and 8
  additional uncatalogued IDs that appear in 15-minute feeds without an entry in
  `/P/info/messstellen`.
- The multi-decade historical archive in LfU RLP's `AKSAM` download wizard
  (`aksam-web.rlp-umwelt.de/aksam`), which delivers exports only by email link.
- Wasserportal's seasonal summer-only river water-temperature chart widget
  (`/auskunftssysteme/tageswerte`), which lacks station IDs and coordinates.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `PTM/Q` | `P1D` | Mean | `m³/s` | `m3/s` |
| `stage` | `PTM/W` | `P1D` | Mean | `cm` | `m` |
| `discharge` | `P15/Q` | `PT15M` | Unknown | `m³/s` | `m3/s` |
| `stage` | `P15/W` | `PT15M` | Unknown | `cm` | `m` |

`PTM/Q` and `PTM/W` are daily means (*Tagesmittel*). `P15/Q` and `P15/W` are
15-minute values (*15-Minutenwerte*) whose statistic (instantaneous reading versus
15-minute average) is not declared by LfU RLP, so `Statistic` remains `Unknown`.
There is no separate `variant` parameter and no observation-level quality or status
annotation column in the REST v01 responses.

RivRetrieve keeps discharge in cubic metres per second (`m3/s`) and converts stage
from centimetres above gauge zero (*Pegelnullpunkt*) to metres (÷ 100). Pass
`frequency="P1D"` or `frequency="PT15M"` to `rr.find(...)` to select daily or
15-minute series.

Inspect available series, per-station stage vertical datums, and station metadata
offline before fetching:

```python
altenahr = rr.find(provider="de_rlp", station="2718040300")

series_table = rr.series(altenahr).select(
    "published_id", "quantity", "frequency", "statistic", "source_unit", "unit", "vertical_datum"
)
station_info = rr.metadata(altenahr, extra=True).select(
    "station_name", "water_body_name", "elevation_m", "elevation_datum", "pnp"
)
```

For stage series (`PTM/W` and `P15/W`), `vertical_reference` is `"gauge_zero"` and
`vertical_datum` reflects each gauge's published `pnp` datum: 128 gauges publish
`DHHN2016`, 4 gauges publish `DHHN92` (`2392060000`, `2393030800`, `2540080400`, and
`2546060200`, all currently zero-product in the rolling catalogue), and 6 gauges have
no stated datum (4 publish `(-)` and 2 publish null `pnp`). In `rr.metadata(...)`,
core `elevation_m` and `elevation_datum` expose this gauge-zero altitude
(*Pegelnullpunkt* in metres) and vertical datum rather than ground level, while
`rr.metadata(..., extra=True)` preserves LfU RLP's verbatim `pnp` string (including
`(-)` datum markers). Station `2698070000` (*Burgen 2*, *Baybach*) publishes
`88977(DHHN2016)` (an apparent missing decimal separator for `88.977 m`), which
RivRetrieve preserves verbatim as `88977.0` in `elevation_m` and `88977(DHHN2016)` in
`pnp`. Inspect all declared fields offline with `rr.metadata_fields("de_rlp")`.

All REST v01 observations are unchecked raw operational data (*ungeprüfte Rohdaten*)
that can change retrospectively or contain sensor glitches. RivRetrieve preserves the
distinction between absent timestamps, explicit JSON `null` values (common in 15-minute
`P15` feeds), valid zeros, and negative values. Negative stages below gauge zero (such
as `-1.89 m` at `2541057900`, *Idar*) and occasional raw negative `P15/Q` sensor
artifacts (such as `-8.999 m³/s` observed at `2698040400`, *Thörlingen*) are returned
unchanged without silent filtering.

## Time, rolling retention, and API limits

LfU RLP's REST documentation leaves its `[Zeitbezug]` time-zone field as an unfilled
template placeholder and does not declare a time zone or day boundary for REST v01.
RivRetrieve therefore keeps `time_zone` as `"unknown"` on every row and refuses UTC
conversion: calling `rr.to_utc(result)` raises `FatalContractError`. Naive `start`
and `end` bounds passed to `rr.fetch(...)` are matched directly against the source's
naive timestamps.

REST v01 serves rolling trailing windows with no historical archive behind these
routes:

- Daily means (`PTM/Q`, `PTM/W`) retain roughly the last 2 years (about 729 days).
- 15-minute series (`P15/Q`, `P15/W`) retain roughly the last 91 days.

A station being listed in the catalogue does not guarantee observations for every
quantity or requested period. When a request extends before the rolling buffer or past
the latest available reading, RivRetrieve marks the uncovered portions as unresolved
in `rr.series(result)` instead of caching them as complete empty data, while covered
sub-windows can accumulate locally with `cache="reuse"`. If a valid station has no
observations in the rolling window, LfU RLP returns `HTTP 404`
(`{"error":"Keine Daten gefunden","code":-2}`), which RivRetrieve reports as a failed
retrieval with warning `source.http_not_found` and never caches as empty. Check
[issues](../usage.md#issues) and `rr.series(result)` before interpreting an empty or
partial result.

LfU RLP's REST documentation marks this API as a draft (*"Entwurf, Feldnamen können
sich noch ändern"*) and states a per-request cap of 500,000 rows and 120 seconds,
alongside a polite-use request to query only as often as needed. Single-station
queries remain well below both caps. Inspect RivRetrieve's request policy offline with
`rr.policy("de_rlp")`; see [Request policies](../request-policies.md).

## Terms and citation

Wasserportal RLP's site-wide [licence page](https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben)
declares Creative Commons Attribution 4.0 International (`CC BY 4.0`) for all data
and services published on the portal:

> Alle hier bereitgestellten Daten und Dienste fallen unter die Lizenz „Creative
> Commons Namensnennung 4.0 International“ (CC BY 4.0).
>
> Die Daten dürfen für den von Ihnen gewünschten Zweck bearbeiten, verändern und
> weiterverbreitet werden. Dabei muss eine den Lizenzvorgaben entsprechende,
> angemessene Urheber- und Rechteangabe erfolgen:
>
> Landesamt für Umwelt RLP. Lizenz: CC BY 4.0. Abgerufen am [Datum des Abrufs].
> Datenstand: [Letzte Änderung]. Link zu den Daten: [URL/GetCapabilities]. Daten
> verändert: [Art der Veränderung].

In English, unofficially: all data and services provided on Wasserportal RLP are
licensed under `CC BY 4.0` and may be used, modified, and redistributed for any
purpose with appropriate attribution naming Landesamt für Umwelt RLP, the `CC BY 4.0`
licence, access date, data status date, link to the data, and a description of any
changes made (for example, stage conversion from `cm` to `m` and coordinate
reprojection from `EPSG:25832` to `EPSG:4326`).

Three older or draft publisher pages still show leftover wording that differs from
the current site-wide `CC BY 4.0` page: `/service/testseite-rest` leaves `[LIZENZ]`
as an unfilled placeholder, `/wasserportal-rlp/nutzungsbedingungen` carries an older
Datenzentrale WWV non-modification notice, and a 2023 GeoPortal RLP ISO-19139 WMS
record still lists `cc-nc-3.0`. Users with strict redistribution requirements should
verify current terms directly with LfU RLP.

Because LfU RLP publishes a parameterized attribution template rather than a fixed
citation string, `rr.describe("de_rlp")` records `CC BY 4.0` without a fixed citation.
Suggested citation composed by RivRetrieve (fill in the bracketed values):

> Landesamt für Umwelt Rheinland-Pfalz (LfU RLP). Wasserportal RLP REST API v01
> (`https://restdienste.rlp-umwelt.de/webservices/lfu/v01/`). Licence: CC BY 4.0
> (`https://creativecommons.org/licenses/by/4.0/`). Accessed [YYYY-MM-DD]. Changes:
> stage converted from cm to m; station coordinates reprojected from EPSG:25832 to
> EPSG:4326.

## Sources

Publisher pages checked on 2026-12-18 and 2026-12-19:

- [Wasserportal RLP](https://wasserportal.rlp-umwelt.de/): publisher and state hydrological portal.
- [REST-Dienste für Messwerte (draft)](https://wasserportal.rlp-umwelt.de/service/testseite-rest): REST v01 endpoints, `EPSG:25832` CRS, draft status, raw-data notice, and 500,000-row / 120 s caps.
- [Wasserportal Lizenz & Quellenangaben](https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben): `CC BY 4.0` grant and German attribution template.
- [Wasserstand und Abfluss](https://wasserportal.rlp-umwelt.de/wasserwirtschaft/wasserstand-und-abfluss): hydrological definitions of stage (`cm` above *Pegelnullpunkt*) and discharge (`m³/s`).
- [Hochwasser-Vorhersagezentrale RLP](https://hochwasser.rlp.de/): secondary operational stage channel used for live cross-checks.

The station count describes the packaged catalogue. The opening example was checked
against a retained 2026-12-19 REST v01 capture. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider port record](https://github.com/RivRetrieve/RivRetrieve/issues/1302)
retain source checks, verification comparisons, and scope limits.
