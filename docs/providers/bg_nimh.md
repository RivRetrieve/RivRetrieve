# Bulgaria: NIMH

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `bg_nimh` |
| Country | Bulgaria |
| Published by | National Institute of Meteorology and Hydrology (НИМХ / NIMH) |
| Read from | NIMH Open Data daily river-runoff CSVs (`info.meteo.bg/openData`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 68 operational inland gauges (66 river gauges and 2 diversion canals) |
| Station metadata | Station name and water-body name. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Terms stated by NIMH | NIMH Open Data Terms (`consent.js`, Directive (EU) 2019/1024, Directive 2003/4/EC, INSPIRE 2007/2/EC); mandatory НИМХ / NIMH attribution and transformation notice required |
| Agency documentation | [NIMH Open Data portal](https://info.meteo.bg/openData/), [NIMH River Runoff](https://info.meteo.bg/openData/river-runoff/), [NIMH Hydrology Division](https://hydro.bg/) |

Retrieve two days of daily 08:00 instantaneous discharge at station `16850`,
Ogosta at Butan:

```python
import rivretrieve as rr

selection = rr.find(
    provider="bg_nimh",
    station="16850",
    quantity="discharge",
    frequency="P1D",
    statistic="instantaneous",
)

result = rr.fetch(selection, start="2026-11-29", end="2026-11-30", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-11-29T08:00:00.000000,Europe/Sofia,11.738,m3/s
2026-11-30T08:00:00.000000,Europe/Sofia,10.297,m3/s
[('info', 'provenance.license_not_established')]
```

The request returned two instantaneous 08:00 `Europe/Sofia` provisional
discharge readings in m³/s from NIMH's daily `WEB_stations_HYDRO{YYYYMMDD}.csv`
files with zero transport or structural issues. The informational issue
`provenance.license_not_established` means the packaged provider catalogue
leaves `license` unset (`None`) because NIMH publishes bespoke Bulgarian Open
Data Terms (`consent.js`) rather than a standard SPDX licence identifier; it
does not indicate a retrieval failure or mean attribution is optional; see
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, requests NIMH's daily
CSV files directly without reading or writing a local cache. Passing
`cache="reuse"` stores downloaded days locally so repeated queries reuse cached
days (and keep days that later roll off NIMH's rolling server retention
window). Co-requested stations and products within the same calendar day share
one HTTP `GET` request while isolating malformed cells per station and product.
This output was checked live on 2026-11-30. See [Usage](../usage.md) for
selection options and result handling.

## Who measures, and who publishes

Bulgaria's National Institute of Meteorology and Hydrology (Национален институт
по метеорология и хидрология, НИМХ / NIMH), under the Ministry of Environment
and Water (МОСВ / MOEW), operates Bulgaria's National Hydrometeorological
Network across all four Water Management Basin Districts (Danube, Black Sea,
East Aegean, and West Aegean) and publishes daily operational river-runoff CSVs
on its Open Data portal (`info.meteo.bg/openData`).

Public requests use HTTPS with zero credentials. RivRetrieve searches the
packaged offline catalogue built from NIMH's 2025 Hydrometric Station Register
(`Registar_XMC_NIMH_2025.pdf`) and `rekiDataConstB.txt`; `rr.fetch` then
downloads the corresponding daily UTF-8 CSVs
(`static/hydro/maps/WEB_stations_HYDRO{YYYYMMDD}.csv`). Station identifiers are
five-digit NIMH hydrometric codes (`№ ХМС`) stored as strings such as `"16850"`.

The packaged `bg_nimh` catalogue includes all `68` operational (`оперативна`)
stations published on `info.meteo.bg/openData`:

- **Watercourse scope:** `66` natural inland river gauges and `2` operational
  diversion canals (`51371` Bistritsa left-bank canal and `71801` Pasha Ark
  canal).
- **Non-operational register stations:** The remaining `164` regime (`режимна`)
  and unnumbered (`*`) gauges listed in `Registar_XMC_NIMH_2025.pdf` are omitted
  from `info.meteo.bg/openData` and excluded from the packaged catalogue.
- **Danube mainstem:** Danube mainstem gauges in Bulgaria are operated by EAEMDR
  (APPD) outside `bg_nimh`.

## What you can retrieve

NIMH publishes two instantaneous daily series per operational station:
provisional rated discharge (`Q`) and staff-gauge water level (`H`), both observed
at `08:00` local civil time (`Europe/Sofia`):

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q` | `P1D` | Instantaneous | m³/s | m³/s |
| `stage` | `H` | `P1D` | Instantaneous | cm | m |

- **Daily snapshot semantics:** Both `Q` and `H` are single-instant `08:00
  Europe/Sofia` observations emitted once per calendar day (`frequency="P1D"`,
  `statistic="instantaneous"`). Daily means and water temperature remain
  unpublished on `info.meteo.bg/openData`.
- **Stage unit conversion and negative values:** RivRetrieve converts native
  `H` from centimetres (`cm`) to canonical metres (`m`, `× 0.01`). Negative
  stage values below local gauge zero (for example `-0.84 m` on 2026-11-30 at
  station `51880`) are physically valid and preserved without filtering.
- **Polite service policy:** Service `bg_nimh.opendata` (inspectable via
  `rr.policy("bg_nimh")`) recommends `minimum_interval_seconds=0.25` and
  `max_in_flight=2` with zero hard publisher numeric rate limits. Callers can
  adjust pacing via `RequestPolicy`, `ServicePolicyOverride`, or
  `RIVRETRIEVE_MAX_IN_FLIGHT`.

## Source annotations

RivRetrieve preserves NIMH's auxiliary daily columns and series-level caveats
as declared source annotations while leaving `result.data` unmodified:

- **Observation annotations (`bg_nimh.daily_csv`):** Access via
  `result.to_polars(annotations=True)`, `rr.annotations(result,
  schema="bg_nimh.daily_csv")`, or by field name:
  - `delta_h_cm` (`Int64`): Published 24-hour stage change (`dH`, in `cm`)
    between consecutive `08:00 Europe/Sofia` readings (null on unmeasured
    `n.a.` days).
  - `flow_threshold_code` (`String`): NIMH `condition1` hydrological class
    relative to 1991–2006 IHA daily discharge quantiles (`"1"` low `< 25th`
    percentile, `"2"` medium, `"3"` high `> 75th` percentile, `"4"` flood
    warning `≥ 20-year` annual max `Q`, `"0"` unmeasured `n.a.`, `""` unrated
    diversion canals `51371` and `71801`).
  - `stage_trend_code` (`String`): NIMH `condition2` stage-change direction
    code (`"6"` falling `dH < 0`, `"7"` rising `dH > 0`, `"8"` unchanged
    `dH == 0`, `"0"` unmeasured `n.a.`).
  - Unmeasured `n.a.` rows are excluded from `result.data` and retained in the
    observation annotation table with `measured=False`.
- **Series annotations (`bg_nimh.series`):** Access via
  `rr.series(result, annotations=True)`:
  - `provisional_rating_curve` (`Boolean`): `True` for all operational
    discharge (`Q`) series (computed from unvalidated provisional rating
    curves, *временни ключови криви*); `False` for stage (`H`).
  - `sediment_unreliable_flag` (`Boolean`): `True` for station `51880` (Struma
    at Marino Pole, which carries NIMH's `**` footnote warning that sediment
    deposition makes levels and discharges unreliable); `False` for all other
    67 operational stations.

## Time, vertical reference, and availability limits

- **Time zone and timestamp anchor:** Timestamps are local wall-clock
  `08:00:00` in `Europe/Sofia` (EET `UTC+02:00` in winter, EEST `UTC+03:00` in
  summer), clipped on `ClippingAxis.SOURCE_TIMESTAMP`. EU DST transitions occur
  at `03:00`/`04:00`, so `08:00 Europe/Sofia` is unambiguous on every day of
  the year.
- **Vertical reference and datum:** Stage (`H`) is measured above each
  station's local gauge zero (`vertical_reference="gauge_zero"`). Gauge-zero
  elevations and vertical datum remain unpublished in NIMH's Open Data files
  and the 2025 Hydrometric Register (`vertical_datum` stays `source_silent`).
- **Rolling retention boundary:** NIMH purges older daily CSVs on a
  calendar-month rollover, retaining the current calendar month plus the three
  prior calendar months (checked live on 2026-11-30: `2026-07-31` returned HTTP
  404 while `2026-08-01` returned HTTP 200). Requests for expired dates or for
  today's CSV before morning publication receive HTTP 404; RivRetrieve emits a
  `warning` issue (`source.http_not_found`) and marks the missing day's outcome
  as `failed` (`OutcomeStatus.FAILED`) while returning valid days in the same
  request. Because HTTP 404 is recorded as a failed day rather than a confirmed
  empty day, `cache="reuse"` does not cache missing `404` days as empty and
  re-requests them on later calls so a morning fetch before publication can
  recover once NIMH publishes today's file.
- **Horizontal CRS:** Station coordinates are `EPSG:4326` (WGS84 / statutory
  Bulgarian BGS2005 decimal degrees, verified within `0.0005°` against six of
  NIMH's own ICPDR `DanubeHIS` entries).

## Terms and citation

Observations are retrieved from `https://info.meteo.bg/openData/`, governed by
NIMH's 6-clause Open Data Terms (`info.meteo.bg/openData/js/consent.js`) under
Directive (EU) 2019/1024, Directive 2003/4/EC, and INSPIRE Directive 2007/2/EC.
Packaged metadata leaves `license` unset (`None`) and carries NIMH's verbatim
Bulgarian Clause 1 attribution text as `citation`; the verbatim Bulgarian terms
and attribution statements (and their archive bindings) are recorded in
`rr.provenance("bg_nimh")`. Reuse (including processing,
aggregation, and commercial or open-source integration) requires:

1. **Mandatory attribution** to НИМХ / NIMH as the primary data source.
2. **Explicit transformation notice** whenever values are processed or
   converted relative to the original (such as RivRetrieve's conversion of
   stage from `cm` to `m`).
3. **Prohibition of misleading representation or commercial trademark misuse**
   without written NIMH consent.

Suggested citation:

> Primary hydrometric data provided by the National Institute of Meteorology
> and Hydrology of Bulgaria (НИМХ / NIMH, https://info.meteo.bg/openData/),
> reused under NIMH Open Data Terms (`consent.js`: Directive (EU) 2019/1024,
> Directive 2003/4/EC, INSPIRE Directive 2007/2/EC). Stage values converted by
> RivRetrieve from native centimetres (cm) to metres (m).

## Sources

Publisher portals, Open Data files, and legal terms checked on 2026-11-30:

- [NIMH Open Data portal (`info.meteo.bg/openData`)](https://info.meteo.bg/openData/):
  daily operational river-runoff CSVs (`WEB_stations_HYDRO{YYYYMMDD}.csv`),
  [station coordinate table (`rekiDataConstB.txt`)](https://info.meteo.bg/openData/static/rekiDataConstB.txt),
  and [Bulgarian Open Data Terms (`consent.js`, Clauses 1 through 6)](https://info.meteo.bg/openData/js/consent.js).
- [NIMH Hydrological Portal river table (`hydro.bg`)](https://hydro.bg/bg/t1.php?ime=&gr=data/&gn=tablRekiB2017):
  table schema defining `08:00` local observation time, `H` (cm above gauge
  zero), `Q` (m³/s from provisional rating curves), `dH` (24-hour stage change
  in cm), `condition1`/`condition2` codes, and the station `51880`
  sediment-deposition (`**`) footnote.
- [NIMH Register of Hydrometeorological Stations (`Registar_XMC_NIMH_2025.pdf`)](https://hydro.bg/bg/data/Registar_XMC_NIMH_2025.pdf):
  official 5-digit station numbers (`№ ХМС`), Bulgarian station names, and
  river names.
- [ICPDR DanubeHIS](https://www.danubehis.org/):
  six NIMH hydrometric station pages (`BG16850_HYDRO`, `BG18850_HYDRO`,
  `BG21800_HYDRO`, `BG22800_HYDRO`, `BG23850_HYDRO`, `BG31830_HYDRO`)
  cross-checking NIMH coordinates as `EPSG:4326` decimal degrees within
  `0.0005°`.

The station count (`68`) and product count (`2`) describe the packaged
catalogue snapshot (`2026-11-30`). Live example outputs were checked on
`2026-11-30` against the `2026-11-29` and `2026-11-30` daily CSVs. A
successful example retrieval does not establish continuous coverage across
other dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs and verification commands.
