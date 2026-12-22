# Iceland: Icelandic Meteorological Office (Veðurstofa Íslands)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `is_imo` |
| Country | Iceland |
| Published by | Icelandic Meteorological Office (Veðurstofa Íslands, IMO) |
| Read from | KISTERS WISKI Web X static portal (`vedurstofa.wiskiweb.kisters.cloud`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 67 public river stations (61 `V*` gauges and 6 `vhm*` site-level discharge entries). Availability depends on station, series, and period |
| Station metadata | Station name and water-body name in core columns, plus site identifiers, owner, station type, operational status (19 December 2026 snapshot), creation date, and unknown-unit elevation with `extra=True`. Drainage area is withheld. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("is_imo")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/) (`CC BY 4.0`, Icelandic [Act No. 45/2018](https://www.althingi.is/lagas/nuna/2018045.html)) |
| Agency documentation | [Veðurstofa WISKI Web portal](https://vedurstofa.wiskiweb.kisters.cloud/), [Icelandic Meteorological Office](https://en.vedur.is/) |

Retrieve one week of station-level discharge at `V198` (*Hvalá; Óp*):

```python
import rivretrieve as rr

selection = rr.find(
    provider="is_imo",
    station="V198",
    quantity="discharge",
    variant="station",
)

result = rr.fetch(selection, start="2026-06-01", end="2026-06-07", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
```

Output:

```text
time,time_zone,value,unit
2026-06-01T00:00:00.000000,+00:00,27.938098139871155,m3/s
2026-06-01T01:00:00.000000,+00:00,27.470443212496747,m3/s
2026-06-01T02:00:00.000000,+00:00,27.393074226486338,m3/s
170
()
```

The request returned 170 discharge observations in m³/s from IMO's `Q.U/Cmd_U_FULL_STATION`
series, with zero issues. The preview shows the first three hourly timestamps in UTC
(`+00:00`).

`cache="bypass"`, the default for live `rr.fetch` calls, reads directly from IMO's portal
without reading or writing a local cache. Passing `cache="reuse"` caches retrieved periods
locally so repeated requests for covered windows run offline. Passing `cache="refresh"`
re-downloads cached intervals to pick up upstream quality-control updates. This output was
checked live on 2026-12-21. Published values and quality codes can change during quality
review. See [Usage](../usage.md) for selection options and result handling.

## Who measures, and who publishes

The Icelandic Meteorological Office (*Veðurstofa Íslands*, IMO) operates Iceland's national
hydrometric network and publishes public river observations through its static KISTERS
WISKI Web X portal (`vedurstofa.wiskiweb.kisters.cloud`). No account or API key is required.
RivRetrieve searches the packaged station and series catalogue offline, and `rr.fetch`
reads Zarr v2 observation arrays directly over HTTPS under the shared request policy
(`rr.policy("is_imo")`; see [Request policies](../request-policies.md)). IMO publishes no
numeric rate limit.

The packaged `is_imo` catalogue includes `67` public river stations marked publicly visible
by IMO (`external_web_visible == true` in the portal's filter tables):

- **`61` `V*` station entries** (such as `"V198"`, `"V10"`, and `"V414"`), covering river
  gauges across Iceland, including co-owned station `"V77"` (*Héraðsvötn, Grundarstokkur*,
  operated jointly with the Icelandic Road and Coastal Administration, Vegagerðin).
- **`6` `vhm*` site-level discharge entries** (`"vhm19"`, `"vhm60"`, `"vhm150"`, `"vhm162"`,
  `"vhm218"`, and `"vhm235"`), which IMO publishes at site scope (`Cmd_U_FULL_SITE`) rather
  than under a single `V*` station identifier. RivRetrieve keeps these separate so site-level
  and station-level discharge series are never collapsed.

Non-river lake and glacial-lagoon stations (`"V459"` Kleifarvatn and `"V416"` Jökulsárlón II)
are excluded from the packaged river catalogue.

## What you can retrieve

IMO publishes 11 distinct discharge, stage, and water temperature series types across its
public river stations:

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q.U/Cmd_U_FULL_STATION` (`station`) | Unknown | Unknown | m³/s | m³/s |
| `discharge` | `Q.U/Cmd_U_FULL_SITE` (`site`) | Unknown | Unknown | m³/s | m³/s |
| `stage` | `W.U/Cmd_U_FULL_STATION` (`compiled`) | Unknown | Unknown | m | m |
| `stage` | `W/Cmd_L_SK` (`sensor_sk`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_SK2` (`sensor_sk2`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_BR_S` (`sensor_br_s`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_LB_S` (`sensor_lb_s`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_LB_S1` (`sensor_lb_s1`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_LB_S2` (`sensor_lb_s2`) | Unknown | Unknown | cm | m |
| `stage` | `W/Cmd_L_RD` (`sensor_rd`) | Unknown | Unknown | cm | m |
| `temperature` | `TWater/Cmd_L` | Unknown | Unknown | °C | °C |

Single IMO streams mix daily values, irregular chart breakpoints, hourly points, and
1-to-15 minute event bursts within the same time series, and IMO leaves spacing and
statistic metadata unset. RivRetrieve therefore leaves `frequency` and `statistic` unknown
on all 11 products rather than assuming a fixed cadence or daily mean.

Discharge (`m³/s` to `m3/s`), compiled stage (`m` to `m`), and water temperature (`°C` to
`degC`) require no numerical scaling. Raw stage sensor streams (`W/Cmd_L_*`, variants
`sensor_*`) are published in centimetres; RivRetrieve converts them to metres (`× 0.01`)
while keeping `"cm"` in `source_unit`.

In the packaged `2026-12-19` catalogue snapshot, the `67` stations account for `187`
available station-series pairs and `11` unavailable empty-store pairs:

- **Discharge (`42` stations with available data):** `36` `V*` gauges publish available
  `variant="station"` discharge (plus `8` empty stores marked unavailable), and `6` `vhm*`
  entries publish available `variant="site"` discharge.
- **Stage (`59` stations with available data):** `52` gauges publish available
  `variant="compiled"` stage (plus `3` empty stores marked unavailable), and `53` raw sensor
  series are distributed across `sensor_sk` (`35`), `sensor_lb_s` (`5`), `sensor_br_s` (`4`),
  `sensor_rd` (`4`), `sensor_sk2` (`3`), `sensor_lb_s1` (`1`), and `sensor_lb_s2` (`1`).
- **Water temperature (`40` stations with available data):** `40` gauges publish
  `TWater/Cmd_L` (`variant` unset).

Several gauges publish compiled stage alongside one or more raw sensor streams (for example,
`V102` publishes `compiled`, `sensor_sk`, and `sensor_lb_s`, and `V414` publishes three raw
sensor streams). Inspect available variants and station metadata offline before narrowing
a selection:

```python
import rivretrieve as rr

stage = rr.find(provider="is_imo", station="V102", quantity="stage")
candidates = rr.series(stage)
metadata = rr.metadata(stage)

compiled = rr.pick(stage, variant="compiled")
```

## Stage references, coordinates, and metadata

Stage vertical references (`vertical_reference` and `vertical_datum`) remain unknown across
all eight stage products. IMO publishes heights without a vertical datum field, mixing local
staff-gauge zero values with above-sea-level heights across stations, and some records shift
reference mid-record (for example, `V89` *Múlakvísl, Mýrdalssandur*). Inspect stage magnitudes
at each gauge before comparing levels across stations or periods.

Inspect the declared metadata columns offline with `rr.metadata_fields("is_imo")`, and
retrieve provider-specific fields with `rr.metadata(selection, extra=True)`. Keep these
source limits in mind:

- **Water-body placeholders:** `water_body_name` (from `river`) preserves IMO's `"---"`
  placeholder verbatim on `V486`, `V574`, and `V633` alongside `12` source nulls (including
  the six `vhm*` site-level entries).
- **Operational status snapshot:** `active` (`"Í Rekstri"` on `65` stations, `"0 mælir"` on
  benchmark gauges `V68` and `V321`) reflects the `2026-12-19` listing snapshot and may
  change over time; RivRetrieve treats it as informational only.
- **Unknown-unit elevation:** `station_elevation` is exposed verbatim in `extra=True`
  because IMO labels it *Elevation* (*Hæð yfir sjó*) without stating a unit or vertical
  datum, and `8` gauges (including inland stations such as `V159` and `V486`) carry `0.0`.
  Core `elevation_m` and `elevation_datum` remain `null`.
- **Withheld fields:** Core `drainage_area_km2` is `null` because IMO's upstream
  `catchment_size` column contains repeated copy-paste values across unrelated catchments
  and `0.0` placeholders. Staff manager names and free-text station remarks are also
  withheld.

Coordinates (`latitude` and `longitude`) come directly from IMO's WGS 84 columns
(`crs="EPSG:4326"`).

## Record depth and availability

Published archives extend back across several decades depending on station and product:

- **Discharge and compiled stage:** from `1932-09-01` at `V10` (*Svartá, Reykjafoss*) for
  both `Q.U/Cmd_U_FULL_STATION` and `W.U/Cmd_U_FULL_STATION`.
- **Site-level discharge:** from `1956-08-12` at `vhm19` (*Dynjandisá*).
- **Raw sensor stage:** from `1998-10-01` (`V313` *Brúará, Dynjandi* `sensor_sk`, and
  `V233` `sensor_lb_s`).
- **Water temperature:** from `1999-04-18` at `V289` (*Upptyppingar II*).

IMO's WISKI Web X portal exposes only these continuous Zarr time-series stores; it has no
separate manual spot-gauging endpoint. A station being listed does not guarantee continuous
observations for every requested period, and `11` catalogued pairs (`8` `Q_U_FULL_STATION`
and `3` `W_U_FULL_STATION`, such as `V669` discharge) are marked `unavailable` because their
upstream stores currently contain zero rows. Requesting a period before a station's record
starts or an empty store returns zero rows with an `empty` outcome.

## Time, missing values, and data status

All IMO series use fixed UTC timestamps (`time_zone="+00:00"`) across the entire historical
archive, including across Iceland's April 1968 transition to permanent UTC. Because
timestamps are already on UTC, `rr.to_utc(result)` preserves every timestamp unchanged.

IMO stores a numeric `quality` column alongside every observation value, using 12 codes
published in `internet/metadata/w7/qualities.parquet`:

- `0`: `Excellent`
- `1`: `-`
- `39`, `40`, `41`: `Good`
- `80`: `Fair`
- `99`: `Est High`
- `100`: `Estimated`
- `101`: `Est Low ` (with trailing space as published)
- `120`: `Suspect`
- `200`: `Unchecked`
- `254`: `errorValue`

RivRetrieve never filters or ranks rows by quality code (including `120` `Suspect` and
`254` `errorValue`) and exposes the numeric key and published label under observation
annotation schema `is_imo.quality` (`quality_key` as `Int64`, `quality_code` as `String`).
Any unmapped integer quality key (such as `255`) is kept verbatim in `quality_key` with
`quality_code=None`.

When IMO publishes a `NaN` value at a timestamp (for example, an unmeasured slot paired
with `quality_key=255`), RivRetrieve omits that `NaN` from `result.data` so numeric values
remain finite, and preserves the timestamp and quality key as an unmeasured slot
(`measured=False`) in `rr.annotations(result, schema="is_imo.quality")`.

Retrieve a 90-minute window at `V414` (*Múlakvísl, Léreftshöfuð*, `sensor_lb_s1`) showing
automatic `cm` to `m` conversion, measured quality annotations, and an unmeasured slot:

```python
import polars as pl
import rivretrieve as rr

sensor = rr.find(
    provider="is_imo",
    station="V414",
    quantity="stage",
    variant="sensor_lb_s1",
)

stage_result = rr.fetch(
    sensor,
    start="2026-12-01T08:00:00",
    end="2026-12-01T09:30:00",
    cache="bypass",
)

print(
    rr.annotations(stage_result)
    .select("schema", "name", "dtype", "row_count", "unmeasured_count")
    .rows()
)

annotated = stage_result.to_polars(annotations=True)
print(
    annotated.select("time", "value", "source_unit", "unit", "quality_key", "quality_code")
    .head(3)
    .write_csv(),
    end="",
)

slots = rr.annotations(stage_result, schema="is_imo.quality")
print(
    slots.filter(~pl.col("measured"))
    .select("time", "measured", "quality_key", "quality_code")
    .write_csv(),
    end="",
)
```

Output:

```text
[('is_imo.quality', 'quality_key', 'Int64', 13, 1), ('is_imo.quality', 'quality_code', 'String', 13, 1)]
time,value,source_unit,unit,quality_key,quality_code
2026-12-01T08:00:00.000000,0.0079,cm,m,200,Unchecked
2026-12-01T08:02:00.000000,0.007970000000000001,cm,m,200,Unchecked
2026-12-01T08:03:00.000000,0.0079,cm,m,200,Unchecked
time,measured,quality_key,quality_code
2026-12-01T08:52:30.000000,false,255,
```

This annotation output was checked live on 2026-12-21.

## Terms and citation

IMO publishes its open hydrological data under
[Creative Commons Attribution 4.0 International (`CC BY 4.0`)](https://creativecommons.org/licenses/by/4.0/),
in accordance with Iceland's [Act No. 45/2018](https://www.althingi.is/lagas/nuna/2018045.html)
on the reuse of public sector information. RivRetrieve's MIT licence applies to RivRetrieve
code only; observations and packaged catalogue metadata remain subject to IMO's `CC BY 4.0`
terms recorded in `rr.describe("is_imo")`.

IMO's portal states the following attribution requirement verbatim (also returned in
`result.provenance.citation` and `rr.describe("is_imo")["citation"]`):

> When open data from the Icelandic Meteorological Office is used under this licence, the source of the information (the Icelandic Meteorological Office), the name of the dataset, and the licence terms must always be cited.

Suggested citation (composed by RivRetrieve, not publisher wording):

> Icelandic Meteorological Office (Veðurstofa Íslands). Hydrological observation time series, station `<station_id>` (`<product_id>`), accessed via `vedurstofa.wiskiweb.kisters.cloud` on `<YYYY-MM-DD>`. Licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).

If you modify or aggregate retrieved data, indicate what changes were made as required by
`CC BY 4.0`.

## Sources

Publisher portals, metadata tables, and legal references checked in December 2026:

- [Veðurstofa WISKI Web portal (`vedurstofa.wiskiweb.kisters.cloud`)](https://vedurstofa.wiskiweb.kisters.cloud/):
  public station filter tables (`surface_water_discharge.parquet`,
  `surface_water_level.parquet`, `surface_water_temperature.parquet`), quality-code lookup
  (`qualities.parquet`), portal configuration (`config.json`, UTC fetch timezone and
  `EPSG:4326` projection), and Zarr v2 time-series stores.
- [Icelandic Meteorological Office (`en.vedur.is`)](https://en.vedur.is/): agency overview
  and hydrological monitoring context.
- [Creative Commons Attribution 4.0 International (`CC BY 4.0`)](https://creativecommons.org/licenses/by/4.0/)
  and Icelandic [Act No. 45/2018](https://www.althingi.is/lagas/nuna/2018045.html): open-data
  licence and attribution terms.

The station count (`67`) and series counts (`187` available, `11` unavailable) describe the
packaged catalogue snapshot (`2026-12-19`). Live example outputs were checked on 2026-12-21.
A successful example retrieval does not establish continuous coverage across other dates,
stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs, E-STREAMS hydrological cross-check, historical-reach probes,
and controlled verification commands.
