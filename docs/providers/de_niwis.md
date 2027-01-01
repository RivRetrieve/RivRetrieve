# Germany (Nationwide): BfG / LAWA NIWIS

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `de_niwis` |
| Country | Germany |
| Published by | Bundesanstalt für Gewässerkunde (BfG) on behalf of LAWA and participating federal and state authorities |
| Read from | NIWIS public REST JSON API (`niwis-online.de/api/daten`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 395 curated surface-water gauges across 15 German jurisdictions (WSV Federal plus 14 *Länder*). Availability depends on station and quantity |
| Station metadata | Station name, water-body name, catchment area (`km²`), gauge-zero elevation (`m` with verbatim `hoehensystem` datum), plus per-station `lizenz`, `landcode`, `institution`, `betreiber`, `gkz`, `lageGewaesser`, and `bemerkung` via `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (15,000-row per-request cap). Inspect with `rr.policy("de_niwis")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by the publisher | Per-station open licences (`dl-zero-de/2.0`, `dl-by-de/2.0` / `dl-de/by-2-0`, `cc-by/4.0`, and ShareAlike `cc by-sa 3.0` on 10 gauges), exposed per station via `rr.metadata(..., extra=True)` under [NIWIS Nutzungsbedingungen](https://niwis-online.de/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN) and [Datenquellen und Lizenzen](https://niwis-online.de/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN) |
| Agency documentation | [NIWIS portal](https://niwis-online.de/), [NIWIS public API documentation](https://niwis-online.de/redaktion/seite/215) |

Retrieve five days of daily mean discharge at station `DESM_DEXX2790010`, Rees on
the Rhein:

```python
import rivretrieve as rr

selection = rr.find(
    provider="de_niwis",
    station="DESM_DEXX2790010",
    quantity="discharge",
)

result = rr.fetch(selection, start="2024-12-01", end="2024-12-05", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2024-12-01T00:00:00.000000,unknown,2505.522,m3/s
2024-12-02T00:00:00.000000,unknown,2555.867,m3/s
2024-12-03T00:00:00.000000,unknown,2543.178,m3/s
5
[('info', 'provenance.license_not_established'), ('info', 'provenance.citation_not_established')]
```

The request returned 5 daily mean discharge values in m³/s; the preview shows
the first three. The informational issues `provenance.license_not_established`
and `provenance.citation_not_established` appear because NIWIS publishes
distinct licences per originating authority (carried in station metadata)
rather than one provider-wide licence or mandatory citation template. They do
not mean retrieval failed. `cache="bypass"` queries NIWIS directly rather than
reading from a local cache. This output was checked live on 2026-12-21; a
successful example does not guarantee continuous coverage across all stations
or dates. See [Usage](../usage.md) for general selection and result handling.

To inspect missing-day sentinel flags (`Fehlwert`, `BfGAdded`,
`BfGUnplausibel`) and per-station licensing metadata:

```python
import rivretrieve as rr

flagged = rr.find(
    provider="de_niwis",
    station="DESM_DEBB5860101",
    quantity="discharge",
)

flagged_result = rr.fetch(flagged, start="2026-12-10", end="2026-12-19", cache="bypass")

slots = rr.annotations(flagged_result, schema="de_niwis.daily_observations")
print(slots.select("time", "measured", "flag").tail(6).write_csv(), end="")

meta = rr.metadata(flagged, extra=True).select("station_name", "landcode", "lizenz", "institution")
print(meta.write_csv(), end="")
```

Output:

```text
time,measured,flag
2026-12-14T00:00:00.000000,true,
2026-12-15T00:00:00.000000,false,Fehlwert
2026-12-16T00:00:00.000000,false,BfGAdded
2026-12-17T00:00:00.000000,false,BfGAdded
2026-12-18T00:00:00.000000,false,BfGAdded
2026-12-19T00:00:00.000000,false,BfGAdded
station_name,landcode,lizenz,institution
Grünheide 2,DEBB,dl-zero-de/2.0,LfU Brandenburg
```

## Who measures, and who publishes

The Bundesanstalt für Gewässerkunde (BfG, Referat M1, Koblenz) operates the
Niedrigwasser-Informationssystem (NIWIS) on behalf of the
Bund/Länder-Arbeitsgemeinschaft Wasser (LAWA) and participating German federal
and state water authorities. No API key or account is required.

The packaged catalogue holds 395 curated surface-water gauges across 15 German
jurisdictions: the federal Wasserstraßen- und Schifffahrtsverwaltung des Bundes
(WSV, `DEXX`: 71 gauges) and 14 German *Länder* (Thuringia `DETH`: 61, Bavaria
`DEBY`: 53, North Rhine-Westphalia `DENW`: 46, Saxony `DESN`: 34,
Baden-Württemberg `DEBW`: 26, Rhineland-Palatinate `DERP`: 22, Saxony-Anhalt
`DEST`: 21, Brandenburg `DEBB`: 15, Hesse `DEHE`: 13, Lower Saxony `DENI`: 10,
Mecklenburg-Vorpommern `DEMV`: 9, Schleswig-Holstein `DESH`: 7, Saarland
`DESL`: 6, and Berlin `DEBE`: 1). Out of 700 stations published by NIWIS, the
remaining 305 groundwater and spring stations are excluded as outside
surface-water river scope, along with derived low-water and drought indicators.

Station identifiers (`station_id`) follow NIWIS's `DESM_<landcode><local_code>`
pattern, such as `DESM_DEXX2790010` or `DESM_DERP2375010200`. All 9
Mecklenburg-Vorpommern identifiers contain a decimal point (for example
`DESM_DEMV04803.5`), which RivRetrieve preserves verbatim.

`de_niwis` complements the other German providers in RivRetrieve
([Germany: PEGELONLINE (`de_pegelonline`)](de_pegelonline.md),
[Germany (Bavaria): LfU GKD Bayern (`de_bayern`)](de_bayern.md),
[Germany (Berlin): SenMVKU (Wasserportal Berlin) (`de_berlin`)](de_berlin.md),
[Germany (Baden-Württemberg): LUBW (UDO 4.0) (`de_bw`)](de_bw.md),
[Germany (North Rhine-Westphalia): LANUK NRW (`de_nrw`)](de_nrw.md),
[Germany (Rhineland-Palatinate): LfU RLP Wasserportal (`de_rlp`)](de_rlp.md), and
[Germany (Schleswig-Holstein): LfU SH Pegel (`de_sh`)](de_sh.md)):

- `de_niwis` provides multi-decade (`1991` to present) daily means across a
  curated nationwide 395-gauge subset spanning federal waterways and 14 German
  *Länder*.
- `de_pegelonline` provides high-resolution sub-daily telemetry (1- to 15-minute
  intervals, plus water temperature) over a rolling ~31-day buffer on WSV
  federal waterways.
- `de_bayern`, `de_berlin`, `de_bw`, `de_nrw`, `de_rlp`, and `de_sh` provide denser
  state-level networks for Bavaria, Berlin, Baden-Württemberg, North
  Rhine-Westphalia (checked bulk discharge and stage archives covering 43 of the
  46 `DENW` NIWIS gauges), Rhineland-Palatinate, and Schleswig-Holstein
  (including sub-daily or water-temperature products where published). Series
  remain separate across providers.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `abfluss` | `P1D` | `mean` | m³/s | m3/s |
| `stage` | `wasserstand` | `P1D` | `mean` | cm | m |

Product identifiers match the NIWIS API route names (`abfluss` and
`wasserstand`). NIWIS publishes daily mean values (*Tagesmittelwerte*) for
discharge and stage; water temperature and sub-daily observations are not
served on this API.

All 395 stations have confirmed `wasserstand` records. For `abfluss`, 390 of
395 stations have confirmed records; the remaining 5 federal gauges
(`DESM_DEXX580300`, `DESM_DEXX581000`, `DESM_DEXX586040`, `DESM_DEXX586290`,
and `DESM_DEXX596030`) carry `availability="unknown"` in the packaged
catalogue. Because unknown availability is retained for discovery,
`rr.find(provider="de_niwis", quantity="discharge")` returns all 395 stations,
and those 5 gauges return `OutcomeStatus.UNRESOLVED` when the API serves an
empty array. A station being listed does not guarantee that it has data for
every requested period.

RivRetrieve converts stage (`wasserstand`) from centimetres to metres (dividing
by 100) and retains `"cm"` in `source_unit`. Every stage series carries
`vertical_reference="gauge_zero"` (height above the station's *Pegelnullpunkt*)
together with the station's verbatim German vertical datum (`hoehensystem`, 16
distinct labels across the catalogue such as `DHHN2016`, `DHHN12`, `NHN`, `NN`,
`DHHN92`, `HN`, `SNN76`, and `GHHN2016`), inspectable offline via
`rr.series(selection)`.

NIWIS encodes missing daily values with the sentinel `-777.0` paired with a
non-null source `flag` (`Fehlwert`, `BfGAdded`, or `BfGUnplausibel`).
RivRetrieve masks `-777.0` sentinel rows out of `result.data` while preserving
genuine negative stage readings (for example `-0.15 m`, raw `-15.0 cm`, at
`DESM_DEBB5873301` with `flag=None`). Every returned daily slot is preserved in
the declared observation annotation schema `de_niwis.daily_observations`:

- `rr.annotations(result, schema="de_niwis.daily_observations")` returns both
  measured days (`measured=True`, `flag=None`) and unmeasured sentinel days
  (`measured=False`, verbatim `flag`).
- `result.to_polars(annotations=True)` joins `flag` onto measured rows in
  `result.data`; use `rr.annotations(...)` to inspect unmeasured sentinel days.

NIWIS FAQ states that daily means are aggregated by the originating federal and
state authorities and transmitted as *teilweise Rohdaten*, mixing validated
historical records and recent provisional readings without a per-row validation
flag. Because no validation selector exists, `variant` stays unset; account for
possible provisional revisions on recent dates.

Inspect available station metadata columns with `rr.metadata_fields("de_niwis")`
and [Fields by provider](../station-metadata.md#fields-by-provider). Key
caveats: `elevation_m` (`hoehePnp`) is gauge-zero altitude (*Pegelnullpunkt*)
above the station's verbatim `hoehensystem` datum instead of ground elevation;
station coordinates (`breite`, `laenge`) carry `crs="unknown"` because NIWIS
does not declare a coordinate reference system; and `bemerkung` (in
`extra=True`) preserves the source string `'0'` verbatim on 16 `DENW` (LANUV
NRW) stations alongside substantive agency remarks.

## Time, time zones and availability

NIWIS daily records begin on **1991-01-01** and typically publish through
yesterday (`T-1`). Pre-1991 dates are omitted by the API without error.

The API returns ISO calendar dates (`YYYY-MM-DD`) without declaring a time zone
or daily aggregation boundary. RivRetrieve therefore sets `time_zone="unknown"`
on all rows, and `rr.to_utc(result)` refuses conversion.

NIWIS caps any single response at **15,000 observations**, sorted newest-first.
RivRetrieve automatically splits wider date spans below that cap so long
retrievals do not truncate silently. Inspect request bounds and pacing with
`rr.policy("de_niwis")` and [Request policies](../request-policies.md).

Empty and partial responses are distinguished as follows:

- An empty JSON array (`[]`), or omitted dates before the first or after the
  last returned row on a lagging station, remains `OutcomeStatus.UNRESOLVED` so
  RivRetrieve never caches it as permanently empty.
- A window containing only `-777.0` sentinel rows returns `OutcomeStatus.EMPTY`
  with its `flag` annotations preserved in `de_niwis.daily_observations`.
- HTTP error responses (such as `400` or `500`) or malformed payloads surface
  as `OutcomeStatus.FAILED` with an error issue and do not poison the local
  cache.

## Terms and citation

NIWIS's [terms of use (`NUTZUNGSBEDINGUNGEN`)](https://niwis-online.de/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN)
state:

> Die bereitgestellten Daten dürfen für private, wissenschaftliche und
> gewerbliche Zwecke genutzt werden, sofern dies nicht gegen geltendes Recht
> verstößt. Eine Weiterverarbeitung oder Veröffentlichung der Daten ist nur
> unter Angabe der Quelle („[Name der Behörde]“) und unter Einhaltung der
> Lizenzbedingungen [möglich].

In English, unofficially: the provided data may be used for private,
scientific, and commercial purposes provided this does not violate applicable
law; further processing or publication requires attributing the originating
authority and complying with its licence conditions.

NIWIS's [data sources and licences page (`DATENQUELLEN_UND_LIZENZEN`)](https://niwis-online.de/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN)
adds:

> Alle in NIWIS dargestellten und herunterladbaren Pegeldaten dürfen unter der
> Beachtung je nach Urheber geltenden Lizenz mit Namensnennung weiterverwendet
> werden.

In English, unofficially: all gauge data displayed and downloadable in NIWIS
may be reused with attribution in accordance with the licence applicable to
each originating authority.

Because each authority sets its own open licence, inspect `lizenz` and
`institution` for your selected gauges with `rr.metadata(selection, extra=True)`.
Across the 395 surface-water gauges, `/api/daten/messstelle` reports:

| `lizenz` in NIWIS metadata | Stations | Jurisdictions (`landcode`) | Key conditions |
|---|---:|---|---|
| `dl-zero-de/2.0` | 150 | `DEXX` (70), `DENW` (46), `DEBB` (15), `DEHE` (13), `DESL` (6) | Public-domain-equivalent open licence (no mandatory attribution) |
| `dl-by-de/2.0` / `dl-de/by-2-0` | 134 | `DETH` (61), `DESN` (34), `DEST` (21), `DENI` (10), `DESH` (7), `DEBE` (1) | Open licence with mandatory source attribution |
| `cc-by/4.0` | 101 | `DEBY` (53), `DEBW` (26), `DERP` (22) | Creative Commons Attribution 4.0 (attribution required) |
| `cc by-sa 3.0` | 10 | `DEMV` (9), `DESM_DEXX581000` (1, joint WSV / StALU Seenplatte) | Creative Commons Attribution-ShareAlike 3.0 (attribution and ShareAlike required) |

Note that on NIWIS's website overview cards (`DATENQUELLEN_UND_LIZENZEN`),
several states (`DEBB`, `DEBE`, `DEHE`, `DENI`, `DENW`, `DESH`, `DESL`, `DESN`,
`DEST`, `DETH`) are labelled `CC BY 2.0` in prose while `/api/daten/messstelle`
and `/api/daten/stammdaten` report `dl-zero-de/2.0`, `dl-by-de/2.0`, or
`dl-de/by-2-0`. Every licence listed on both surfaces is an open licence
permitting reuse and redistribution; keep per-station `institution` attribution
when publishing derived datasets, and note the ShareAlike obligation on the 10
`cc by-sa 3.0` gauges.

NIWIS does not prescribe a single citation string across all 15 authorities.
For traceability, the following is a **suggested citation** (not a publisher
template):

> Bundesanstalt für Gewässerkunde (BfG) / Bund/Länder-Arbeitsgemeinschaft
> Wasser (LAWA), Niedrigwasser-Informationssystem (NIWIS,
> `https://niwis-online.de`), originating authority [institution from
> `rr.metadata(..., extra=True)`]. Daily [abfluss/wasserstand] at station
> [station_id], retrieved via RivRetrieve on [date].

## Sources

Publisher pages checked on 2026-12-21:

- [NIWIS portal](https://niwis-online.de/): nationwide low-water information system operated by BfG on behalf of LAWA.
- [NIWIS public API documentation](https://niwis-online.de/redaktion/seite/215): endpoints, query parameters, and 15,000-row response cap.
- [NIWIS FAQ](https://niwis-online.de/redaktion/seite/227): daily mean aggregation (*Tagesmittelwerte*), mixed validated/provisional status (*teilweise Rohdaten*), and `-777` missing-value sentinel.
- [NIWIS terms of use (`NUTZUNGSBEDINGUNGEN`)](https://niwis-online.de/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN): free public access, reuse, and attribution terms.
- [NIWIS data sources and licences (`DATENQUELLEN_UND_LIZENZEN`)](https://niwis-online.de/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN): participating authorities and licence overview.

The station count describes the packaged catalogue. The examples were retrieved
live on 2026-12-21. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and the [provider research record](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
retain commands, source checks, and limits of these checks.
