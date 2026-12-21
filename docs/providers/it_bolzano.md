# Italy (South Tyrol): Provincia Autonoma di Bolzano

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_bolzano` |
| Country | Italy |
| Published by | Provincia Autonoma di Bolzano – Alto Adige / Autonome Provinz Bozen – Südtirol, Agenzia per la Protezione civile (Ufficio Idrologia e dighe) |
| Read from | Open Meteo Data v1 REST API (`geoservices.buergernetz.bz.it/services/meteo/v1/timeseries`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 55 (52 active, 3 retired). Availability depends on station and quantity |
| Station metadata | Station name (Italian verbatim), elevation (`m`, unstated vertical datum), multilingual station names (`NAME_D`/`NAME_DE`, `NAME_L`/`NAME_LD`, `NAME_E`/`NAME_EN`), and `source_scopes` (`extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("it_bolzano")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by the publisher | [Creative Commons CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) (`CC0 1.0`) |
| Agency documentation | [Provincial open-data record (`data.civis.bz.it`)](https://data.civis.bz.it/dataset/misure-meteo-e-idrografiche), [Meteo Alto Adige hydrography](https://meteo.provincia.bz.it/idrografia.asp) |

Retrieve three days of discharge at station `89940PG`, ADIGE A SALORNO:

```python
import rivretrieve as rr

selection = rr.find(
    provider="it_bolzano",
    station="89940PG",
    quantity="discharge",
)

result = rr.fetch(selection, start="2026-12-15", end="2026-12-17", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-12-15T00:00:00.000000,+01:00,71.957,m3/s
2026-12-15T00:10:00.000000,+01:00,71.957,m3/s
2026-12-15T00:20:00.000000,+01:00,71.957,m3/s
432
[('info', 'provenance.citation_not_established')]
```

The request returned 432 readings in m³/s over the three days; the preview shows
the first three. The informational issue `provenance.citation_not_established`
means the packaged provider catalogue has no mandatory citation under CC0 1.0.
It does not mean retrieval failed. `cache="bypass"` queries the provincial API
directly rather than reading from a local cache. This output was checked on
2026-12-18. Because the API publishes unvalidated raw telemetry, a later run on
a recent window can return additional or revised rows.
See [Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

The Ufficio Idrologia e dighe (Amt für Hydrologie und Stauanlagen) within the
Agenzia per la Protezione civile (Agentur für Bevölkerungsschutz) of the
Autonomous Province of Bolzano – South Tyrol operates the hydrometric network.
Informatica Alto Adige S.p.A. / Südtiroler Informatik AG (SIAG) hosts the
public Open Meteo Data v1 service on `geoservices.buergernetz.bz.it` and the
companion WFS service on `geoservices1.civis.bz.it`. No API key or account is
required.

Station identifiers (`station_id`) use the province's five-digit station code
with the `PG` (*Pegel*, river gauge) suffix, such as `89940PG`. The packaged
catalogue holds 55 gauging stations and excludes lake stations (`*SE`),
groundwater piezometers (`*GW`), and weather stations (`*MS`, `*SF`, `*WS`):

- **52 active stations** from `v1/stations` (all with published coordinates
  matching `EPSG:4326`). These include two valley-floor drainage ditches
  (`86550PG`, `89357PG`) and one diverted river stretch (`43350PG`).
- **3 retired stations** from the official CC0 WFS layer
  `p_bz-Hydrology:GaugingStations` that no longer appear in `v1/stations` but
  still serve historical observations on `v1/timeseries`. Each is kept under
  its own distinct `station_id` with coordinates transformed from `EPSG:25832`
  to `EPSG:4326`:
  - `22330PG` (*Passirio a Saltusio*): intermittent `Q` from 2014-08 to
    2017-12, and brief `W` in late December 2017.
  - `36750PG` (*Rio Ridanna a Vipiteno*, superseded by `36770PG`): `Q` and `W`
    from 2014-08-01 to 2022-11-15.
  - `91850PG` (*Drava a Versciaco*, superseded by `91950PG`): `Q` and `W` from
    2014-08-01 to 2022-09-28, and `WT` from 2018-04-02 to 2022-09-28.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q` | `Unknown` | `Unknown` | m³/s | m³/s |
| `stage` | `W` | `Unknown` | `Unknown` | cm | m |
| `temperature` | `WT` | `Unknown` | `Unknown` | °C | °C |

Product identifiers match the exact native sensor codes (`Q`, `W`, `WT`) so you
can compare RivRetrieve outputs directly against prior downloads from the
provincial service. Suspended sediment concentration (`SSTF`, mg/l) is excluded
because RivRetrieve currently covers discharge, stage, and water temperature.

The catalogue includes all 150 verified station-sensor pairs that serve
observations on `v1/timeseries` across the 55 gauges (46 `Q`, 55 `W`, 49 `WT`).
In addition to the 127 active pairs listed in `v1/sensors` and 7 retired pairs,
16 active stations serve `Q` on `v1/timeseries` without appearing in
`v1/sensors`:

- 3 active stations with ongoing `Q` records (`15570PG`, `43350PG`, `89357PG`).
- 13 active stations with intermittent historical `Q` records ending on
  2016-02-15 (`30350PG`, `31950PG`, `35850PG`, `36250PG`, `45750PG`, `48750PG`,
  `54970PG`, `61750PG`, `63870PG`, `71550PG`, `78970PG`, `87550PG`, `91350PG`).

A station being listed does not guarantee that it has data for every requested
period. For example, `43350PG` has a gap spanning all of 2025 before resuming
in 2026.

The API documentation describes the feed as high-resolution unvalidated raw
data without declaring a fixed sampling interval, aggregation statistic,
timestamp anchor, or stage vertical reference. `Frequency`, `Statistic`, and
vertical reference therefore stay `Unknown` in RivRetrieve. In sampled records
from 2015 through 2026, readings arrive at 10-minute spacing (600 s), and
paired `Q` and `W` observations at `89940PG` follow a one-to-one stage-discharge
relation, consistent with rating-curve conversion. No per-observation quality
flags are published.

RivRetrieve converts stage `W` from centimetres to metres (dividing by 100) and
retains the native unit string (`cm`) in `source_unit`. Missing timestamps are
absent rows rather than null placeholders; explicit JSON `null` values, when
present, are kept as `null` floats. Negative raw readings and zeros are
preserved unchanged (for example, `89357PG` has negative discharge values down
to -0.001 m³/s and `91850PG` has negative stage values down to -25.5 cm).
Unvalidated raw spikes (such as a 1,228.9 m³/s spike in retired `22330PG` `Q`)
are also preserved unchanged; apply your own quality control before analysis.

For station metadata, `rr.metadata(selection)` populates core `station_name`
from verbatim Italian station names (`NAME_I` under scope `v1_stations` for the
52 active gauges, and `NAME_IT` under scope `wfs_gauging_stations` for the 3
retired gauges; both native columns remain visible in `extra=True`). Passing
`extra=True` also exposes verbatim German (`NAME_D` / `NAME_DE`), Ladin
(`NAME_L` / `NAME_LD`), and English (`NAME_E` / `NAME_EN`) station names
together with `source_scopes` (retired station `22330PG` preserves the
published literal string `"NULL"` in WFS `NAME_EN`).
Core `elevation_m` is populated in metres under the same two non-overlapping
scopes (`ALT` for active gauges, `ELEVATION` for retired gauges). The source
documentation describes altitude only as metres above sea level without naming a
vertical datum. Station `14750PG` (*Adige – Stava*) carries `ALT = 0` in the
source (and `ELEVATION = 0` in WFS), which RivRetrieve keeps verbatim. On 37 of
the 52 active stations, `v1/stations` `ALT` differs from WFS `ELEVATION` by up
to 14.0 m. Separate water-body name and gauge-level drainage area fields are not
published (`water_body_name` and `drainage_area_km2` are `null`).

## Time, time zones and availability

Timestamps from `v1/timeseries` are reported in `Europe/Rome` local legal time
with explicit `CET` (`+01:00` in winter) and `CEST` (`+02:00` in summer)
suffixes. Naive `start` and `end` bounds passed to `rr.fetch(...)` are
interpreted as `Europe/Rome` local dates. RivRetrieve requests complete local
calendar days (`00:00` to `23:59`) so query boundaries never land inside the
autumn daylight-saving fallback hour (`02:00` to `02:59`), where the API drops
the earlier `CEST` fold on sub-hour queries. During autumn fallback, both folds
stay distinct via their `+02:00` and `+01:00` `time_zone` values. Call
`rr.to_utc(result)` to convert observations onto a uniform UTC axis.

The online archive begins on **2014-08-01** (`36750PG` starts at
`2014-08-01T01:10:00+02:00`; many stations start later, such as `89940PG` on
2018-03-03). Earlier historical records are not exposed on this anonymous API.

The API silently truncates responses at 120,000 rows, keeping the newest rows
and dropping older ones. If a response ever reaches 120,000 rows, RivRetrieve
reports an error issue (`source.unsupported_structure`) instead of caching or
returning silently truncated data.

The API returns an empty JSON array (`[]`) with HTTP 200 for periods with no
recorded observations. For historical windows ending at least one hour before
retrieval, RivRetrieve records an empty interval that can be reused from cache.
For near-realtime or future windows ending within one hour of retrieval or in
the future, empty responses remain unresolved so they are not cached as
permanently empty.

## Terms and citation

The provincial open-data catalogue (`data.civis.bz.it`) publishes both the
measurement service and the gauging-station layer under `Creative Commons
CCZero` (`cc-zero`), harvested into Italy's national catalogue (`dati.gov.it`)
as:

> Creative Commons CC0 1.0 Universale - Public Domain Dedication (CC0 1.0)

The official API documentation states:

> Bei den Messdaten handelt es sich um hochaufgelöste und NICHT validierte
> Rohdaten.

> I dati di misurazione sono dati grezzi NON validati, ad alta risoluzione.

In English, unofficially: the measurement data are high-resolution, unvalidated
raw data.

CC0 1.0 imposes no mandatory attribution or citation template. For
traceability, the following is a **suggested citation** (not a publisher
requirement):

> Provincia Autonoma di Bolzano – Alto Adige, Agenzia per la Protezione
> civile, Ufficio Idrologia e dighe. *Misure meteo e idrografiche* (Open Meteo
> Data v1, `https://geoservices.buergernetz.bz.it/services/meteo/v1/timeseries`).
> Retrieved via RivRetrieve on [date], station [station_id], sensor [Q/W/WT].

## Sources

Publisher pages checked on 2026-12-18:

- [Provincial open-data catalogue: *Misure meteo e idrografiche*](https://data.civis.bz.it/dataset/misure-meteo-e-idrografiche): service links, API documentation PDFs, and licence metadata.
- [Provincial open-data catalogue: *Stazioni idrometriche dell'Ufficio Idrologia e dighe*](https://data.civis.bz.it/dataset/stazioni-idrometriche-dell-ufficio-idrologia-e-dighe): WFS `GaugingStations` layer and licence metadata.
- [National open-data portal (`dati.gov.it`)](https://www.dati.gov.it/): CC0 1.0 Universal licence URIs for all service resources.
- [Meteo Alto Adige hydrography](https://meteo.provincia.bz.it/idrografia.asp): operator overview and hydrological bulletins.

The station count describes the packaged catalogue. The example was retrieved
live on 2026-12-18. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider research record](https://github.com/RivRetrieve/RivRetrieve/issues/1306)
retain commands, source checks, and limits of these checks.
