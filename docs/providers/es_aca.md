# Spain (Catalonia): Agència Catalana de l'Aigua

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `es_aca` |
| Country | Spain (Catalonia) |
| Published by | Agència Catalana de l'Aigua (ACA), Generalitat de Catalunya |
| Read from | Generalitat de Catalunya Socrata Open Data portal (`analisi.transparenciacatalunya.cat` views `hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`) and ACA OGC WFS (`sig.gencat.cat/ows/AIGUA/wfs` layer `AIGUA:AIGUA_XARXES_CONTROL_AUTO`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 91 `EA*` river gauging stations (310 station-product pairs). Availability depends on station, quantity, and period |
| Station metadata | Station name (`DESC_ESTACION`), plus extra WFS fields `DESC_CUENCA`, `DESC_SUBCUENCA`, `DESC_TERMINO_MUNICIPAL`, `DESC_TIPO_ESTACION`, and `Superfície de conca drenada` (unstated unit). Core `water_body_name`, `elevation_m`, and `drainage_area_km2` are null. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | `analisi.transparenciacatalunya.cat/robots.txt` declares `Crawl-delay: 1`. Inspect with `rr.policy("es_aca")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | Socrata views set `licenseId: "SEE_TERMS_OF_USE"` (no short licence identifier; `result.provenance.license` is `None`). Reuse is governed by Generalitat de Catalunya *Avís legal* and *Llicència oberta d'ús d'informació - Catalunya* (Law 37/2007) with mandatory source attribution, last update date, and no sublicensing |
| Agency documentation | [ACA](https://aca.gencat.cat/ca/inici), [Daily Socrata view (`hprm-xuw7`)](https://analisi.transparenciacatalunya.cat/d/hprm-xuw7), [5-minute Socrata view 1996-2009 (`mmzz-keb8`)](https://analisi.transparenciacatalunya.cat/d/mmzz-keb8), [5-minute Socrata view 2010-2019 (`9evs-b5nk`)](https://analisi.transparenciacatalunya.cat/d/9evs-b5nk), [Dades Obertes Llicències](https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies), [Avís legal](https://web.gencat.cat/ca/avis-legal), [ACA WFS DescribeFeatureType](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |

Retrieve six days of daily mean discharge at station `EA089`,
*Aforament - Qualitat - Fogars de la Selva (Can Simó)* on La Tordera, together
with ACA's validation-level annotation:

```python
import rivretrieve as rr

selection = rr.find(
    provider="es_aca",
    station="EA089",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2018-05-15", end="2018-05-20", cache="bypass")

preview = result.to_polars(annotations=True).select(
    "time", "time_zone", "value", "unit", "nivell_qualitat"
)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit,nivell_qualitat
2018-05-15T00:00:00.000000,unknown,8.846,m3/s,NQ_REV1
2018-05-16T00:00:00.000000,unknown,6.653,m3/s,NQ_REV1
2018-05-17T00:00:00.000000,unknown,5.593,m3/s,NQ_REV1
2018-05-18T00:00:00.000000,unknown,4.876,m3/s,NQ_REV1
2018-05-19T00:00:00.000000,unknown,4.808,m3/s,NQ_REV1
2018-05-20T00:00:00.000000,unknown,4.672,m3/s,NQ_REV1
6
[('info', 'provenance.license_not_established')]
```

The request returned six validated daily mean discharge values (`NQ_REV1`) in
`m3/s` with `time_zone="unknown"` because ACA does not state the UTC offset or
daily aggregation boundary of these records. The informational issue
`provenance.license_not_established` means Socrata sets
`licenseId: "SEE_TERMS_OF_USE"` without a short licence identifier; retrieval
succeeded, and reuse remains subject to Generalitat de Catalunya's attribution
terms (see [Terms and citation](#terms-and-citation)). `cache="bypass"`
queries ACA directly without reading or writing a local cache. This output was
checked live on 2026-12-23. A successful example does not guarantee continuous
coverage across other stations, series, or periods. See [Usage](../usage.md)
for selection, caching, and result handling.

## Who measures, and who publishes

The **Agència Catalana de l'Aigua (ACA)**, part of the Generalitat de
Catalunya, operates the hydrometric network for Catalonia's internal river
basins (*Conques Internes de Catalunya*, including the Muga, Fluvià, Ter,
Tordera, Besòs, Llobregat, Foix, Gaià, and Francolí basins). ACA publishes
river observations on the Generalitat de Catalunya Socrata Open Data portal
(`analisi.transparenciacatalunya.cat`) and station geometry through its OGC
WFS service (`sig.gencat.cat/ows/AIGUA/wfs`). No API key or registration is
required.

`es_aca` covers Catalonia's internal river basins plus three non-overlapping
ACA-operated gauges on the Riu de Siurana (`EA041`, `EA111`, `EA112`, listed
under `L'EBRE` / `Riu de Siurana` in ACA's network). Spain's inter-community
river basins (such as the main Ebro basin managed by MITECO and CEDEX) are
outside ACA's internal network and tracked separately under [`es_cedex`](es_cedex.md).

Station identifiers (`station_id`) use ACA's `EA*` river-gauge codes (for
example `EA089` or composite codes such as `EA066_C4066`). The packaged
catalogue holds **91 river gauging stations** matched one-to-one with ACA WFS
layer `AIGUA:AIGUA_XARXES_CONTROL_AUTO`, with coordinates transformed from
`EPSG:25831` (ETRS89 / UTM zone 31N) to `EPSG:4326`:

- Retains all 20 composite `EA*_*` river-gauge codes verbatim, the 3
  ACA-operated Riu de Siurana gauges (`EA041`, `EA111`, `EA112`), 2
  `Qualitat Superficials` stations that publish river discharge and stage
  (`EA074`, `EA125`), and retired station `EA072a`.
- Excludes reservoir stations (`E01` through `E18`).

## What you can retrieve

RivRetrieve reads three clean ACA Socrata views: `hprm-xuw7` for daily mean
river discharge and stage (`2000-01-01` to present), and the paired historical
5-minute views `mmzz-keb8` (`1996-01-01` to `2009-12-31`) and `9evs-b5nk`
(`2010-01-01` to `2019-12-31`). Across the 91 stations, the catalogue contains
310 station-product pairs: 88 `daily_discharge`, 89 `daily_stage`, 67
`5min_discharge`, and 66 `5min_stage`. A station being listed does not
guarantee that it has observations for every requested period.

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Cabal riu` (`daily_discharge`, `variant=<codi_variable>`, `hprm-xuw7`) | `P1D` | Mean | `m³/s` | `m3/s` |
| `stage` | `Nivell riu` (`daily_stage`, `variant=<codi_variable>`, `hprm-xuw7`) | `P1D` | Mean | `m` | `m` |
| `discharge` | `Cabal riu` (`5min_discharge`, `variant=<codi_variable>`, `mmzz-keb8` + `9evs-b5nk`) | `PT5M` | Unknown | `m³/s` | `m3/s` |
| `stage` | `Nivell riu` (`5min_stage`, `variant=<codi_variable>`, `mmzz-keb8` + `9evs-b5nk`) | `PT5M` | Unknown | `m` | `m` |

RivRetrieve keeps ACA's numeric values unchanged without unit rescaling
(`m³/s` maps to `m3/s` and `m` stays `m`). ACA does not state the aggregation
statistic of the 5-minute feeds or the vertical reference and datum of stage
readings, so those fields remain `Unknown`.

### Series variants and continuous 5-minute identity

ACA identifies individual measurement streams with `codi_variable`. Because
some stations monitor parallel channels or derivations under the same
`station_id` and quantity, RivRetrieve exposes every published `codi_variable`
as a distinct series (`variant=<codi_variable>`) instead of merging them:

- At `EA012` (*Riu Muga*), `daily_stage` separates main-channel stage
  (`4140593`, *Nivell riu Muga*) from the fish-ladder channel (`4140594`).
- At `EA066_C4066` and `EA078_C4078` (*Riu Llobregat*), `daily_discharge`
  separates in-channel river discharge (`4168261`, `4290751`) from combined
  river-plus-canal totals (`4369160`, `4429176`).

Across the `2009-12-31` / `2010-01-01` split between `mmzz-keb8` and
`9evs-b5nk`, continuous `_BDX` 5-minute series share one series identity so
multi-year queries across 2009 and 2010 stitch into a single series per
`codi_variable`.

### Preserved duplicates, negative stages, and raw outliers

RivRetrieve preserves every published finite row verbatim in source order
without deduplicating, filtering, or ranking `nivell_qualitat`:

- `hprm-xuw7` contains occasional exact duplicate rows.
- `9evs-b5nk` contains co-published multi-revision rows at the same timestamp
  with differing values (for example `EA026` on `2018-10-28` publishes both
  `0.181 m` under `NQ_REV1` and `1.810 m` under `NQ_REV0` at `10:45`).
- Raw archives also include negative local stages and extreme outliers. Inspect
  `nivell_qualitat` and apply study-appropriate quality control before
  analysis.

### Excluded upstream views and quantities

- **2020-present 5-minute view (`3yr3-vq6y`):** Excluded from RivRetrieve
  because clean values and 1000x inflated values coexist under identical
  `m³/s` and `m` unit labels across stations, variables, and dates with no
  flag distinguishing them (for example on `2024-05-15`, `EA004` publishes
  clean discharge alongside 1000x inflated stage, while `EA110` switches
  between clean and 1000x inflated values from day to day). Silent rescaling
  is unsafe. Use `daily_discharge` and `daily_stage` (`hprm-xuw7`) for
  post-2019 ACA observations.
- **Other exclusions:** Deprecated view `2bwe-vgpr`, reservoir stations (`E01`
  to `E18`), groundwater and piezometer records, meteorological variables,
  river water temperature (absent from these Socrata views and held in ACA's
  separate analytical quality network in SDIM), and ACA's SDIM portal
  (pre-2000 daily archive) are excluded.

### Station metadata caveats

Inspect available station-metadata columns with `rr.metadata_fields("es_aca")`
and [Fields by provider](../station-metadata.md#fields-by-provider). Neither
Socrata nor ACA WFS publishes a standalone river-name or station-elevation
field, so core `water_body_name` and `elevation_m` are null. Catchment
drainage area (`Superfície de conca drenada`, populated on 90 of 91 stations
and null on retired `EA072a`) stays as an extra column with `source_unit=None`
rather than core `drainage_area_km2` because ACA's WFS leaves
`COD_UNIDAD_MEDIDA` null and no official ACA schema declares `km²`.

## Source annotations

ACA's observation validation level (`nivell_qualitat`) is preserved under the
declared observation annotation schema `es_aca.quality`:

- `NQ_REV1`: Validated data (*dades validades*).
- `NQ_CEDEX`: Manual data validated in hydrological yearbooks (*dades manuals
  procedents de l'anuari d'aforaments*).
- `NQ_MAN`: Manual or direct field measurement (*dades manuals / mesura
  directa*).
- `NQ_REV0`: Unreviewed automatic data (*dades automàtiques sense validar*).
- `null`: Validation level omitted by ACA on that row.

RivRetrieve keeps `nivell_qualitat` verbatim without ranking or dropping rows.
Use `rr.annotations(result)` to inspect attached schemas and
`result.to_polars(annotations=True)` or `result.to_pandas(annotations=True)`
to join `nivell_qualitat` onto observation rows; see
[Usage](../usage.md#source-annotations).

## Time, time zones and availability

- **Time zones and day boundaries:** Both daily and 5-minute observations carry
  `time_zone="unknown"` because ACA does not publish whether timestamps use UTC
  or `Europe/Madrid` local time, nor the daily aggregation cut-off (leaving
  `day_definition` unset in `rr.series(...)`).
- **Clock-jittered 5-minute timestamps:** Some historical 5-minute records
  carry off-grid minute labels (for example `00:01` at `EA101` on `2008-05-15`);
  RivRetrieve preserves published timestamps verbatim without rounding.
- **Archive reach:** Daily records (`hprm-xuw7`) run from `2000-01-01` to the
  present (updated daily). Historical 5-minute records run from `1996-01-01`
  through `2019-12-31` (`mmzz-keb8` and `9evs-b5nk`). 5-minute requests wholly
  before `1996-01-01` or after `2019-12-31` return empty results (`"no_match"`
  on fresh queries, or `"empty"` for previously cached concrete series).
- **Missing observations, empty windows, and failures:** ACA encodes missing
  observations by omitting rows across all three views (zero rows
  carry `valor = null`). If ACA ever returns an unexpected `null`, blank, or
  non-finite `valor`, RivRetrieve fails closed with
  `source.unsupported_structure` instead of emitting a `null` float in
  `result.data` (whereas `nivell_qualitat` annotations may be `null`). Absent
  rows, empty windows (`"no_match"` / `"empty"`), and failed HTTP requests
  remain distinct in `result.issues` and series outcomes.
- **Caching:** `cache="bypass"` (the default) queries ACA directly;
  `cache="reuse"` stores and serves completed windows locally; `cache="refresh"`
  re-downloads cached intervals. See [Usage](../usage.md).

## Terms and citation

Generalitat de Catalunya governs reuse of these datasets through its *Avís
legal* and *Llicència oberta d'ús d'informació - Catalunya* under Spanish Law
37/2007 on public-sector information reuse. Excerpts from the official Catalan
terms:

> Es permet la reutilització de documents i dades d’acord amb la Llei 37/2007,
> de 16 de novembre, sobre reutilització de la informació del sector públic.
> L’autorització comporta la cessió gratuïta i no exclusiva dels drets de
> propietat intel·lectual necessaris per dur a terme activitats de reproducció,
> distribució, comunicació pública o transformació, segons la Llicència oberta
> d’ús d’informació – Catalunya o la llicència CC0 de Creative Commons, sempre
> que no contradiguin la llicència específica d’una obra, que prevaldrà.

> Cal citar la font de la informació de la manera següent: Generalitat de
> Catalunya. Departament de [nom departament]. [organisme autònom, empresa
> pública], llevat dels casos en què hi hagi una llicència específica, on caldrà
> reconèixer-ne l'autoria i la titularitat dels drets d'explotació.
> S’ha d’informar de la darrera data d’actualització de la informació.
> No es pot alterar el contingut de la informació.
> No es pot desnaturalitzar el sentit de la informació.
> No s’autoritza el subllicenciament de les dades.

In English (RivRetrieve summary): free, non-exclusive worldwide reuse,
distribution, and creation of derivative works are permitted, provided you cite
the source, state the last update date of the information, avoid altering the
content or distorting its meaning, and do not sublicense the data. Because the
Socrata view metadata sets `licenseId: "SEE_TERMS_OF_USE"` without a short
licence identifier, `result.provenance.license` is `None` (and
`rr.describe("es_aca")` omits a top-level `license` key), while
`result.provenance.citation` and `rr.describe("es_aca")["citation"]` carry the
verbatim Catalan attribution instruction.

**Suggested citation** (composed by RivRetrieve to follow Generalitat de
Catalunya's attribution format, rather than a verbatim template issued by ACA):

> Generalitat de Catalunya. Departament de Territori, Habitatge i Transició
> Ecològica. Agència Catalana de l'Aigua (ACA). *Cabal i nivell dels rius*
> (Dades Obertes de Catalunya, `analisi.transparenciacatalunya.cat`). Last
> updated [date]; retrieved via RivRetrieve on [date], station [station_id].

## Sources

Official publisher pages and endpoints checked on 2026-12-23:

- [Agència Catalana de l'Aigua (ACA)](https://aca.gencat.cat/ca/inici): agency
  overview and legal footer.
- [Daily river discharge and stage (`hprm-xuw7`)](https://analisi.transparenciacatalunya.cat/d/hprm-xuw7):
  daily Socrata dataset (`2000-01-01` to present).
- [5-minute river discharge and stage 1996-2009 (`mmzz-keb8`)](https://analisi.transparenciacatalunya.cat/d/mmzz-keb8)
  and [2010-2019 (`9evs-b5nk`)](https://analisi.transparenciacatalunya.cat/d/9evs-b5nk):
  historical 5-minute Socrata datasets.
- [ACA OGC WFS DescribeFeatureType (`AIGUA:AIGUA_XARXES_CONTROL_AUTO`)](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO):
  station registry schema and `EPSG:25831` coordinates.
- [Dades Obertes Llicències](https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies)
  and [Avís legal](https://web.gencat.cat/ca/avis-legal): reuse conditions and
  attribution format.

Station (`91`) and station-product (`310`) counts describe the packaged
catalogue snapshot (`2026-12-22`). The opening example was checked live on
2026-12-23 and does not establish continuous coverage across other dates or
stations. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and [provider port record](https://github.com/RivRetrieve/RivRetrieve/issues/542)
retain source checks, verification evidence, and scope limits.
