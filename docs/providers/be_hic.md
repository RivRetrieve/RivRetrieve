# Belgium (Flanders): Waterinfo HIC

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `be_hic` |
| Country | Belgium (Flanders, plus one cross-border Meuse gauge in the Netherlands) |
| Published by | Flanders Hydraulics Research, Hydrological Information Centre (HIC), Department of Mobility and Public Works (MOW) |
| Read from | Official HIC KiWIS REST service (`hicws.vlaanderen.be/KiWIS/KiWIS`, `datasource=4`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 259 surface-water gauges (258 in Belgium, 1 cross-border gauge in the Netherlands). Availability depends on station, series, and period |
| Station metadata | Station name, water-body name, and non-PII KiWIS station, basin, datum, and tidal-reference discovery attributes (`extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None (anonymous TYPE 1 public access; HIC also offers authenticated TYPE 2/3 OAuth2 accounts outside RivRetrieve's current scope) |
| Request policy | HIC Webservices Manual section 2.2 instructs sequential calls with a pause between requests; section 2.3 caps each response at 250,000 values. Inspect with `rr.policy("be_hic")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Terms | HIC reserves all intellectual property rights; data are intended for information and non-commercial purposes; source attribution required (`Flanders Hydraulics Research. Measurements and forecasts from the database of the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj].`) |
| Agency documentation | [HIC Webservices portal](https://hicws.vlaanderen.be/), [Manual for the use of webservices HIC (PDF)](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf), [Waterinfo.be](https://www.waterinfo.be/) |

Retrieve three days of daily mean discharge at station `dem02a-1066`,
`Aarschot Afwaarts/Demer`:

```python
import rivretrieve as rr

selection = rr.find(
    provider="be_hic",
    station="dem02a-1066",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2024-07-01", end="2024-07-03T23:59:59", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2024-07-01T00:00:00.000000,+01:00,23.97,m3/s
2024-07-02T00:00:00.000000,+01:00,15.89,m3/s
2024-07-03T00:00:00.000000,+01:00,15.58,m3/s
3
[('info', 'provenance.license_not_established')]
```

The request returned three daily means in m³/s from HIC's `DagGem` series.
`time_zone` stays `+01:00` even in July because HIC KiWIS stores every river
series on fixed Central European Time (`UTC+01:00`, `station_utcoffset="-60"`)
throughout the year; see
[Time, missing values, and data status](#time-missing-values-and-data-status).

The informational issue `provenance.license_not_established` means the packaged
provider catalogue leaves the software licence unset (`None`) because HIC
reserves intellectual property rights and states data are intended for
information and non-commercial purposes. It does not indicate a retrieval
failure or mean attribution is optional; see
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, queries HIC KiWIS
directly without reading or writing a local cache. Passing `cache="reuse"`
stores retrieved observations locally so repeated requests for covered periods
run offline. Passing `cache="refresh"` re-downloads cached intervals to pick up
upstream quality-control updates. This output was checked live on 2026-12-30.
Published values and quality codes can change during quality review. See
[Usage](../usage.md) for selection options and result handling.

## Who measures, and who publishes

The Hydrological Information Centre (HIC) of Flanders Hydraulics Research
(*Waterbouwkundig Laboratorium*, Department of Mobility and Public Works)
operates the hydrological monitoring network on Flanders' navigable waterways
and inland tidal rivers (including the Zeeschelde, Rupel, Dijle, Nete, Durme,
Demer, Dender, Leie, Bovenschelde, and Maas/Meuse). Unnavigable Flemish
watercourses are managed separately by the Flanders Environment Agency (VMM,
tracked independently from `be_hic`), and Walloon waterways are covered by
[`be_wal`](be_wal.md).

HIC publishes public observations through its KISTERS KiWIS `queryServices`
endpoint (`datasource=4`) listed in Table 2 of the
[HIC Webservices Manual](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf).
The packaged `be_hic` catalogue includes `259` geolocated surface-water gauges
(`258` in Belgium plus cross-border Dutch Rijkswaterstaat Meuse gauge
`SINT-WL1-1060`, *Sint-Pieter Noord rkm 10.8/Maas*).

No API key or account is required. RivRetrieve uses anonymous TYPE 1 public
access and searches the packaged station and series catalogue offline, while
`rr.fetch` requests observations over HTTPS under the shared request policy
(`rr.policy("be_hic")`; see [Request policies](../request-policies.md)). HIC
Manual section 2.2 instructs users to send requests sequentially with a pause
between calls (`minimum_interval_seconds=1.0`, `max_in_flight=1`) and warns that
parallel scripts overload the service. HIC also documents authenticated TYPE 2
and TYPE 3 OAuth2 client-credentials access (`https://hicwsauth.vlaanderen.be/auth`)
for partner organizations; RivRetrieve currently implements anonymous TYPE 1
access only.

Out-of-scope Table 2 groups (water quality parameters such as chlorophyll,
conductivity, salinity, pH, turbidity, and dissolved oxygen; suspended sediment
and flow velocity/direction; precipitation; astronomical tidal predictions; and
ensemble forecasts) and non-Table-2 internal groups are excluded from `be_hic`.

## What you can retrieve

HIC KiWIS publishes `11` hydrological series types across discharge (`Q`,
`Q_uitHstuwen`), non-tidal navigable waterway stage (`H`), inland tidal river
stage (`W`), and water temperature (`WT`), totaling `893` active station-series
pairs across the `259` stations:

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q / DagGem` | `P1D` | Mean | m³/s | m³/s |
| `discharge` | `Q / 60Gem` | `PT1H` | Mean | m³/s | m³/s |
| `discharge` | `Q / Pv` | Unknown | Unknown | m³/s | m³/s |
| `stage` | `H / DagGem` | `P1D` | Mean | m | m |
| `stage` | `H / 60Gem` | `PT1H` | Mean | m | m |
| `stage` | `H / Pv` | Unknown | Unknown | m | m |
| `stage` | `W / Pv.10` | `PT10M` | Unknown | m | m |
| `stage` | `W / Pv.HWLW` | Unknown | Unknown | m | m |
| `stage` | `W / Pv.HW` | Unknown | Maximum | m | m |
| `stage` | `W / Pv.LW` | Unknown | Minimum | m | m |
| `temperature` | `WT / Pv` | Unknown | Unknown | °C | °C |

All source values are already in canonical SI units (`m³/s`, `m`, and `°C`), so
RivRetrieve applies no numerical scaling. In `rr.series(...)`, `published_id`
and `variant` hold the numeric KiWIS time-series identifier (`ts_id`, such as
`"62312010"` for daily mean discharge at `dem02a-1066`).

Key series groups included in the `893` active station-series pairs:

- **Discharge (`60` daily, `49` hourly, `50` high-resolution):** Daily mean
  discharge combines HIC Table 2 group `156169` (`50` stations) with group
  `260592` (`DL_Discharge_calc`, `10` additional composite/calculated key
  locations such as `maa-9999`, deduplicated on `zes29f-1066` `ts_id=83735010`).
  High-resolution discharge (`156170`) includes `49` `Q` gauges plus
  weir-derived `Q_uitHstuwen` at `OW023-STRUC-1073` (*Evergem Structuur
  DVW/Ringvaart*).
- **Non-tidal stage (`192` stations):** Every non-tidal `H` station publishes
  all three cadences (`DagGem`, `60Gem`, and high-resolution `Pv`).
- **Inland tidal river stage (`35` stations):** All `35` `W` gauges are inland
  tidal river stations (Zeeschelde, Rupel, Dijle, Durme, Grote/Kleine Nete,
  Nete, and Zenne; zero coastal buoys, disjoint from the `192` `H` stations).
  `34` stations publish 10-minute `Pv.10`, and all `35` (including historical
  `HIS_zes19a-1066`) publish tidal extremes `Pv.HWLW` (alternating high and low
  waters), `Pv.HW` (high-water maxima), and `Pv.LW` (low-water minima).
- **Water temperature (`19` stations):** High-resolution `Pv` from Table 2
  group `156200` (`*-SF-*` sensors, including paired surface `-B-` and bottom
  `-O-` probes such as `zes07g-SF-B-1066` and `zes07g-SF-O-1066`).

Inspect available series and station metadata offline before narrowing a
selection:

```python
import polars as pl

all_discharge = rr.find(provider="be_hic", station="dem02a-1066", quantity="discharge")
candidates = rr.series(all_discharge)
metadata = rr.metadata(all_discharge)

hourly_mean_id = candidates.filter(
    (pl.col("frequency") == "PT1H") & (pl.col("statistic") == "mean")
)["series_id"].item()
hourly_mean = rr.pick(all_discharge, series_id=hourly_mean_id)
```

## Stage references, coordinates, and metadata

Every water-level series in `be_hic` (both non-tidal `H` and inland tidal `W`,
including cross-border Meuse gauge `SINT-WL1-1060`) is referenced directly to
**`0 m TAW`** (*Tweede Algemene Waterpassing*, Belgium's national vertical
datum), so RivRetrieve sets `vertical_reference="above_sea_level"` and
`vertical_datum="TAW"` on all seven stage series types. KiWIS returns the TAW
elevation directly in `Value` even on stations with non-zero staff-gauge
references (`station_gauge_datum`), such as `maa08a-1066` (`38.0 m TAW`) and
`dem02a-1066` (`8.5 m TAW`).

Station metadata (`rr.metadata(selection)`) exposes core fields from KiWIS
`getStationList`:

- `station_name` from `station_name` (`259/259`)
- `water_body_name` from `river_name` (`252/259`; `null` on `6` `*-SF-*`
  stations where `river_name` is blank and on `leibos-9999` where it is `"---"`;
  `Portal_Rivier` is available in `extra=True` on `257/259` stations)
- `drainage_area_km2` is `null` across all `259` stations because HIC's
  `CATCHMENT_SIZE` attribute is a placeholder (`"1,00 km²"` on `252/259`
  stations and blank on `7/259`) and is withheld
- `elevation_m` and `elevation_datum` are `null` because KiWIS does not publish
  station ground elevation on `datasource=4`

Passing `extra=True` appends 17 additional non-PII KiWIS station discovery
columns (`Portal_Bekken`, `Portal_Rivier`, `Portal_StationType`, `object_type`,
`dataowner`, `dataprovider`, `site_no`, `site_name`,
`Stationsnummer_voor_migratie`, `Stationsnaam_voor_migratie`,
`station_gauge_datum`, `station_gauge_datum_postfix`, `Normaalpeil_H`,
`TidalReferenceStation`, `TidalTimeDifferenceHW`, `TidalTimeDifferenceLW`, and
`station_timezone`).

Coordinates (`latitude` and `longitude`) come verbatim from KiWIS WGS 84 columns
(`crs="EPSG:4326"`), verified within `1e-6` degrees of both Belgian Lambert 2008
(`EPSG:3812`) and Lambert 72 (`EPSG:31370`) on all `259` gauges.

## Record depth and query windowing

Long-running HIC gauges reach back over a century: tidal high/low extremes
(`Pv.HWLW`) from `1888-01-01` at `zes21a-1066` (*Antwerpen tij/Zeeschelde*),
calculated daily discharge from `1911-10-01` at `maa-9999` (*Maaseik
calc/Maas*), physical daily discharge from `1968-12-31` at `dem02a-1066`
(*Aarschot Afwaarts/Demer*), daily stage from `1985-01-01` at `dem02a-1066`, and
water temperature from `2001-01-01` at `zes19a-SF-B-1066`.

HIC KiWIS caps single responses at `250,000` values (returning HTTP `500
DatasourceError` above that limit) and can time out with nginx HTTP `502` on
large high-resolution spans. RivRetrieve automatically splits high-resolution
`Pv` and `Pv.10` requests into `90`-day chunks and hourly `60Gem` requests into
`1,825`-day (`5`-year) chunks, while retrieving daily `DagGem` and tidal
`Pv.HWLW`/`Pv.HW`/`Pv.LW` series in single spans. Use `cache="reuse"` when
fetching multi-year high-resolution records so repeated runs read locally.

## Time, missing values, and data status

HIC KiWIS series run on fixed Central European Time (`+01:00`), with a
distinction in interval anchoring between daily and hourly aggregates:

- **Fixed CET `+01:00` timestamps:** Although HIC KiWIS defaults to
  `Europe/Berlin` with summer/winter DST shifts (repeating `02:00` in autumn),
  RivRetrieve queries KiWIS with `timezone=UTC` for monotonic timestamps and
  expresses all `11` series types cleanly on fixed `+01:00`
  (`time_zone="+01:00"`), so daily boundaries always land at `00:00:00+01:00`
  (`23:00:00Z` the preceding UTC day). `rr.to_utc(result)` shifts timestamps
  back one hour cleanly.
- **Mixed interval anchoring (`DagGem` vs `60Gem`):** Verified empirically
  against raw high-resolution `Pv` across multiple discharge and stage gauges:
  - Daily `DagGem` (`P1D`) is **interval-start** on fixed CET `+01:00`
    (`temporal_support="interval"`, `timestamp_anchor="start"`,
    `day_definition="+01:00"`, `label_time="00:00"`): a timestamp at
    `2024-07-01T00:00:00+01:00` summarizes the `24` hours of `2024-07-01` CET
    and matches bare calendar dates (`"2024-07-01"` to `"2024-07-03"`).
  - Hourly `60Gem` (`PT1H`) is **interval-end** (`temporal_support="interval"`,
    `timestamp_anchor="end"`): a timestamp at `HH:00+01:00` summarizes the
    preceding hour `(HH-1:00, HH:00]`.
  - High-resolution `Pv`, `Pv.10`, and tidal extremes (`Pv.HWLW`, `Pv.HW`,
    `Pv.LW`) leave `temporal_support` and `timestamp_anchor` unknown (`None`).
- **Missing slots:** Inside a recorded window (for example historical 1888
  `Pv.HWLW` records), HIC can emit explicit missing-value slots (`Value=null`
  with `Quality Code=-1`, `Quality Code Name=null`, and
  `Quality Code Description=null`); RivRetrieve preserves those rows with
  `value=null` rather than dropping them.

HIC publishes `38` official `datasource=4` KiWIS quality codes (`6` to `254`,
spanning external, manual/NEMO/calculated validation including rating-curve
limit flags `43 Mcal_E_BLV`, `72 Mcal_S_BLE`, and `172 Acal_S_BLE`, automatic
validation, incoming unknown `221..223`, and aggregation threshold `254`, plus
`-1` on missing slots). RivRetrieve preserves all three raw quality columns
verbatim without filtering or ranking under observation schema `be_hic.quality`,
and preserves HIC's sequential half-tide index (`Tide Number`) on `Pv.HWLW`,
`Pv.HW`, and `Pv.LW` under observation schema `be_hic.tide`:

```python
tide_sel = rr.find(provider="be_hic", station="zes21a-1066", quantity="stage")
tide_candidates = rr.series(tide_sel)
hwlw_id = tide_candidates.filter(
    pl.col("frequency").is_null() & pl.col("statistic").is_null()
)["series_id"].item()
tide_res = rr.fetch(
    rr.pick(tide_sel, series_id=hwlw_id),
    start="2024-07-01",
    end="2024-07-03T23:59:59",
    cache="bypass",
)

print(rr.annotations(tide_res).select("schema", "name", "dtype").rows())
annotated = tide_res.to_polars(annotations=True)
print(
    annotated.select(
        "time", "value", "quality_code", "quality_code_name", "tide_number"
    )
    .head(3)
    .rows()
)
```

Output:

```text
[('be_hic.quality', 'quality_code', 'Int64'), ('be_hic.quality', 'quality_code_name', 'String'), ('be_hic.quality', 'quality_code_description', 'String'), ('be_hic.tide', 'tide_number', 'Int64')]
[(datetime.datetime(2024, 7, 1, 5, 39), -0.06, 11, 'M_G_1', 20240706), (datetime.datetime(2024, 7, 1, 11, 33), 5.22, 11, 'M_G_1', 20240707), (datetime.datetime(2024, 7, 1, 18, 2), 0.29, 11, 'M_G_1', 20240708)]
```

Both annotation outputs were checked live on 2026-12-30.

## Terms and citation

The [HIC Webservices portal](https://hicws.vlaanderen.be/) states:

> The data from the database of the Hydrological Information Centre (HIC) are intended for information and non-commercial purposes.

HIC reserves all intellectual property rights on the database and its contents,
and prohibits third-party redistribution or commercial use without permission.
RivRetrieve reads HIC KiWIS directly on demand during `rr.fetch` and does not
redistribute observation archives; its MIT licence applies to RivRetrieve code
only, while packaged station metadata remains subject to HIC's notice in
`rr.describe("be_hic")`.

Source attribution is required whenever HIC data are cited or published:

> Flanders Hydraulics Research. Measurements and forecasts from the database of the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj].

In code, `result.provenance.citation` and `rr.describe("be_hic")["citation"]`
carry this exact citation string, while `result.provenance.license` stays `None`
(omitted from the Croissant descriptor returned by `rr.describe("be_hic")` and
triggering the informational `provenance.license_not_established` issue). For
scientific reproducibility, record the HIC station code (`station_id`), KiWIS
`ts_id` (`published_id`), requested period, and access date.

## Sources

Publisher portals, manuals, and KiWIS API descriptors checked in December 2026:

- [HIC Webservices portal (`hicws.vlaanderen.be`)](https://hicws.vlaanderen.be/):
  non-commercial terms, intellectual property reservation, mandatory citation
  format, and `0 m TAW` vertical reference notice.
- [Manual for the use of webservices HIC (PDF)](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf):
  Table 2 public time-series groups (`156162..156171`, `156200`, `260592`,
  `510205`, `510207`), section 2.2 sequential request pacing guidance, section
  2.3 `250,000`-value limit, and TYPE 1 vs TYPE 2/3 OAuth2 access policy.
- [HIC KiWIS `queryServices` (`datasource=4`)](https://hicws.vlaanderen.be/KiWIS/KiWIS?service=kisters&type=queryServices&datasource=4):
  `getStationList`, `getTimeseriesList`, `getTimeseriesValues`, and
  `getQualityCodes` (`38` official quality codes `6..254`).

The station count (`259`) and active series count (`893`) describe the packaged
catalogue snapshot (2026-12-30). Live example outputs were checked on
2026-12-30. A successful example retrieval does not establish continuous
coverage across other dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs, external GRDC-Caravan benchmark comparison, and
verification commands.
