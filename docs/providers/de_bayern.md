# Germany (Bavaria): LfU GKD Bayern

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_bayern` |
| Country | Germany (Bavaria) |
| Published by | Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern) |
| Read from | GKD Bayern public HTML observation tables (`www.gkd.bayern.de/de/fluesse/...`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 593 flowing river and stream gauges (4,940 selectable series). Availability depends on station, quantity, and period |
| Station metadata | Station name, water-body name, catchment drainage area (`km2`), gauge-zero elevation (`m`), and operator, municipality, district, river kilometre, observation start year, ground elevation on water-temperature-only gauges, and verbatim source fields (`extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (F5 BIG-IP firewall rejects aggressive request bursts; serial pacing). Inspect with `rr.policy("de_bayern")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by LfU / GKD Bayern | [Namensnennung 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/deed.de); mandatory attribution (`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`) |
| Agency documentation | [GKD Bayern rivers portal](https://www.gkd.bayern.de/de/fluesse), [Discharge map](https://www.gkd.bayern.de/de/fluesse/abfluss), [Stage map](https://www.gkd.bayern.de/de/fluesse/wasserstand), [Water temperature map](https://www.gkd.bayern.de/de/fluesse/wassertemperatur), [Imprint and terms of use](https://www.gkd.bayern.de/de/impressum) |

Retrieve the 2024 daily mean discharge record at station `11944004`, Achsheim on
the Schmutter:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_bayern",
    station="11944004",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2024-01-01", end="2024-12-31", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
print(rr.series(result, annotations=True).select("is_virtual_gauge", "operator").rows())
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,unknown,2.67,m3/s
2024-01-02T00:00:00.000000,unknown,2.86,m3/s
2024-01-03T00:00:00.000000,unknown,2.99,m3/s
366
()
[(False, 'Wasserwirtschaftsamt Donauwörth')]
```

The request returned 366 daily mean discharges in `m3/s` across leap year 2024;
the preview shows the first three days. `time_zone` is `unknown` because GKD
Bayern publishes calendar dates without stating a time zone or day boundary (see
[Time, historical reach, and availability limits](#time-historical-reach-and-availability-limits)).
The empty tuple `()` in `result.issues` shows that retrieval completed without
transport, parsing, or structural issues. `rr.series(result, annotations=True)`
attaches `is_virtual_gauge` and `operator` from `de_bayern.series`. Attribution
is required whenever reusing GKD Bayern data; see
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, queries GKD Bayern
directly without reading or writing a local cache. Pass `cache="reuse"` to store
downloaded spans locally and avoid repeated requests during multi-year work, or
`cache="refresh"` to re-download cached spans and pick up upstream rating-curve
revisions. This example was verified against a retained GKD Bayern response
captured on 2026-12-04 (checked on 2026-12-16). A successful example does not
guarantee continuous coverage at other dates or stations. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

**Bayerisches Landesamt für Umwelt (LfU)** publishes Bavaria's surface-water
monitoring network through **Gewässerkundlicher Dienst Bayern (GKD Bayern)**
(`www.gkd.bayern.de`). Most gauges are operated by Bavaria's regional water
management offices (*Wasserwirtschaftsämter*, WWA), alongside federal waterways
offices (*Wasserstraßen- und Schifffahrtsämter*, WSA, such as `10091008` Passau
on the Danube and `24022003` Schweinfurt Neuer Hafen on the Main) and cross-border
or third-party operators whose downloadable data LfU publishes under GKD Bayern's
CC BY 4.0 *Download-Daten* pool.

No API key or account is required. RivRetrieve searches the packaged catalogue
offline and fetches observations on demand from GKD Bayern's public HTML table
routes (`/jahreswerte/tabelle` and `/messwerte/tabelle`). You can inspect a
station's available series, metadata, and pacing policy offline before making
any network request:

```python
station = rr.find(provider="de_bayern", station="11944004")
series_table = rr.series(station)
station_info = rr.metadata(station)
request_policy = rr.policy("de_bayern")
```

The packaged `de_bayern` catalogue retains **593 flowing river and stream
gauges** identified by GKD Bayern's 8-digit *Messstellen-Nr.* (such as
`"11944004"`):

- **Admitted download-enabled gauges:** `529` discharge gauges, `550` stage
  gauges, and `156` water-temperature gauges (`568` hydrometric stations plus
  `25` water-temperature-only river stations). Cross-border river gauges
  published on GKD Bayern (for example `24088001` Frankfurt Osthafen) are
  retained.
- **Virtual summation gauges (`(virtuell)`):** `9` download-enabled composite
  discharge gauges (such as `16005703` *München (virtuell)* on *Isar mit
  Stadtbächen*) are included and flagged via `is_virtual_gauge=True` in
  `de_bayern.series`.
- **Excluded stations and non-river themes:** Standing-water impoundment and
  lake-stage entries (`11606353` *Balzhausen HRB Becken* and `13134055`
  *Kissing*), hydrometric map entries without open data download enabled, and
  non-river GKD themes (lakes, groundwater, karst springs, suspended sediment,
  chemistry grab samples, precipitation, snow, air temperature, and wind) are
  excluded.
- **Partial availability on `24569000` (*Bischbrunn*):** Inactive station
  `24569000` on *Metzenbach* is admitted through discharge, while its stage
  series remain marked `unknown` in the catalogue because GKD's stage map omits
  the river-vs-lake type marker for that entry.

**Comparison with `de_pegelonline`:** Germany has two built-in providers with
distinct scopes. `de_bayern` covers Bavaria's regional river network with
multi-decade daily and sub-daily archives (reaching back to 1899/1900 on
long-running gauges) and unknown time zones, whereas
[`de_pegelonline`](de_pegelonline.md) covers Germany's federal waterways
nationwide over a rolling ~31-day window with explicit `Europe/Berlin` UTC
offsets. A few federal-waterway gauges in Bavaria (such as Passau and
Schweinfurt) appear in both providers under separate station identifiers and
separate series.

## What you can retrieve

GKD Bayern exposes daily tables (`jahreswerte/tabelle`, returning daily mean,
maximum, and minimum columns together) and sub-daily tables
(`messwerte/tabelle`) across discharge, stage, and water temperature (`4,940`
available station-series pairs in the packaged catalogue):

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `abfluss/jahreswerte/Mittelwert` | `P1D` | Mean | `m3/s` | `m3/s` |
| `discharge` | `abfluss/jahreswerte/Maximum` | `P1D` | Maximum | `m3/s` | `m3/s` |
| `discharge` | `abfluss/jahreswerte/Minimum` | `P1D` | Minimum | `m3/s` | `m3/s` |
| `discharge` | `abfluss/messwerte/Abfluss` | Unknown | Unknown | `m3/s` | `m3/s` |
| `stage` | `wasserstand/jahreswerte/Mittelwert` | `P1D` | Mean | `cm` | `m` |
| `stage` | `wasserstand/jahreswerte/Maximum` | `P1D` | Maximum | `cm` | `m` |
| `stage` | `wasserstand/jahreswerte/Minimum` | `P1D` | Minimum | `cm` | `m` |
| `stage` | `wasserstand/messwerte/Wasserstand` | Unknown | Mean | `cm` | `m` |
| `temperature` | `wassertemperatur/jahreswerte/Wassertemperatur` | `P1D` | Mean | `degC` | `degC` |
| `temperature` | `wassertemperatur/jahreswerte/Maximum` | `P1D` | Maximum | `degC` | `degC` |
| `temperature` | `wassertemperatur/jahreswerte/Minimum` | `P1D` | Minimum | `degC` | `degC` |
| `temperature` | `wassertemperatur/messwerte/Wassertemperatur` | Unknown | Mean | `degC` | `degC` |

- **Selecting series (`variant` vs `published_id`):** `variant` is `null` for
  all `de_bayern` series. Filter by `quantity`, `frequency` (`"P1D"` for daily),
  and `statistic` (`"mean"`, `"max"`, `"min"`), or inspect exact native
  coordinates in `rr.series(selection)["published_id"]` and pick by `series_id`.
  When you request daily `mean`, `max`, and `min` for the same station and
  quantity together, RivRetrieve reads all three columns from one shared HTTP
  `GET` request.
- **Stage unit conversion and vertical reference:** GKD Bayern publishes river
  stage in centimetres (`cm`) above each station's local gauge zero
  (*Pegelnullpunkt*, `vertical_reference="gauge_zero"`). RivRetrieve converts
  stage to metres (`÷ 100`, `unit="m"`) while keeping `source_unit="cm"`.
  Per-station `vertical_datum` is preserved verbatim across the `550`
  stage-available gauges: `430` in `m NHN (DHHN2016)`, `110` in
  `m NN (DHHN12)`, `9` in `m NN (Alt_System)`, and `1` unknown (`24118355`
  *Großrehmühle*, where GKD publishes `--` for *Pegelnullpunktshöhe* while
  reporting normal `cm` stage above local gauge zero). Genuine negative stage
  values below gauge zero (such as `-0.53 m` at `10039802` *Donauwörth*) are
  preserved without clamping.
- **Sub-daily statistics:** GKD Bayern describes sub-daily stage as
  15-minute averages (*15-Minutenmittelwerte*) and sub-daily water temperature
  as hourly or shorter averages (*Stundenmittelwerte*), so RivRetrieve marks
  both as `Mean`. For sub-daily discharge, GKD Bayern writes only
  *15-Minutenwerten* without stating whether readings are instantaneous or
  averaged, so `Statistic` remains `Unknown`.
- **Published nulls (`--`) vs absent rows:** GKD Bayern renders unmeasured cells
  inside populated tables as `--` (for example historical daily maxima/minima in
  1966 or occasional sub-daily water-temperature gaps). RivRetrieve preserves
  `--` cells as explicit `null` values in `result.data["value"]`, distinct from
  absent timestamps.
- **Request chunking, pacing, and upstream firewall:** RivRetrieve chunks daily
  queries into 5-year spans and sub-daily queries into 31-day spans (adding a
  1-day lookback to recover summer `00:00` to `00:45` timestamps that GKD shifts
  across midnight). Because GKD Bayern serves traffic behind an F5 BIG-IP
  firewall that rejects aggressive request bursts, `rr.policy("de_bayern")`
  paces requests serially; see
  [Policies by provider](../request-policies.md#policies-by-provider). A
  multi-year sub-daily download therefore issues roughly 12 serial requests per
  year; use `cache="reuse"` to avoid repeating long downloads.

## Source annotations

RivRetrieve attaches station-level operator and virtual-gauge metadata under
declared series-scope schema `de_bayern.series` while leaving `result.data`
unmodified:

- **Series annotations (`de_bayern.series`):** Access via
  `rr.series(result, annotations=True)` or
  `rr.annotations(result, schema="de_bayern.series")`:
  - `is_virtual_gauge` (`Boolean`): `True` for the `9` composite-summation
    `(virtuell)` discharge gauges and `False` for physical gauges.
  - `operator` (`String`): verbatim *Betreiber* name published on GKD Bayern
    (for example `"Wasserwirtschaftsamt Donauwörth"`,
    `"Wasserwirtschaftsamt München"`, or
    `"Wasserstraßen- und Schifffahrtsamt Donau MDK"`).
- **No per-row quality-status column:** GKD Bayern's HTML `/tabelle` pages do
  not include a *Prüfstatus* column, so RivRetrieve declares no observation-level
  annotation schema for `de_bayern`. Recent data can still change as LfU
  finalizes provisional readings and updates rating curves.

## Time, historical reach, and availability limits

- **Unknown time zone (`time_zone="unknown"`):** GKD Bayern states no time zone
  on its HTML tables. Both daily and sub-daily series therefore keep
  `time_zone="unknown"` (`None` in `rr.series(...)`), and `rr.to_utc(result)`
  refuses `unknown` time zones rather than guessing local CET/CEST offsets.
  Daily `day_definition`, `timestamp_anchor`, and daily `max`/`min` temporal
  support also remain unknown because GKD Bayern publishes no day-boundary or
  extreme-support specification.
- **Variable sub-daily cadence and DST transition-Sunday anomalies:** Sub-daily
  `frequency` remains `Unknown` because sampling intervals vary across stations
  and over time (for example hourly switching to 15-minute, or hourly on many
  water-temperature gauges). On daylight-saving transition Sundays, GKD Bayern's
  HTML renderer exhibits anomalies across regions and quantities:
  - On spring-forward Sundays (such as `2024-03-31`), timestamps jump directly
    from `01:45` to `04:00` (omitting `02:00` to `03:45`).
  - On autumn-fallback Sundays (such as `2024-10-27`), tables publish a single
    un-disambiguated `02:00` to `02:45` block (`92` 15-minute rows instead of
    `100`).
  RivRetrieve returns these timestamps verbatim without shifting, inventing, or
  dropping rows.
- **Century-scale historical reach:** Both daily and sub-daily HTML routes serve
  historical archive data rather than a short rolling window. Long-running daily
  discharge records reach back to 1899/1900 (verified live across `1900-01-01`
  to `1904-12-31` at `24022003` *Schweinfurt Neuer Hafen* on the Main, whose
  published *Datenbestand* begins `01.11.1899`, and `1901-01-01` to `1905-12-31`
  at `11402001` *Kempten* on the Iller), and sub-daily discharge is verified
  back to `1980` at `11402001`. Individual station start and end dates are not
  stored in the packaged catalogue, so a listed series need not cover every
  requested year.
- **Coordinates and station metadata:** Station coordinates come from GKD
  Bayern's map feeds without a declared coordinate reference system, so `crs` is
  `unknown`. `rr.metadata(selection)` returns the harmonised core columns:
  - `station_name` (`593 / 593` gauges) and `water_body_name` (`593 / 593`);
  - `drainage_area_km2` (parsed from *Einzugsgebiet* in `km2`: `562` populated,
    `6` source nulls `--`, and `25` absent on water-temperature-only gauges;
    three canal and small-stream stations report `0,00 km2` verbatim and appear
    as `0.0`);
  - `elevation_m` and `elevation_datum` (parsed from *Pegelnullpunktshöhe* in
    `m` with verbatim vertical datum: `556` populated, `12` source nulls `--`,
    and `25` absent on water-temperature-only gauges).
  Pass `extra=True` to `rr.metadata(selection, extra=True)` or inspect
  `rr.metadata_fields("de_bayern")` to access verbatim German *Stammdaten*
  columns (`Betreiber`, `Gemeinde`, `Landkreis`, `Einzugsgebiet`,
  `Pegelnullpunktshöhe`, `Flusskilometer`, `Geländehöhe` on
  water-temperature-only gauges, and `Beobachtet seit`) alongside
  `source_scopes`, which distinguishes hydrometric (`gkd_stammdaten_hydrometric`)
  from water-temperature-only (`gkd_stammdaten_wassertemperatur`) stations.
  `elevation_m` carries stage gauge-zero altitude while `Geländehöhe` on
  water-temperature-only stations stays separate as an extra column.
- **Empty windows vs failed or firewall-rejected responses:** Valid historical
  queries outside a gauge's record span return an empty observation table with
  zero rows and no error issues. HTTP error statuses (such as HTTP 404 or 503)
  are reported as transport failure issues, and HTTP 200 non-table HTML pages
  (such as an F5 BIG-IP firewall `Request Rejected` page) are reported as
  structural failure issues (`source.unsupported_structure`). Neither is
  returned as an empty observation window.

## Terms and citation

GKD Bayern's [imprint and terms of use](https://www.gkd.bayern.de/de/impressum)
state verbatim for downloadable data (*Nutzungsbedingungen der Download-Daten*):

> Die Download-Daten im GKD wurden von der Fachseite her mit der "Namensnennung 4.0 International (CC BY 4.0)" lizensiert.
>
> Wie auf der Webseite von CreativeCommons (CC) dargestellt, ist auch eine kommerzielle Nutzung der Daten durch diese abgedeckt. Einzige Bedingung ist, dass der Nutzer die Daten entsprechend kennzeichnet.
>
> Der nötige Quellenvermerk soll wie folgt gut sichtbar dargestellt werden: "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de".

In English, unofficially: downloadable data in GKD Bayern are licensed under
[Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/deed.de),
which permits both commercial and non-commercial reuse provided that the source
is clearly attributed as:

> Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de

Both `rr.describe("de_bayern")` and `result.provenance` expose this CC BY 4.0
licence and required German attribution string. RivRetrieve admits only
download-enabled river gauges covered by GKD Bayern's CC BY 4.0
*Download-Daten* licence.

Suggested citation (composed by RivRetrieve, not an LfU template):

> Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de (Gewässerkundlicher Dienst Bayern, https://www.gkd.bayern.de/, licensed under CC BY 4.0: https://creativecommons.org/licenses/by/4.0/deed.de). Stage values converted by RivRetrieve from native centimetres (cm) to metres (m).

## Sources

Publisher portals and legal terms checked on 2026-12-16:

- [GKD Bayern rivers portal (`gkd.bayern.de/de/fluesse`)](https://www.gkd.bayern.de/de/fluesse):
  network overview, river monitoring themes, and *Pegelnullpunkt* stage
  reference definition.
- [GKD Bayern discharge map (`gkd.bayern.de/de/fluesse/abfluss`)](https://www.gkd.bayern.de/de/fluesse/abfluss),
  [stage map (`gkd.bayern.de/de/fluesse/wasserstand`)](https://www.gkd.bayern.de/de/fluesse/wasserstand),
  and [water temperature map (`gkd.bayern.de/de/fluesse/wassertemperatur`)](https://www.gkd.bayern.de/de/fluesse/wassertemperatur):
  station listings, download eligibility, and per-station *Stammdaten* and
  HTML `/tabelle` routes.
- [GKD Bayern imprint and terms of use (`gkd.bayern.de/de/impressum`)](https://www.gkd.bayern.de/de/impressum)
  and [CC BY 4.0 deed (`creativecommons.org/licenses/by/4.0/deed.de`)](https://creativecommons.org/licenses/by/4.0/deed.de):
  CC BY 4.0 licensing for *Download-Daten* and verbatim attribution wording.

The station count (`593`) and available series count (`4,940`) describe the
packaged catalogue snapshot (2026-12-04). The example output was verified on
2026-12-16 against a retained GKD Bayern capture. A successful example retrieval
does not guarantee continuous coverage across other dates, quantities, or
stations. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured source responses, independent E-STREAMS (`DE_BY`) benchmark
comparison, and verification records.
