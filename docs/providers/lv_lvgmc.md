# Latvia: LVĢMC

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `lv_lvgmc` |
| Country | Latvia |
| Published by | VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC), via Latvia's Open Data Portal (`data.gov.lv`) |
| Read from | `data.gov.lv` CKAN DataStore SQL API (`hidro_arhiva_dati` in dataset `hidrometeorologiskie-noverojumi`) |
| Quantities | Stage, water temperature (no discharge in this dataset) |
| Stations in the catalogue | 74 inland surface-water stations (`HD*`, covering rivers, lakes, and reservoirs). Availability depends on station and quantity |
| Station metadata | Station name (`NAME`) and verbatim operating start date (`BEGIN_DATE` via `extra=True`). Inspect with `rr.metadata_fields("lv_lvgmc")`; see [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit; silent 32,000-row response cap on DataStore SQL queries. Inspect with `rr.policy("lv_lvgmc")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by LVĢMC | [Creative Commons Zero v1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) (`CC0-1.0`) |
| Agency documentation | [Dataset `hidrometeorologiskie-noverojumi`](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi), [Stations table `hidro_stacijas.csv`](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/93fd5e2c-20c4-496e-a920-ff29bda20383), [Portal terms of use](https://data.gov.lv/lv/noteikumi) |

Retrieve one day of hourly mean stage at station `HD073548` (Bramberģe):

```python
import rivretrieve as rr

selection = rr.find(
    provider="lv_lvgmc",
    station="HD073548",
    quantity="stage",
)

result = rr.fetch(selection, start="2026-12-10", end="2026-12-10", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-12-10T00:00:00.000000,+00:00,1.08,m
2026-12-10T01:00:00.000000,+00:00,1.08,m
2026-12-10T02:00:00.000000,+00:00,1.08,m
24
[('info', 'provenance.citation_not_established')]
```

The request returned 24 hourly mean stage values converted from centimetres to
metres over `2026-12-10` UTC; the preview shows the first three hours. The
informational issue `provenance.citation_not_established` means the packaged
provider catalogue has no publisher-prescribed citation wording. It does not
mean retrieval failed. `cache="bypass"` requests `data.gov.lv` directly rather
than a local cache. This output was checked live on 2026-12-18. Because
`hidro_arhiva_dati` holds a rolling 365-day window and LVĢMC revises values
until the 20th of the following month, later runs will eventually age past this
date and recent values can change. See [Usage](../usage.md) for general
selection and result handling.

## Who measures, and who publishes

VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC), the Latvian
Environment, Geology and Meteorology Centre, operates Latvia's national
hydrometric network and publishes the open dataset
`hidrometeorologiskie-noverojumi` on Latvia's Open Data Portal (`data.gov.lv`).
No API key or account is required.

The packaged catalogue contains 74 inland surface-water stations (`HD*`, listed
by LVĢMC as *Virszemes stacija*). This group mixes rivers, lakes, and
reservoirs; `hidro_stacijas.csv` does not include a water-body type column or a
river name column, so RivRetrieve cannot filter between rivers and lakes
offline. The 10 coastal sea stations (`Jūras piekrastes stacija`), which publish
only sea-level (`SEHL`) and coastal water-temperature (`SEDUT`) parameters, are
excluded. Station coordinates use WGS84 (`EPSG:4326`) as documented in the
`hidro_stacijas.csv` resource description (`GEOGR1` longitude, `GEOGR2`
latitude).

A station being listed does not guarantee that it reports every quantity or
covers a particular requested period. In the 2026-12-18 snapshot of
`hidro_arhiva_dati`, all 74 stations reported stage (`LIMEN`) and 63 reported
water temperature (`WTEMD`); the remaining 11 stations keep water temperature
availability marked as `unknown`.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `stage` | `LIMEN` | `PT1H` | `mean` | cm | m |
| `temperature` | `WTEMD` | `PT1H` | `mean` | °C | °C |

`lv_lvgmc` does not include river discharge. The `data.gov.lv` dataset
`hidrometeorologiskie-noverojumi` publishes only water level and water
temperature. Other LVĢMC web portals (`videscentrs.lvgmc.lv/noverojumu-arhivs`
and `pris.lvgmc.lv`) display discharge and multi-decade archives, but they do
not carry an explicit open licence and are outside this provider's scope.

Both products come from `hidro_arhiva_dati` (CKAN resource
`a90de53b-e8b6-4cda-97c4-ecb86fbafc2d`), LVĢMC's rolling 365-day hourly archive.
When you request both stage and water temperature for the same station and time
window, RivRetrieve combines them into a single DataStore SQL query. LVĢMC also
publishes a separate 48-hour operational resource (`hidro_operativie_dati`) on
`data.gov.lv`; it currently has an empty resource description and is not queried
by this provider.

- **Stage (`LIMEN`, `stage_hourly_mean`):** hourly average water level in
  centimetres, converted by RivRetrieve to metres (divided by 100). Values are
  measured above each station's own gauge zero (*Hidroloģijas stacijas "0"*),
  not above sea level. According to the LVĢMC dataset description, converting to
  the Latvian height system `LAS-2000,5` requires adding the station's gauge-zero
  height. Negative values represent water levels below gauge zero and are
  preserved unchanged.
- **Water temperature (`WTEMD`, `water_temperature_hourly_mean`):** hourly
  average water temperature in degrees Celsius, measured in the bottom layer
  (*piedibens slānī* / "depth" in LVĢMC's parameter table).

`rr.metadata(selection)` returns the station name (`NAME`), and
`rr.metadata(selection, extra=True)` adds `BEGIN_DATE` verbatim as published
(`YYYY.MM.DD HH:MM:SS` with no stated time zone; all 74 stations carry
`00:00:00`). `BEGIN_DATE` records the station operating start date rather than
coverage in the rolling 365-day observation archive. `END_DATE` is withheld
because all 74 retained stations carry LVĢMC's documented active-station
sentinel (`3999.12.31 23:59:00`) in the 2025-03-31 / 2026-12-18 snapshot.
`hidro_stacijas.csv` publishes no water-body name or drainage-area column, and
its `ELEVATION` column is withheld because all seven below-sea-level inland
stations (`HD073410`, `HD073424`, `HD073552`, `HD073808`, `HD073809`,
`HD073810`, `HD073813`) are missing their minus sign relative to LVĢMC's
archive and PRIS station tables, two other stations (`HD073400`, `HD073721`)
differ in value, and no named vertical datum is stated. Inspect field
definitions offline with `rr.metadata_fields("lv_lvgmc")`.

`data.gov.lv` silently caps CKAN DataStore SQL responses at 32,000 rows. A
single station over a full 365-day window contains at most 8,784 hourly rows per
parameter (17,568 for both parameters combined), well below that cap. If a
response ever returns 32,000 rows or more, RivRetrieve fails the request with
`source.response_truncated` rather than returning silently truncated data.

## Time, time zones and rolling retention

All timestamps are in fixed UTC (`+00:00`) with no daylight-saving shift. Both
European daylight-saving transition days contain 24 consecutive UTC hours. Naive
`start` and `end` bounds passed to `rr.fetch(...)` are interpreted directly as
UTC.

Timestamps mark the end of the preceding hourly averaging interval: LVĢMC notes
that the reading at `14:00` covers `13:00` to `13:59`. RivRetrieve records this
as interval support anchored at the interval end (`period_type="interval"`,
`period_anchor="end"`).

`hidro_arhiva_dati` retains a rolling window of roughly 365 days and is updated
once daily around `23:20 UTC`, with the latest published hour typically lagging
the update by about one to two hours (roughly 25 hours behind just before the
next daily refresh). LVĢMC states that values remain subject to quality-control
revision until the 20th day of the following month. Pass `cache="refresh"` when
re-fetching recent months to pick up revisions.

Requests for dates older than the rolling window, in the future, or for a
station without water temperature return an empty `HTTP 200` response rather
than an error. RivRetrieve marks empty responses and intervals adjacent to the
rolling-window edges as `unresolved` (incomplete inventory) in `rr.series(result)`
and `result.outcomes` so they do not overwrite or lock a local `cache="reuse"`
store as empty. Completed windows well inside the rolling buffer can still be
cached locally with `cache="reuse"`. Explicit `null` values in `VALUE` are
preserved as missing values, absent hourly rows stay absent, and malformed
responses or HTTP failures produce error issues.

## Terms and citation

LVĢMC publishes `hidrometeorologiskie-noverojumi` on `data.gov.lv` under the
[Creative Commons Zero v1.0 Universal (`CC0-1.0`)](https://creativecommons.org/publicdomain/zero/1.0/)
public-domain dedication (as listed under `dc:rights` and `license_id` on
`data.gov.lv`). Use of the portal is also subject to the
[data.gov.lv terms of use](https://data.gov.lv/lv/noteikumi), which require
lawful use and prohibit disruptive activity.

LVĢMC does not prescribe mandatory citation wording for `CC0-1.0` data, so
`provider.json` leaves `citation` unset (`null`). As a **suggested citation**
for traceability (not a publisher-mandated template):

> VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC).
> *Hidrometeoroloģiskie novērojumi* (`hidro_arhiva_dati`). Latvia's Open Data
> Portal (`https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi`).
> CC0-1.0. Accessed on YYYY-MM-DD.

Include the station identifier, quantity, and requested UTC period alongside
the access date.

## Sources

Publisher pages checked on 2026-12-18:

- [Dataset `hidrometeorologiskie-noverojumi`](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi): licence (`CC0-1.0`), UTC and interval-end documentation, rolling retention, revision schedule, and gauge-zero note.
- [Stations table `hidro_stacijas.csv`](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/93fd5e2c-20c4-496e-a920-ff29bda20383): station identifiers, names, and WGS84 coordinate description.
- [Parameters table `hidro_parametri.csv`](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/714ab60d-d93e-4403-b76d-2fb865d15d63): `LIMEN` and `WTEMD` descriptions, units, and valid ranges.
- [data.gov.lv terms of use](https://data.gov.lv/lv/noteikumi): general portal usage obligations.
- [Creative Commons Zero v1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/): licence text.

The station count describes the packaged catalogue. The example was retrieved
live on 2026-12-18. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider port tracking issue](https://github.com/RivRetrieve/RivRetrieve/issues/1300)
retain step summaries, deferred secondary-portal findings, and verification
limits.
