# Italy (Emilia-Romagna): ARPAE SIMC

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_arpae` |
| Country | Italy (Emilia-Romagna) |
| Published by | Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC), Bologna |
| Read from | ARPAE OpenData Python-Eve REST API (`apps.arpae.it/REST/`), static Po instantaneous feed (`dati-simc.arpae.it`), and Meteozen `rt_data` (`simc.arpae.it/meteozen/rt_data/`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 380 flowing-water river and canal gauges (525 selectable series). Availability depends on station, quantity, variant, and period |
| Station metadata | Station name, water-body name, elevation, and basin, administrative, operator, and gauge-zero (`river_gauge_datum`) fields in `extra=True` (drainage area is not published). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (separate pacing across `eve_rest`, `dati_simc`, and `rt_data`). Inspect with `rr.policy("it_arpae")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by ARPAE | Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0); mandatory attribution (`Arpae Emilia-Romagna`, `https://www.arpae.it/`, licence link, and modification notice) |
| Agency documentation | [ARPAE Open Data portal](https://dati.arpae.it/), [ARPAE Legal & Copyright (CC BY 4.0)](https://www.arpae.it/it/note-legali-e-copyright), [DB-All.e time-range specification](https://arpa-simc.github.io/dballe/general_ref/tranges.html), [Meteozen `rt_data` API doc](https://simc.arpae.it/meteozen/rt_data/apidoc) |

Retrieve the validated 2024 daily mean discharge record at station `11255`, Bobbio
on the Trebbia:

```python
import rivretrieve as rr

selection = rr.find(
    provider="it_arpae",
    station="11255",
    quantity="discharge",
    variant="discharge_daily_mean",
)

result = rr.fetch(selection, start="2024-01-01", end="2024-12-31", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
print(rr.series(result, annotations=True)["validation_status"].to_list())
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,+00:00,26.92,m3/s
2024-01-02T00:00:00.000000,+00:00,52.79,m3/s
2024-01-03T00:00:00.000000,+00:00,30.16,m3/s
366
()
['annali_validated']
```

The request returns 366 validated daily mean discharges in `m3/s` from ARPAE's
*Annali Idrologici* collection across leap year 2024, preserving ARPAE's
published UTC `reftime` verbatim (see
[Time, vertical reference, and availability limits](#time-vertical-reference-and-availability-limits)).
Because active *Annali* gauges such as `11255` publish both validated historical
daily means (`discharge_daily_mean`) and a 15-day rolling real-time daily mean
tail (`discharge_daily_mean_realtime`), passing `variant="discharge_daily_mean"`
disambiguates the two `frequency="P1D"`, `statistic="mean"` series.
`rr.series(result, annotations=True)` exposes `validation_status`,
`dballe_network`, and `river_gauge_datum_m` from `it_arpae.series`. The empty
tuple `()` in `result.issues` indicates no transport, parsing, or gap issues.
Attribution is required whenever using ARPAE data; see
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, requests ARPAE directly
without reading or writing a local cache. Passing `cache="reuse"` stores
downloaded historical Eve intervals locally so repeated queries within the
cached span avoid re-downloading from ARPAE, while rolling real-time feeds
record observation-level coverage rather than certifying rolling windows as
empty history; pass `cache="refresh"` to re-fetch already cached intervals. This
output was verified against live captures from 2026-11-30. See
[Usage](../usage.md) for selection options and result handling.

## Who measures, and who publishes

**Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC)** operates the
regional hydro-meteorological network **RIRER** (*Rete Idrometeorologica
Regionale dell'Emilia-Romagna*) on behalf of Regione Emilia-Romagna and is the
historical successor to the former national SIMN compartments of Parma and
Bologna. Validated *Annali Idrologici* daily discharge records reach back to
`1921` on long-running gauges such as `11281` (Pontelagoscuro on the Po,
verified back to `1923-01-02`).

No API key or registration is required. RivRetrieve filters the packaged
catalogue offline and fetches observations on demand from ARPAE's public JSON
and NDJSON endpoints. Request pacing is separated across ARPAE's three upstream
services (`it_arpae.eve_rest`, `it_arpae.dati_simc`, and `it_arpae.rt_data`),
which you can inspect offline with `rr.policy("it_arpae")` (see
[Request policies](../request-policies.md)):

```python
station = rr.find(provider="it_arpae", station="11255")
series_table = rr.series(station)
station_info = rr.metadata(station)
request_policy = rr.policy("it_arpae")
```

The packaged `it_arpae` catalogue covers **380 flowing-water river and canal
stations** (`EPSG:4326`, 525 selectable series):

- **376 stations** from ARPAE's curated OpenData registry
  (`apps.arpae.it/REST/meteo_opendata_stazioni`), keeping ARPAE's native numeric
  `_id` strings (such as `"11255"` and `"3028"`).
- **4 additional Po mainstem gauges** from `portata_istantanea.json` in the
  `fidupo` inter-agency network (*Spessa Po*, *Cremona*, *Borgoforte*, and
  *Sermide*), identified by their native DB-All.e station keys (such as
  `"-/999503,4512860/fidupo"`).
- **Co-located *Annali* vs *Telemetry* station `_id`s:** At `123` physical
  sites (`119` numeric station pairs plus `4` *Annali* and `fidupo` pairs),
  ARPAE assigns one `_id` to the historical *Annali* (`idrtl9`) station (for
  example `11272` Boretto) and a separate `_id` to the co-located real-time or
  Po telemetry station at the same coordinates (for example `3028` Boretto).
  RivRetrieve keeps these native identifiers separate so potentially different
  gauge zeros (*zero idrometrico*) are never conflated; the two sets carry
  disjoint variants with zero series duplication.
- **Cross-border stations:** Cross-border Po mainstem and Apennine headwater
  gauges published by ARPAE (in Veneto, Lombardy, Tuscany, Liguria, and Marche)
  are retained as published.
- **Excluded non-flowing water bodies:** Marine and coastal tide or sea-temperature
  datasets (`B22037`, `B22038`, `B22043`), dam reservoirs (`Invaso` `3004` /
  `12519`, `Suviana` `5564` / `12529`), and off-channel flood-detention basins
  (`Accursi cassa` `3108`, `Brocchetti cassa` `3110`, `Cardinala Cassa`
  `3112` / `12517`, `Cassa Bentivoglio` `53150`, `Cassa Bentivoglio Navile`
  `53151`, `Polesera Cassa` `53237`) are excluded from the flowing-water
  catalogue.

## What you can retrieve

ARPAE-SIMC publishes hydrological observations across three complementary
streams (`525` selectable series in total: `133` `discharge_daily_mean`, `18`
`discharge_daily_mean_realtime`, `7` `discharge_subdaily_realtime`, `130`
`stage_daily_noon`, `233` `stage_subdaily_telemetry`, and `4`
`water_temperature_subdaily_realtime`):

1. **Historical and live OpenData REST (`apps.arpae.it/REST/`):** Full-record
   validated *Annali* daily mean discharge, validated *Annali* daily noon stage,
   and live sub-daily telemetry stage.
2. **Rolling 10-day Po instantaneous discharge (`dati-simc.arpae.it`):**
   Sub-daily instantaneous discharge for `7` Po mainstem gauges (`3` `simnpr` and
   `4` `fidupo`). ARPAE does not publish a fixed cadence metadata field for this
   feed, so its frequency remains `Unknown` (`None`) even though observed
   samples currently arrive at sub-daily intervals. Co-requested Po gauges share
   one HTTP `GET` request.
3. **Rolling 15-day Meteozen `rt_data` (`simc.arpae.it/meteozen/rt_data/`):**
   Recent 15-day daily mean discharge tail (`18` active `idrtl9` gauges) and
   sub-daily river water temperature (`4` active flowing-water gauges, converted
   from Kelvin `K` to `degC`). ARPAE does not declare a sampling frequency field
   for the instantaneous water-temperature stream, so its frequency remains
   `Unknown` (`None`).

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `discharge_daily_mean` (`meteo_opendata_stazioni_annali_portata_media_giornaliera`) | `P1D` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_daily_mean_realtime` (`0,0,86400/1,-,-,-/B13226`) | `P1D` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_subdaily_realtime` (`portata_istantanea:B13226`) | Unknown | Instantaneous | `M**3/S` | `m3/s` |
| `stage` | `stage_daily_noon` (`meteo_opendata_stazioni_annali_livello_idrometrico_giornaliero`) | `P1D` | Instantaneous | `M` | `m` |
| `stage` | `stage_subdaily_telemetry` (`meteo_opendata_stazioni_livello_idrometrico`) | Unknown | Instantaneous | `M` | `m` |
| `temperature` | `water_temperature_subdaily_realtime` (`254,0,0/1,-,-,-/B13082`) | Unknown | Instantaneous | `K` | `degC` |

- **Water temperature unit conversion (`K` to `degC`):** ARPAE publishes `B13082`
  water temperature in Kelvin (`K`). RivRetrieve converts values to degrees
  Celsius (`value - 273.15`, `degC`) while preserving `source_unit="K"`.
- **Published `null` values vs absent dates:** ARPAE's Eve REST and `rt_data`
  endpoints include explicit `"value": null` records for unmeasured slots (for
  example Spessa Po `11265` in July and August 1990). RivRetrieve preserves
  these as `null` rows distinct from absent dates.

## Source annotations

RivRetrieve preserves ARPAE's validation regime, DB-All.e network identifier,
and published gauge-zero elevation as declared series annotations while leaving
`result.data` unmodified:

- **Series annotations (`it_arpae.series`):** Access via
  `rr.series(result, annotations=True)` or
  `rr.annotations(result, schema="it_arpae.series")`:
  - `validation_status` (`String`): `"annali_validated"` for validated *Annali*
    collections versus `"operational_telemetry"` for unvalidated real-time
    telemetry and rolling feeds. Not a RivRetrieve quality ranking.
  - `dballe_network` (`String`): DB-All.e network code (`idrtl9`, `simnpr`,
    `simnbo`, `spdsra`, `idrost`, `fidupo`).
  - `river_gauge_datum_m` (`Float64`, nullable): Published `river_gauge_datum`
    (*zero idrometrico*) elevation in metres a.s.l. when published on
    `apps.arpae.it/REST/meteo_opendata_stazioni`, or `null` when unpublished.

## Time, vertical reference, and availability limits

- **UTC year-round (`+00:00`):** Every ARPAE-SIMC API emits timestamps in UTC
  year-round with no daylight-saving-time jumps or ambiguous fold hours.
- **Daily mean discharge uses DB-All.e end-of-interval `reftime` (preserved
  verbatim):** Per ARPA-SIMC's official
  [DB-All.e time-range specification](https://arpa-simc.github.io/dballe/general_ref/tranges.html),
  for statistically processed variables (`timerange = [0, 0, 86400]`,
  `pindicator = 0` Average, `P2 = 86400 s`), the published `reftime` is the
  **validity time at the end of the 24-hour interval**:
  - A row stamped `2024-01-02T00:00:00+00:00` represents the 24-hour average
    over `[2024-01-01 00:00Z, 2024-01-02 00:00Z)` (calendar day `2024-01-01`).
  - **RivRetrieve preserves ARPAE's published `reftime` verbatim** without
    shifting timestamps. If you align `discharge_daily_mean` or
    `discharge_daily_mean_realtime` against start-of-day datasets (such as
    ARPAE's calendar-indexed `meteo_disponibilita_idrica`), subtract `1 day`
    from `time`.
- **Daily *Annali* stage is an instantaneous noon reading, not a daily mean:**
  `stage_daily_noon` declares `timerange = [254, 0, 0]` (`Instantaneous`) and is
  stamped at `11:00:00+00:00` (`12:00 CET` fixed standard time year-round,
  both winter and summer).
- **Stage vertical reference (`gauge_zero`) and datum:** Both `stage_daily_noon`
  and `stage_subdaily_telemetry` are referenced to each station's local *zero
  idrometrico* (`vertical_reference="gauge_zero"`). Negative stage values (for
  example `-1.24 m` at Boretto `3028` or `-6.95 m` at Cremona `11283`) are valid
  physical readings below local gauge zero and are preserved verbatim. Because
  ARPAE does not publish a named vertical datum code in its JSON APIs,
  `vertical_datum` remains unset (`None`). Do not add general station
  `elevation_m` (`height`) from `rr.metadata(...)` to `gauge_zero` stage readings;
  use the `river_gauge_datum_m` series annotation where published.
- **Horizontal CRS and metadata:** All `380` station coordinates are published
  in `EPSG:4326` (WGS84). Station metadata (`rr.metadata(...)`) exposes station
  name (`name`), water-body name (`subbasin_name`), and station elevation
  (`height`, in `m`) in core `elevation_m`; `drainage_area_km2` is `null`
  because drainage area is not published in ARPAE's JSON APIs (no drainage-area
  field is declared in `rr.metadata_fields("it_arpae")`). Passing `extra=True`
  appends `basin_name`, `macroarea_name`, `region_name`, `province_name`,
  `municipality_name`, `owner`, `maintainer`, and `river_gauge_datum` (in `m`,
  with no named vertical datum).
- **Rolling feeds are snapshot-bounded:** `discharge_subdaily_realtime` covers
  only the latest 10 days, while `discharge_daily_mean_realtime` and
  `water_temperature_subdaily_realtime` cover only the latest 15 days. Queries
  for older dates on rolling products return empty results, and `cache="reuse"`
  records observation-level cache coverage rather than certifying rolling windows
  as empty history.
- **Historical water temperature (`2006` to present) is not currently integrated:**
  Long-term `B13082` water temperature (8 stations total) is currently archived
  only inside multi-gigabyte whole-network monthly meteorological `.json.gz`
  archives and is deferred until ARPAE exposes a dedicated station dataset on
  `apps.arpae.it/REST/`.

## Terms and citation

ARPAE-SIMC releases its open data under
**Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)**
([arpae.it/it/note-legali-e-copyright](https://www.arpae.it/it/note-legali-e-copyright),
[creativecommons.org/licenses/by/4.0/deed.it](https://creativecommons.org/licenses/by/4.0/deed.it)).
Both `rr.describe("it_arpae")` and `result.provenance` expose the CC BY 4.0
licence and citation string. Commercial use and redistribution are permitted
provided you:

1. Cite **"Arpae Emilia-Romagna"** and `https://www.arpae.it/`.
2. Link to the licence (`https://creativecommons.org/licenses/by/4.0/deed.it`).
3. Indicate if modifications were made (for example Kelvin-to-Celsius unit
   conversion).

Suggested citation:

> Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (https://www.arpae.it/), CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/deed.it). Water temperature values converted by RivRetrieve from native Kelvin (K) to degrees Celsius (degC).

## Sources

Publisher portals, APIs, specifications, and legal terms checked on 2026-11-30:

- [ARPAE Open Data portal (`dati.arpae.it`)](https://dati.arpae.it/) and
  ARPAE OpenData Python-Eve REST API (`https://apps.arpae.it/REST/`): curated
  station registry (`meteo_opendata_stazioni`), dataset catalogue
  (`meteo_opendata_stazioni_dataset`), validated *Annali* daily mean discharge
  and daily noon stage, and live sub-daily telemetry stage.
- [ARPAE-SIMC static open-data archive (`dati-simc.arpae.it`)](https://dati-simc.arpae.it/opendata/osservati/portata_istantanea/portata_istantanea.json):
  rolling 10-day Po mainstem instantaneous discharge feed (`simnpr` and `fidupo`).
- [Meteozen `rt_data` API (`simc.arpae.it/meteozen/rt_data/apidoc`)](https://simc.arpae.it/meteozen/rt_data/apidoc):
  station basin/subbasin and DB-All.e network metadata (`/stations`,
  `/archivesummary`) and rolling 15-day daily mean discharge and water
  temperature (`/timeseries/`).
- [DB-All.e time-range specification](https://arpa-simc.github.io/dballe/general_ref/tranges.html):
  end-of-interval `reftime` convention for `timerange = [0, 0, 86400]` daily
  averages and instantaneous `timerange = [254, 0, 0]` observations.
- [ARPAE Legal & Copyright (`arpae.it/it/note-legali-e-copyright`)](https://www.arpae.it/it/note-legali-e-copyright)
  and [CC BY 4.0 deed (`creativecommons.org/licenses/by/4.0/deed.it`)](https://creativecommons.org/licenses/by/4.0/deed.it):
  open-data licensing and attribution requirements.

The station count (`380`) and product count (`6`) describe the packaged
catalogue snapshot (`2026-11-30`). Live example outputs were checked on
`2026-11-30`. A successful example retrieval does not guarantee continuous
coverage across other dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs and verification commands.
