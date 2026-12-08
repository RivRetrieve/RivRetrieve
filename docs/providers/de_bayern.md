# Germany (Bavaria): LfU GKD Bayern

| Field | Value |
| --- | --- |
| Provider | `de_bayern` |
| Publisher | Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern) |
| Access | Open (public HTML observation tables; no credentials required) |
| Licence | Namensnennung 4.0 International (CC BY 4.0) |

This page describes the packaged station catalogue and established series
semantics. Live observation retrieval is wired through RivRetrieve's public
API; independent verification and the full user guide follow in Steps 6–7.

## Terms

Downloadable hydrological data from GKD Bayern are published under
[CC BY 4.0](https://www.gkd.bayern.de/de/impressum)
(`Namensnennung 4.0 International (CC BY 4.0)`) with attribution
`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`.

## Stations

The catalogue lists 593 flowing river and stream gauges published by GKD
Bayern (including cross-border river gauges; snapshot of 2026-12-04): 568
hydrometric stations and 25 water-temperature-only river stations. A GKD
Bayern `fluesse` map station is included when it has at least one
downloadable river series:

- `abfluss` with `dl == "2"` (529 stations);
- `wasserstand` with `dl == "2"` and `v == "W"` (550 stations); or
- `wassertemperatur` entries verified download-enabled on
  `/download?wertart=tmw` (156 stations; the `/de/fluesse/wassertemperatur`
  map feed leaves `dl` unset, so every map entry is checked directly on its
  download page).

`station_id` is the 8-digit GKD Bayern *Messstellen-Nr.* (published as `p` in
`LfUMap.init`) exactly as published.

The catalogue excludes:

- standing-water/impoundment entries marked `v == "S"` on `wasserstand`
  (`11606353`, `13134055`);
- `abfluss` and `wasserstand` map entries without CSV downloads (`dl != "2"`);
  and
- non-river GKD layers (`seen`, `grundwasser`, `niederschlag`, `schnee`,
  `lufttemperatur`, `wind`).

Inactive historical station `24569000` (*Bischbrunn*, *Metzenbach*) is
admitted through `abfluss` (`dl == "2"`), while its `wasserstand` map entry
omits the `v` river/lake flag (`null`), so its stage products remain
`unknown`.

Coordinates come from GKD Bayern's `fluesse` map feeds (`lat`, `lon`). No
published GKD Bayern statement establishes their coordinate reference system,
so `crs` is `unknown`.

## Products and series semantics

GKD Bayern exposes two CSV/HTML table modes per theme: daily tables
(`jahreswerte/tabelle`, `/download?wertart=tmw`), which return daily mean,
maximum and minimum columns together, and sub-daily tables
(`messwerte/tabelle`, `/download?wertart=ezw`).

| Product | GKD Bayern coordinate (`native_id`) | Quantity | Unit | Frequency | Statistic |
| --- | --- | --- | --- | --- | --- |
| `discharge_daily_max` | `abfluss/jahreswerte/Maximum` | discharge | m³/s | `P1D` | `max` |
| `discharge_daily_mean` | `abfluss/jahreswerte/Mittelwert` | discharge | m³/s | `P1D` | `mean` |
| `discharge_daily_min` | `abfluss/jahreswerte/Minimum` | discharge | m³/s | `P1D` | `min` |
| `discharge_subdaily` | `abfluss/messwerte/Abfluss` | discharge | m³/s | `unknown` | `unknown` (`source_silent`) |
| `stage_daily_max` | `wasserstand/jahreswerte/Maximum` | stage | m | `P1D` | `max` |
| `stage_daily_mean` | `wasserstand/jahreswerte/Mittelwert` | stage | m | `P1D` | `mean` |
| `stage_daily_min` | `wasserstand/jahreswerte/Minimum` | stage | m | `P1D` | `min` |
| `stage_subdaily` | `wasserstand/messwerte/Wasserstand` | stage | m | `unknown` | `mean` |
| `temperature_daily_max` | `wassertemperatur/jahreswerte/Maximum` | water temperature | °C | `P1D` | `max` |
| `temperature_daily_mean` | `wassertemperatur/jahreswerte/Wassertemperatur` | water temperature | °C | `P1D` | `mean` |
| `temperature_daily_min` | `wassertemperatur/jahreswerte/Minimum` | water temperature | °C | `P1D` | `min` |
| `temperature_subdaily` | `wassertemperatur/messwerte/Wassertemperatur` | water temperature | °C | `unknown` | `mean` |

Key established facts and explicit unknowns:

- **Stage units and vertical reference:** Stage values are published in `cm`
  above the local *Pegelnullpunkt* (`vertical_reference = "gauge_zero"`) and
  converted to `m` (`÷100`) in RivRetrieve. Per-station `vertical_datum` is
  populated verbatim from `Pegelnullpunktshöhe` across the 550 stage-available
  gauges (`430` `m NHN (DHHN2016)`, `110` `m NN (DHHN12)`, `9`
  `m NN (Alt_System)`), with `source_silent` on `24118355` (*Großrehmühle*,
  where `Pegelnullpunktshöhe` is `--` while HTML tables publish standard `cm`
  stage above local gauge zero).
- **Daily temporal support and boundaries:** Daily means establish
  `temporal_support = "interval"`. Daily `max`/`min` temporal support, daily
  day boundaries (`day_definition`), `timestamp_anchor`, and `time_zone`
  remain `not_established` because GKD Bayern publishes no day-boundary or
  extreme-support definition.
- **Sub-daily cadence and timezone:** Sub-daily `frequency` remains
  `not_established` because cadence varies across stations and within a single
  response (e.g., hourly switching to 15-minute). Sub-daily `statistic`
  follows verbatim GKD `/download` statements (`mean` on stage
  *"15-Minutenmittelwerte"* and water temperature *"Stundenmittelwerte ...
  kürzere Mittelungszeiträume"*; `source_silent` on discharge
  *"15-Minutenwerten"*). Sub-daily `time_zone` remains `not_established`: GKD
  Bayern states no timezone on HTML tables and renders both spring-forward
  (`01:45 → 04:00`) and autumn-fallback (single un-disambiguated `02:00–02:45`)
  transitions inconsistently across regions and themes.
- **Series annotations (`de_bayern.series`):** HTML `/tabelle` routes carry no
  per-row `Prüfstatus` column, so no observation-scope annotation schema is
  declared. Series-scope schema `de_bayern.series` exposes `is_virtual_gauge`
  (`Boolean`, flagging the 9 `(virtuell)` composite-summation discharge
  gauges) and `operator` (`String`, verbatim *Betreiber*).

## Availability

RivRetrieve sets availability from the three `fluesse` map feeds and the
water-temperature download probe:

- **available**: the station satisfies the feed's download rule (`abfluss`
  `dl == "2"`, `wasserstand` `dl == "2"` and `v == "W"`, or
  `wassertemperatur` verified download-enabled on `/download?wertart=tmw`).
- **unknown**: the station does not satisfy the feed's download rule. Because
  absence from a map layer is not a statement of non-existence, RivRetrieve
  never marks a station-product `unavailable`.

On 2026-12-04, 4,940 station-products were `available` (all 4,940 described
with station-scoped `SourceDescriptions`) and 2,176 were `unknown` (`7,116`
total rows in `station_products.parquet`). Record start and end dates remain
null.

## Station metadata

`rr.metadata` reports four roles per gauge from the GKD Bayern map feeds and
*Stammdaten* pages:

- `station_name`: canonical station name (593/593 gauges).
- `water_body_name`: canonical water body name (593/593 gauges).
- `drainage_area`: *Einzugsgebiet* in `km2` (562 values, 6 `--` source nulls,
  and 25 `no_metadata` on water-temperature-only gauges).
- `elevation`: *Pegelnullpunktshöhe* in `m` with verbatim vertical datum
  (`m NHN (DHHN2016)`, `m NN (DHHN12)`, or `m NN (Alt_System)`) (556 values,
  12 `--` source nulls, and 25 `no_metadata` on water-temperature-only gauges,
  whose `Geländehöhe` ground elevation is withheld).
