# Germany (Baden-Württemberg): LUBW (UDO 4.0)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_bw` |
| Country | Germany (Baden-Württemberg) |
| Published by | LUBW Landesanstalt für Umwelt Baden-Württemberg (Umweltinformationssystem UIS, UDO 4.0) |
| Read from | LUBW UDO 4.0 `EXPORTVIEWS` (`umweltdaten.lubw.baden-wuerttemberg.de/w/`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 255 state river gauges (1,020 selectable series). Availability depends on station and quantity |
| Station metadata | Station name and water-body name (`rr.metadata_fields("de_bw")`). No drainage area, elevation, or extra fields in UDO 4.0. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("de_bw")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Terms stated by publisher | [UIS-Nutzungsvereinbarung](https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung) (free reuse with mandatory attribution; no short SPDX licence identifier) |
| Agency documentation | [UDO 4.0 Landespegel](https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel), [LUBW Pegel- und Datendienst](https://www.lubw.baden-wuerttemberg.de/wasser/pegel-und-datendienst), [RIPS Metadaten](https://rips-metadaten.lubw.de/) |

Retrieve five days of daily mean discharge at station `105`, Kirchen-Hausen on the Donau:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_bw",
    station="105",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2026-12-23", end="2026-12-27", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-12-23T00:00:00.000000,unknown,7.8,m3/s
2026-12-24T00:00:00.000000,unknown,7.8,m3/s
2026-12-25T00:00:00.000000,unknown,7.34,m3/s
2026-12-26T00:00:00.000000,unknown,6.91,m3/s
2026-12-27T00:00:00.000000,unknown,6.58,m3/s
5
[('info', 'provenance.license_not_established')]
```

The request returned five daily mean discharge values in m³/s. The `time_zone`
column is `"unknown"` because LUBW's UDO 4.0 `EXPORTVIEWS` responses omit time-zone
metadata. The informational issue `provenance.license_not_established` means the
packaged provider catalogue has no short SPDX licence identifier because LUBW
publishes custom UIS terms; it does not mean retrieval failed. `cache="bypass"`
queries the live service instead of reading a local cache. This output was checked
on 2026-12-31 against a retained response; live operational records can reflect
retrospective revisions. See [Usage](../usage.md) for general selection and result
handling.

## Who measures, and who publishes

LUBW Landesanstalt für Umwelt Baden-Württemberg operates and publishes
Baden-Württemberg's state river gauging network (*Landespegel*) through its
Umweltinformationssystem (UIS) and UDO 4.0 web service at
`https://umweltdaten.lubw.baden-wuerttemberg.de/w/`. No API key or account is
required.

Station identifiers (`station_id`) use LUBW UDO's numeric `Messstellennummer`
(for example `"105"` for *Kirchen-Hausen*). Do not confuse `Messstellennummer`
with the `DASA` gauge numbers shown on LUBW's flood-forecasting portal (HVZ) or
hydrological information system (NIZ); those are separate identifier schemes.

The packaged catalogue holds 255 state river gauges:

- 253 gauges carry `EPSG:4326` coordinates from LUBW's UDO 4.0 KML export. Two
  gauges (`1118`, *Königsbronn* on the *Leerausbach*, and `1462`,
  *Wendlingen-Kläranlage* on the *Neckar*) publish `(0.0, 90.0)` placeholder
  coordinates in the KML export, so RivRetrieve leaves their coordinates null with
  `crs="unknown"`.
- Eight gauges carry an `(Add.)` suffix in LUBW's station name (such as `76167`,
  *Bleibach-WKA (Add.)* on the *Elz*), indicating a summed or combined discharge
  gauge. RivRetrieve preserves those station names verbatim.

`de_bw` covers Baden-Württemberg's state river gauges. Federal waterway gauges
along the Rhine and Neckar are published separately in
[`de_pegelonline`](de_pegelonline.md), and nationwide federal/state compilations
appear in [`de_niwis`](de_niwis.md). Several LUBW datasets are outside `de_bw`'s
current scope:

- Three Lake Constance (*Bodensee*) lake-level gauges (`906`, `913`, and `76171`)
  are excluded from the river catalogue.
- Multi-year historical sub-daily (hourly and 15-minute) archives hosted behind
  UDO's interactive Cadenza workbooks.
- Baden-Württemberg's separate river water-temperature monitoring network.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `landespegel-bw-tagesmittelwert:parameter-id=1` | `P1D` | Mean | `m³/s` | `m3/s` |
| `stage` | `landespegel-bw-tagesmittelwert:parameter-id=2` | `P1D` | Mean | `cm` | `m` |
| `discharge` | `landespegel-bw-tagesaktuelle-werte:parameter-id=1` | `PT15M` | Mean | `m³/s` | `m3/s` |
| `stage` | `landespegel-bw-tagesaktuelle-werte:parameter-id=2` | `PT15M` | Mean | `cm` | `m` |

`landespegel-bw-tagesmittelwert` serves daily mean discharge (`parameter-id=1`) and
daily mean stage (`parameter-id=2`). `landespegel-bw-tagesaktuelle-werte` serves
15-minute mean discharge (`parameter-id=1`) and 15-minute mean stage
(`parameter-id=2`) over a rolling five-day window. There is no separate `variant`
parameter and no observation-level quality or approval status column in UDO 4.0
`EXPORTVIEWS` responses.

RivRetrieve keeps discharge in cubic metres per second (`m3/s`) and converts stage
from centimetres to metres (divide by 100). Pass `frequency="P1D"` or
`frequency="PT15M"` to `rr.find(...)` to select daily or 15-minute series.

Inspect available series and station metadata offline before fetching:

```python
kirchen = rr.find(provider="de_bw", station="105")

series_table = rr.series(kirchen).select(
    "published_id", "quantity", "frequency", "statistic", "source_unit", "unit", "vertical_datum"
)
station_info = rr.metadata(kirchen).select("station_name", "water_body_name")
```

UDO 4.0 does not publish gauge-zero elevations, vertical datums, or catchment
drainage areas for `de_bw`, so stage `vertical_reference` and `vertical_datum`
remain unknown (`None`) and `rr.metadata(...)` exposes `station_name` and
`water_body_name` with no extra columns. Inspect declared fields offline with
`rr.metadata_fields("de_bw")`.

LUBW encodes missing observations inside `EXPORTVIEWS` using the sentinel value
`-999`. RivRetrieve converts `-999` to `None` while keeping the timestamp row,
preserving the distinction between published missing slots and absent timestamps.
All finite non-sentinel negative readings are preserved verbatim without silent
filtering, including valid negative stage readings below gauge zero (such as
`-0.136 m` at `1137`, *Lontal* on the *Lone*) and occasional raw negative discharge
readings (such as at `76170`, *Calmbach-Mitte* on the *Große Enz*).

Recent observations in UDO 4.0 are unverified operational raw data (*ungeprüfte
Rohdaten*) that can change retrospectively after LUBW quality control or
rating-curve (*Abflusstafel*) updates. UDO 4.0 also formats `EXPORTVIEWS` discharge
values to three significant figures (for example `0.001 m³/s` below `1 m³/s`,
`0.1 m³/s` between `10` and `100 m³/s`, and whole `1 m³/s` above `100 m³/s`).

## Time, coverage, and API behavior

UDO 4.0 `EXPORTVIEWS` responses omit time-zone and day-boundary columns, and
published LUBW workbook metadata (`Europe/Berlin`) and HVZ hydrology documentation
(`MEZ`, UTC+01:00) do not agree on a single fixed offset versus civil local time
across daylight saving transitions. RivRetrieve therefore keeps `time_zone` as
`"unknown"` on every row and refuses UTC conversion: calling `rr.to_utc(result)`
raises `FatalContractError`. Naive `start` and `end` bounds passed to
`rr.fetch(...)` are matched directly against the source's naive timestamps.
Because the rolling five-day 15-minute feed has not yet been observed across an
October daylight saving fall-back transition, and RivRetrieve rejects duplicate
timestamps rather than guessing an offset, a 15-minute fetch spanning a fall-back
Sunday will fail with `source.unsupported_structure` if LUBW emits repeated
`02:00` to `02:45` wall-clock timestamps without a UTC offset.

Daily and 15-minute routes differ in historical reach and update behavior:

- Daily means (`frequency="P1D"`) span multiple decades for long-running gauges
  (back to `1922-11-01` at `105`, *Kirchen-Hausen*). Today's partial daily mean
  updates intraday, so RivRetrieve caches finalized historical days (`cache="reuse"`)
  while refreshing recent trailing days.
- 15-minute means (`frequency="PT15M"`) cover a rolling five-day buffer with a
  typical 2 to 4 hour batch ingestion lag. Queries outside the active five-day
  buffer report uncovered ranges as unresolved while preserving previously cached
  observations locally.

A station being listed in the catalogue does not guarantee observations for every
quantity or requested period. Because UDO 4.0 returns the same empty `HTTP 200`
payload for an unmeasured series, an unknown parameter, or a temporarily empty
response, RivRetrieve reports empty `HTTP 200` responses as unresolved rather than
caching them as permanently empty. Check [issues](../usage.md#issues) and
`rr.series(result)` before interpreting an empty or partial result.

LUBW does not publish a numeric rate limit for UDO 4.0 `EXPORTVIEWS`. Inspect
RivRetrieve's request policy offline with `rr.policy("de_bw")`; see
[Request policies](../request-policies.md).

## Terms and citation

LUBW publishes UDO 4.0 data under the
[UIS-Nutzungsvereinbarung](https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung),
which states the mandatory attribution wording:

> Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die
> LUBW hinzuweisen: „Grundlage: Daten aus dem Umweltinformationssystem (UIS) der
> LUBW Landesanstalt für Umwelt Baden-Württemberg".

In English, unofficially: data from LUBW's Umweltinformationssystem (UIS) may be
used and redistributed free of charge provided the attribution above is shown in an
appropriate place. LUBW provides operational hydrological data without warranty of
accuracy or completeness, and recent records are unverified raw data. Because UIS
uses custom terms rather than a short SPDX licence identifier, `rr.describe("de_bw")`
records LUBW's verbatim German attribution string in `citation` and omits the
`license` key (`result.provenance.license` is `None`).

Suggested citation composed by RivRetrieve (fill in the bracketed access date):

> LUBW Landesanstalt für Umwelt Baden-Württemberg. Grundlage: Daten aus dem
> Umweltinformationssystem (UIS) der LUBW Landesanstalt für Umwelt
> Baden-Württemberg (UDO 4.0 Landespegel,
> `https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel`). Accessed
> [YYYY-MM-DD]. Changes by RivRetrieve: stage converted from cm to m.

## Sources

Publisher pages checked on 2026-12-30 and 2026-12-31:

- [UDO 4.0 Landespegel](https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel): state river gauging network, station catalogue KML/table, and `EXPORTVIEWS` daily and 15-minute observation services.
- [UIS-Nutzungsvereinbarung](https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung): reuse terms and mandatory attribution text.
- [LUBW Pegel- und Datendienst](https://www.lubw.baden-wuerttemberg.de/wasser/pegel-und-datendienst): overview of LUBW's hydrological gauging service.
- [RIPS Metadaten](https://rips-metadaten.lubw.de/): publisher metadata records for the Baden-Württemberg *Pegel* network.

The station count describes the packaged catalogue. The opening example was checked
against a retained 2026-12-31 UDO 4.0 capture. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider port record](https://github.com/RivRetrieve/RivRetrieve/issues/884)
retain source checks, verification comparisons, and scope limits.
