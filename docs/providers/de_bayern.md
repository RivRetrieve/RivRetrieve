# Germany (Bavaria): LfU GKD Bayern

| Field | Value |
| --- | --- |
| Provider | `de_bayern` |
| Publisher | Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern) |
| Access | Catalogue only; observation retrieval is not yet available |
| Licence | Namensnennung 4.0 International (CC BY 4.0) |

This page describes the packaged station catalogue. Observation retrieval,
series meaning and the full user guide come in later steps of the port.

## Terms

Downloadable hydrological data from GKD Bayern are published under
[CC BY 4.0](https://www.gkd.bayern.de/de/impressum)
(`Namensnennung 4.0 International (CC BY 4.0)`) with attribution
`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`.

## Stations

The catalogue lists 593 flowing river and stream gauges in Bavaria (snapshot
of 2026-12-04): 568 hydrometric stations and 25 water-temperature-only river
stations. A GKD Bayern `fluesse` map station is included when it has at least
one downloadable river series:

- `abfluss` with `dl == "2"` (529 stations);
- `wasserstand` with `dl == "2"` and `v == "W"` (550 stations); or
- `wassertemperatur` with `dl == "2"`, `v == "T"` and an active
  `/download?wertart=tmw` page (156 stations).

`station_id` is the 8-digit GKD Bayern *Messstellennummer* (`msnr`) exactly as
published.

The catalogue excludes:

- standing-water lake gauges (`v == "S"` on `wasserstand` and
  `wassertemperatur`);
- map entries without CSV downloads (`dl != "2"`); and
- non-river GKD layers (`seen`, `grundwasser`, `niederschlag`, `schnee`,
  `lufttemperatur`, `wind`).

Inactive historical station `24569000` (*Bischbrunn*, *Metzenbach*) is
admitted through `abfluss` (`dl == "2"`), while its `wasserstand` map entry
omits the `v` river/lake flag (`null`), so its stage products remain
`unknown`.

Coordinates come from GKD Bayern's `fluesse` map feeds (`lat`, `lon`). No
published GKD Bayern statement establishes their coordinate reference system,
so `crs` is `unknown`.

## Products

| Product | GKD Bayern feed / `wertart` | Quantity | Unit |
| --- | --- | --- | --- |
| `discharge_daily_mean` | `abfluss` (`tmw`) | discharge | m³/s |
| `discharge_daily_max` | `abfluss` (`tmax`) | discharge | m³/s |
| `discharge_daily_min` | `abfluss` (`tmin`) | discharge | m³/s |
| `discharge_subdaily` | `abfluss` (`ezw`) | discharge | m³/s |
| `stage_daily_mean` | `wasserstand` (`tmw`) | stage | m |
| `stage_daily_max` | `wasserstand` (`tmax`) | stage | m |
| `stage_daily_min` | `wasserstand` (`tmin`) | stage | m |
| `stage_subdaily` | `wasserstand` (`ezw`) | stage | m |
| `temperature_daily_mean` | `wassertemperatur` (`tmw`) | water temperature | °C |
| `temperature_daily_max` | `wassertemperatur` (`tmax`) | water temperature | °C |
| `temperature_daily_min` | `wassertemperatur` (`tmin`) | water temperature | °C |
| `temperature_subdaily` | `wassertemperatur` (`ezw`) | water temperature | °C |

Stage values are published in `cm` and normalized to `m` in RivRetrieve.
Frequency, statistic, period type and period anchor are not yet established
and remain `unknown`.

## Availability

RivRetrieve sets availability from the three `fluesse` map feeds and the
water-temperature download probe:

- **available**: the station satisfies the feed's download rule (`abfluss`
  `dl == "2"`, `wasserstand` `dl == "2"` and `v == "W"`, or
  `wassertemperatur` `dl == "2"` and `v == "T"` with `/download?wertart=tmw`
  enabled).
- **unknown**: the station does not satisfy the feed's download rule. Because
  absence from a map layer is not a statement of non-existence, RivRetrieve
  never marks a station-product `unavailable`.

On 2026-12-04, 4,940 station-products were `available` and 2,176 were
`unknown`. Record start and end dates remain null in Step 2.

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
