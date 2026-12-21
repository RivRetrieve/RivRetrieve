# Germany: PEGELONLINE

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_pegelonline` |
| Country | Germany |
| Published by | Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) / Generaldirektion Wasserstraßen und Schifffahrt (GDWS), via PEGELONLINE |
| Read from | PEGELONLINE REST API v2 (`pegelonline.wsv.de`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 764. Availability depends on station and quantity |
| Station metadata | Station name, water-body name, gauge-zero elevation (`m`), and station identifiers, river kilometre, and operating agency (`extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("de_pegelonline")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by PEGELONLINE | [Datenlizenz Deutschland – Zero – Version 2.0](https://www.govdata.de/dl-de/zero-2-0) (`DL-DE->Zero-2.0`) |
| Agency documentation | [PEGELONLINE overview](https://www.pegelonline.wsv.de/webservice/ueberblick), [REST API v2 guide](https://www.pegelonline.wsv.de/webservice/guideRestapi) |

Retrieve three days of discharge at station `616dd98e-816d-4e17-b8cd-57b163dbc8a2`,
HOFKIRCHEN on the Donau:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_pegelonline",
    station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
    quantity="discharge",
)

result = rr.fetch(selection, start="2026-11-27", end="2026-11-29", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2026-11-27T00:00:00.000000,+01:00,370.0,m3/s
2026-11-27T00:15:00.000000,+01:00,381.0,m3/s
2026-11-27T00:30:00.000000,+01:00,384.0,m3/s
288
[('info', 'provenance.citation_not_established')]
```

The request returned 288 fifteen-minute readings in m³/s over the three days;
the preview shows the first three. The informational issue
`provenance.citation_not_established` means the packaged provider catalogue has
no configured citation. It does not mean retrieval failed. `cache="bypass"`
requests the PEGELONLINE API rather than a local cache. This output was checked
on 2026-11-30. A window that includes the current day can show more rows on a
later run, as new readings keep publishing; a later retrieval need not
reproduce this output exactly.
See [Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

The regional Wasserstraßen- und Schifffahrtsämter (WSAs) of the WSV operate the
gauges along Germany's federal waterways (the Rhine, Elbe, Danube, Weser, Ems,
Mosel and others), supervised by GDWS in Bonn. PEGELONLINE, hosted by ITZBund
and developed by EES GmbH, is WSV/GDWS's near-real-time publication platform for
this network.

No API key or account is required. Station identifiers (`station_id`) in
RivRetrieve use PEGELONLINE's `uuid`, rather than the agency's numeric
*Pegelnummer* (`number`), because `uuid` identifies every station uniquely across
coastal and inland waterways.

The 764 hydrological stations in the packaged catalogue exclude 23 stations from
PEGELONLINE's 787 raw catalogue entries that publish only non-hydrological
series (such as air temperature, precipitation, or bridge clearance). Of those
764 stations, 711 publish coordinates (`EPSG:4326`), while 53 omit coordinates
(`crs="unknown"` in RivRetrieve). The 764 stations include 62 open-sea and lagoon
tide gauges across four coastal water-body groups (`OSTSEE`: 30, `NORDSEE`: 20,
`JADE`: 8, `OSPH`: 4), all mapped under `stage`.

PEGELONLINE also mirrors a modest number of gauges it does not itself operate: a
handful of German institutions outside WSV, and gauges operated by agencies in
neighbouring countries along cross-border basins (Rhine and Danube border gauges,
plus 6 Czech Povodí Labe gauges such as Týniště). Licensing does not vary by
origin: PEGELONLINE's terms state one licence, `DL-DE->Zero-2.0`, over everything
the site redistributes, with no exception for mirrored data. Inspect the
operating authority in `rr.metadata(selection, extra=True)` via the `agency`
column (alongside `number`, `km`, `shortname`, and `water_shortname`). The
[provider research record](https://github.com/RivRetrieve/RivRetrieve/issues/874)
has the full station-level breakdown.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q` | `PT10M`, `PT15M` | `Unknown` | m³/s | m³/s |
| `stage` | `W` | `PT1M`, `PT5M`, `PT10M`, `PT15M` | `Unknown` | cm, m+NN, or m+PNP | m |
| `temperature` | `WT` | `PT1M`, `PT5M`, `PT15M`, `PT1H` | `Unknown` | °C | °C |
| `stage` | `TRM` | `Unknown` | `Unknown` | cm | m |
| `temperature` | `TRM_WT` | `Unknown` | `Unknown` | °C | °C |

`W`, `Q`, and `WT` are regular telemetry products whose published reporting
interval varies by station (`W`: 1, 5, 10, or 15 min; `Q`: 10 or 15 min; `WT`:
1, 5, 15, or 60 min). Pass `frequency=` to `rr.find(...)` (for example,
`rr.find(provider="de_pegelonline", quantity="discharge", frequency="PT15M")`) to
select a specific regular interval, or inspect exact per-station frequencies and
units offline with `rr.series(selection)`. `TRM` and `TRM_WT` are separate
products, not `variant`s of `W` and `WT`, and keep `Frequency` as `Unknown`
because PEGELONLINE publishes no fixed uniform interval for them. There is no
separate `variant` parameter to choose for `de_pegelonline` products, though you
can pass a source product code as `variant=` in `rr.find(...)` (such as
`variant="TRM"`).

Continuous telemetry streams (`W`, `Q`, and `WT`) publish unchecked raw
readings (*ungeprüfte Rohdaten*; a minority of stations carry edited labels such
as `ABFLUSS` alongside `ABFLUSS_ROHDATEN`). Scheduled reading series (`TRM` and
`TRM_WT`, *Terminwerte*) are plausibilized staff readings reported at one to
three fixed local times per day; `TRM_WT` currently returns only empty responses
(`[]`) in live checks. PEGELONLINE does not declare a statistic for any of the
five products, so `Statistic` remains `Unknown`.

`W` and `TRM` publish stage in one of three native units, and RivRetrieve keeps
each distinct:

- `cm`: relative to the station's own gauge zero (*Pegelnullpunkt*).
  RivRetrieve converts to metres (÷ 100).
- `m+NN`: already in metres, an absolute elevation above sea level
  (*Normalnull*). RivRetrieve does not rescale it.
- `m+PNP`: already in metres, but still relative to the station's own gauge
  zero, not sea level. RivRetrieve does not rescale it.

`source_unit` keeps the published native unit in `rr.series(...)` and `result.data`,
so you can tell these apart after conversion. A label such as "metres" does
not by itself say which of these a value is relative to; check `source_unit`
rather than assuming.

For `TRM` (and `TRM_WT` when published), PEGELONLINE may include a per-reading
`difference` field (`Float64`), giving the change from the previous day's
scheduled reading. RivRetrieve preserves this field on observation-level
annotations under schema `de_pegelonline.trm`. Retrieve annotations directly
with `rr.annotations(result)` or merge them into a single table with
`result.to_polars(annotations=True)` (or `annotations="difference"`). Be aware
that `difference` stays in PEGELONLINE's native unit (`cm` for `TRM`), whereas
`result.data["value"]` is converted to metres (`m`).

For station elevation, `rr.metadata(selection)` populates core `elevation_m`
from `w_gauge_zero_value` in metres (`m`) together with the published vertical
datum (`w_gauge_zero_unit`, such as `m. ü. NHN`, `m. ü. NN`, `m ü. A.`, or
`mü.M.`) in core `elevation_datum`. This value is the stage (`W`) gauge-zero
altitude (*Pegelnullpunkt*), not ground elevation. Stations using sea-level
stage (`m+NN`) or lacking a `W` timeseries publish no gauge zero, so
`elevation_m` and `elevation_datum` are `null`. Inspect all declared fields
(including `shortname`, `water_shortname`, `number`, `km`, and `agency` in
`extra=True`) with `rr.metadata_fields("de_pegelonline")`.

RivRetrieve keeps missing and zero readings distinct for `de_pegelonline`:
missing timestamps in regular `W`, `Q`, and `WT` feeds are absent rows rather
than null placeholders, scheduled `TRM` readings can carry explicit `null`
values, valid `0.0` and negative stage values (below gauge zero or coastal low
water) are preserved unchanged, and failed HTTP or malformed payloads are
reported as error issues rather than empty data.

## Time, time zones and rolling retention

PEGELONLINE uses `Europe/Berlin` local legal time with explicit UTC offsets
(`+01:00` CET/MEZ in winter, `+02:00` CEST/MESZ in summer). Naive `start` and
`end` bounds passed to `rr.fetch(...)` are interpreted directly as
`Europe/Berlin` wall-clock time. Spring-forward nonexistent gap instants advance
cleanly to the first valid local instant, and during the autumn daylight-saving
fallback (`02:00`–`02:59` occurring twice), the repeated hours stay distinct via
their `+02:00` and `+01:00` `time_zone` offsets (`start` begins at the earlier
`+02:00` occurrence and `end` runs through the later `+01:00` occurrence).
Retrieved rows preserve the native local `time` and `time_zone` columns; call
`rr.to_utc(result)` (see [Usage](../usage.md)) to convert observations onto a
uniform UTC axis.

PEGELONLINE's REST API v2 serves a rolling window of roughly the last 31 days;
there is no historical archive behind this route. A request for dates older than
that buffer (or in the future, or for an inactive timeseries) returns `HTTP 200`
with `[]`, not a dry riverbed or an inactive gauge. RivRetrieve records empty or
unretained rolling responses as incomplete/unresolved in `rr.series(result)` so
they are never stored as complete observations in your local cache. Covered
windows within the ~31-day rolling buffer can still accumulate locally with
`cache="reuse"` for offline reuse. Check [issues](../usage.md#issues) and
`rr.series(result)` before interpreting an empty result or partial outcome as
anything else.

## Terms and citation

PEGELONLINE's terms page states:

> Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten,
> dürfen übernommen werden. Dies geschieht auf der Grundlage der Lizenz
> DL-DE->Zero-2.0

In English, unofficially: information, products or services you receive from
this website may be reused, under the licence `DL-DE->Zero-2.0`. [Datenlizenz
Deutschland – Zero – Version 2.0](https://www.govdata.de/dl-de/zero-2-0)
permits unrestricted commercial and non-commercial use, modification and
redistribution, without mandatory attribution.

PEGELONLINE gives no formatted citation. Name WSV/GDWS and PEGELONLINE as the
source, and retain the station, quantity, requested period and access date to
make the retrieved record traceable. This is practical guidance, not a
PEGELONLINE citation template.

## Sources

Publisher pages checked on 2026-11-30:

- [PEGELONLINE overview](https://www.pegelonline.wsv.de/webservice/ueberblick): publisher, network and service description.
- [REST API v2 guide](https://www.pegelonline.wsv.de/webservice/guideRestapi): request shape, fields and the rolling retention window.
- [PEGELONLINE terms of use](https://pegelonline.wsv.de/gast/nutzungsbedingungen): licence and mirrored third-party data.
- [Datenlizenz Deutschland – Zero – Version 2.0](https://www.govdata.de/dl-de/zero-2-0): the licence's own terms.

The station count describes the packaged catalogue. The example was retrieved
live on 2026-11-30. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider research record](https://github.com/RivRetrieve/RivRetrieve/issues/874)
retain commands, source checks, exact output and the limits of these checks.
