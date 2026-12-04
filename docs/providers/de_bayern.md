# Germany (Bavaria): LfU GKD Bayern

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_bayern` |
| Country | Germany (Bavaria) |
| Published by | Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern) |
| Read from | GKD Bayern public HTML tables (`www.gkd.bayern.de/de/fluesse/...`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 593. Availability depends on station and quantity |
| Station metadata | Station name, water-body name, drainage area (`km2`), and gauge-zero elevation (`m`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Licence stated by GKD Bayern | [Creative Commons Attribution 4.0 International (`CC BY 4.0`)](https://creativecommons.org/licenses/by/4.0/deed.de) (`Namensnennung 4.0 International (CC BY 4.0)`); mandatory source attribution (`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`) |
| Agency documentation | [GKD Bayern river portal](https://www.gkd.bayern.de/de/fluesse), [Imprint and Download-Daten licence](https://www.gkd.bayern.de/de/impressum), [`robots.txt` access rules](https://www.gkd.bayern.de/robots.txt) |

Retrieve one week of daily mean discharge at station `16005701`, München on the
Isar:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_bayern",
    station="16005701",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2024-06-01", end="2024-06-07", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
print(rr.series(result, annotations=True).select("operator", "gauge_zero_raw", "is_virtual_gauge").rows())
```

Output:

```text
time,time_zone,value,unit
2024-06-01T00:00:00.000000,unknown,315.0,m3/s
2024-06-02T00:00:00.000000,unknown,394.0,m3/s
2024-06-03T00:00:00.000000,unknown,339.0,m3/s
7
()
[('Wasserwirtschaftsamt München', '500,36 m NN (DHHN12)', False)]
```

The request returned seven daily mean discharge values in m³/s from GKD
Bayern's historical river archive. The preview shows the first three days, and
`rr.series(result, annotations=True)` exposes the station's operator, verbatim
gauge-zero string, and virtual-gauge flag from `de_bayern.series`. `time_zone`
is `unknown` because GKD Bayern's HTML observation tables omit UTC offsets; see
[Time, time zones and quality status](#time-time-zones-and-quality-status). The
empty tuple `()` indicates no transport or parsing issues. Attribution to LfU
is required whenever using GKD Bayern data; see
[Terms and citation](#terms-and-citation).

## Who measures, and who publishes

Gewässerkundlicher Dienst Bayern (GKD Bayern) is the hydrological information
portal of the Bayerisches Landesamt für Umwelt (LfU), operated together with
Bavaria's 17 regional Wasserwirtschaftsämter (WWAs) as well as federal
Wasserstraßen- und Schifffahrtsämter (WSAs) and neighbouring state and national
services on shared river basins. Unlike federal
[`de_pegelonline`](de_pegelonline.md), which serves a rolling ~31-day telemetry
buffer along federal waterways, GKD Bayern publishes multi-decade and
century-long river archives (daily discharge back to 1900/1901, river stage
back to the late nineteenth century, and water temperature back to 1980).

No API key or account is required. GKD Bayern states on its
[imprint page](https://www.gkd.bayern.de/de/impressum) that no public JSON, CSV,
or XML REST API is currently offered, while `robots.txt` explicitly permits
automated access to public HTML pages (`öffentlicher Datenauftrag`) and
disallows `/webservices/` and `/de/downloadcenter/` batch download routes.
RivRetrieve reads only the allowed HTML pages and stateless `.../tabelle`
observation tables.

Station identifiers (`station_id`) are GKD Bayern's 8-digit *Messstellen-Nr.*
codes (matching the `provider_id` column of Bavarian `DE2*` catchments in
`CAMELS-DE`). All 593 stations in the packaged catalogue publish `EPSG:4326`
coordinates.

To stay strictly within GKD Bayern's **CC BY 4.0** *Download-Daten* licence,
the packaged catalogue includes only download-enabled river stations (`dl == "2"`
on `/de/fluesse/abfluss` [`529` stations] and `/de/fluesse/wasserstand` [`551`
stations], plus `156` river water-temperature stations verified
download-enabled on `/download?wertart=tmw`), excluding non-download-enabled
gauges (`dl != "2"`), the two flood-retention/impoundment gauges (`11606353`,
`13134055`, `v="S"`) whose HTML headers mislabel water-surface elevations in
`m ü. NHN` as `[cm]`, standing lakes (`/de/seen/*`), karst springs, suspended
sediment, chemistry grab samples, and derived `statistik` tables.

Two special station groups are included in the 593-station river catalogue:

- **Computed virtual river gauges (`(virtuell)`):** Nine download-enabled
  stations (such as `16005703`, *München (virtuell)* on *Isar mit Stadtbächen*)
  represent LfU's computed total river + urban-canal discharge across split
  channels. Inspect `is_virtual_gauge` in `de_bayern.series` to filter or
  identify them.
- **Federal waterway and cross-border river gauges:** GKD Bayern also publishes
  download-enabled series for WSV gauges on the Danube and Main (overlapping
  [`de_pegelonline`](de_pegelonline.md)) and border/shared-basin gauges along
  Austria and neighbouring German states (such as Salzach/Inn gauges overlapping
  [`at_ehyd`](at_ehyd.md), or `24088001` *Frankfurt Osthafen* on the Main). Each
  provider keeps its own series and native station identifiers distinct.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Mittelwert [m³/s]` | `P1D` | `mean` | m³/s | m³/s |
| `discharge` | `Maximum [m³/s]` | `P1D` | `max` | m³/s | m³/s |
| `discharge` | `Minimum [m³/s]` | `P1D` | `min` | m³/s | m³/s |
| `discharge` | `Abfluss [m³/s]` / `einzelwerte` | `Unknown` | `Unknown` | m³/s | m³/s |
| `stage` | `Mittelwert [cm]` | `P1D` | `mean` | cm | m |
| `stage` | `Maximum [cm]` | `P1D` | `max` | cm | m |
| `stage` | `Minimum [cm]` | `P1D` | `min` | cm | m |
| `stage` | `Wasserstand [cm]` / `einzelwerte` | `Unknown` | `Unknown` | cm | m |
| `temperature` | `Wassertemperatur [°C]` | `P1D` | `mean` | °C | °C |
| `temperature` | `Maximum [°C]` | `P1D` | `max` | °C | °C |
| `temperature` | `Minimum [°C]` | `P1D` | `min` | °C | °C |
| `temperature` | `Wassertemperatur [°C]` / `einzelwerte` | `Unknown` | `Unknown` | °C | °C |

For daily products (`frequency="P1D"`), GKD Bayern's `jahreswerte/tabelle`
endpoint serves `mean`, `max`, and `min` together in a single HTML table; when
you request more than one daily statistic for the same station, quantity, and
date range, RivRetrieve coalesces them into a single HTTP request and parses
the shared HTML table once. Sub-daily `messwerte/tabelle` series carry
`variant="einzelwerte"` and leave `Frequency` and `Statistic` as `Unknown`
because reporting cadence varies across stations and periods (typically
15-minute values for discharge and stage, and 1-hour or 15-minute values for
water temperature).

Stage (`wasserstand`) is published in centimetres (`cm`) relative to the
station's gauge zero (*Pegelnullpunkt*, `vertical_reference="gauge_zero"`) and
converted to metres (`m`, ÷ 100). Genuine negative stage values below gauge
zero (for example `-53 cm` -> `-0.53 m` during low flow at Donauwörth,
`10039802`) are preserved unchanged. Unmeasured `--` table cells are omitted
rather than coerced to `0.0`, and valid out-of-coverage historical windows
return empty results with `OutcomeStatus.UNRESOLVED` rather than raising an
error.

Series-level source attributes are exposed under schema `de_bayern.series`
(`rr.series(result, annotations=True)` or `rr.annotations(result, schema="de_bayern.series")`):

- `is_virtual_gauge` (`Boolean`): `True` for `(virtuell)` computed discharge
  gauges, `False` otherwise.
- `operator` (`String`): verbatim *Betreiber* from the station's *Stammdaten*
  page (for example, `"Wasserwirtschaftsamt München"`).
- `gauge_zero_raw` (`String`): verbatim *Pegelnullpunktshöhe* string from
  *Stammdaten* where published (for example, `"437,85 m NHN (DHHN2016)"`), or
  `null` when `--` or absent.

In `rr.metadata(selection)`, hydrometric stations (`568` gauges) expose numeric
drainage area (`drainage_area_km2` in `km2`) and numeric gauge-zero height
(`gauge_zero_m` in `m`, paired with verbatim vertical datum `gauge_zero_unit`:
`m NHN (DHHN2016)`, `m NN (DHHN12)`, or `m NN (Alt_System)`). The `25`
water-temperature-only stations omit *Einzugsgebiet* and *Pegelnullpunktshöhe*
on GKD's temperature *Stammdaten* pages (publishing ground *Geländehöhe*
instead, which RivRetrieve withholds from gauge-zero elevation) and carry
`no_metadata` for `drainage_area` and `elevation`.

## Time, time zones and quality status

GKD Bayern's HTML `/tabelle` pages publish naive dates (`DD.MM.YYYY`) on daily
series and naive local clock labels (`DD.MM.YYYY HH:MM Uhr`) on sub-daily
series without explicit UTC offsets. RivRetrieve therefore sets
`time_zone="unknown"` (`EvidenceState.SOURCE_SILENT`) on all `de_bayern` rows
and refuses `rr.to_utc(result)` rather than guessing UTC offsets.

On sub-daily `messwerte/tabelle` queries, two upstream portal behaviors apply
across all Bavarian regional prefixes:

- **Summer `+1 h` display shift:** Query bounds `beginn=D1&ende=D2` select the
  underlying `MEZ` (`UTC+01:00`) day `[00:00 MEZ, 23:45 MEZ]`, which GKD's HTML
  view renders shifted by `+1 h` during Central European Summer Time (`MESZ`,
  `[D1 01:00, (D2+1) 00:45]`). RivRetrieve pads sub-daily date queries by one
  day on each side before clipping returned timestamps to `[start, end]` so
  `00:00..00:45` on summer mornings is never lost.
- **92-row DST-transition days:** On both the March spring-forward Sunday and
  the October autumn fall-back Sunday, GKD's PHP HTML renderer emits `92`
  15-minute rows instead of `96` (jumping `01:45` -> `04:00` in spring and
  overwriting duplicate local hour keys in autumn). RivRetrieve preserves the
  exact published rows without fabricating missing slots and leaves sub-daily
  `frequency`, `statistic`, and `temporal_support` as `Unknown`
  (`NOT_ESTABLISHED`).

GKD Bayern's HTML `/tabelle` pages also omit per-observation quality flags
(*Prüfstatus* such as *Geprüft* vs *Rohdaten*); historical quality-controlled
archive records and recent unchecked telemetry appear in the same table without
a row-level status column, so RivRetrieve declares no observation-level quality
annotation.

## Terms and citation

GKD Bayern's [imprint and terms page](https://www.gkd.bayern.de/de/impressum)
licenses its *Download-Daten* under Creative Commons Attribution 4.0
International:

> Die Download-Daten im GKD wurden von der Fachseite her mit der
> "Namensnennung 4.0 International (CC BY 4.0)" lizensiert. [...] Der nötige
> Quellenvermerk soll wie folgt gut sichtbar dargestellt werden:
> "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de".

Include the required attribution (`Datenquelle: Bayerisches Landesamt für
Umwelt, www.lfu.bayern.de`) and a link to the
[CC BY 4.0 licence](https://creativecommons.org/licenses/by/4.0/deed.de), and
indicate if changes were made.

GKD Bayern publishes no numeric HTTP rate limit, while `robots.txt` prohibits
automated access to `/webservices/` and `/de/downloadcenter/`. RivRetrieve's
default operating recommendation (`rr.policy("de_bayern")`) paces live HTML
requests conservatively at `1.0 s` (`max_in_flight=1`).

## Sources

Publisher pages checked on 2026-12-04:

- [GKD Bayern river portal](https://www.gkd.bayern.de/de/fluesse): river discharge, stage, and water-temperature station maps and *Stammdaten* pages.
- [GKD Bayern imprint and terms](https://www.gkd.bayern.de/de/impressum): CC BY 4.0 licence, required attribution wording, and public API status.
- [GKD Bayern `robots.txt`](https://www.gkd.bayern.de/robots.txt): allowed public HTML routes and disallowed `/webservices/` and `/de/downloadcenter/` paths.
- [Creative Commons Attribution 4.0 International (`deed.de`)](https://creativecommons.org/licenses/by/4.0/deed.de): full licence summary.

The station count describes the packaged catalogue. The example was retrieved
live on 2026-12-04. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and [issue #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) retain
commands, `CAMELS-DE` benchmark comparisons, exact output, and the limits of
these checks.
