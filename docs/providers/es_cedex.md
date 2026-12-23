# Spain: MITECO and CEDEX Anuario de Aforos

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `es_cedex` |
| Country | Spain |
| Published by | Ministerio para la Transición Ecológica y el Reto Demográfico (MITECO) and Centro de Estudios Hidrográficos (CEH) del CEDEX |
| Quantities | Historical daily mean discharge and daily mean stage |
| Stations in the catalogue | 1,508 (1,479 with selectable daily series). Availability depends on period |
| Station metadata | Station name, water-body name, drainage area, and elevation (plus extra attributes). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (bulk per-basin CSV archive; `ceh.cedex.es` uses legacy static-RSA TLS handled automatically). Inspect with `rr.policy("es_cedex")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Access | Explicit 10-basin CEDEX archive download, then local retrieval |
| Terms | Free reuse with mandatory attribution to MITECO under Ley 37/2007 (RISP); no SPDX licence identifier; informative/provisional data disclaimers and CEH-CEDEX site-wide *Aviso Legal* apply. See [Terms and citation](#terms-and-citation) |
| Agency documentation | [CEDEX Anuario de Aforos](https://ceh.cedex.es/anuarioaforos/default.asp), [MITECO Sistema de Información del Anuario de Aforos](https://www.miteco.gob.es/es/agua/temas/evaluacion-de-los-recursos-hidricos/sistema-informacion-anuario-aforos.html) |

First prepare the national archive. This transfers and compiles all twenty
per-basin CSV files across the ten published hydrographic demarcations. Allow
time and disk space for that operation; see
[Downloading the archive](#downloading-the-archive).

```python
import rivretrieve as rr

rr.download("es_cedex")
```

Then retrieve one week of published daily mean discharge and daily mean stage
at station `9002`, Castejón on the Ebro:

```python
selection = rr.find(
    provider="es_cedex",
    station="9002",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(
    selection, start="2021-10-01", end="2021-10-07", cache="bypass"
)

preview = (
    result.data.sort("unit", "time")
    .group_by("unit", maintain_order=True)
    .head(2)
    .select("time", "time_zone", "value", "unit")
)
print(preview.write_csv(float_precision=2), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2021-10-01T00:00:00.000000,unknown,1.49,m
2021-10-02T00:00:00.000000,unknown,1.49,m
2021-10-01T00:00:00.000000,unknown,36.00,m3/s
2021-10-02T00:00:00.000000,unknown,36.00,m3/s
14
[('info', 'provenance.license_not_established')]
```

The request returned 14 rows for 1 to 7 October 2021 (both endpoint dates
included): seven daily mean stage values in metres (`m`) and seven daily mean
discharge values in cubic metres per second (`m3/s`). The preview shows the
first two rows for each unit rounded to two decimal places. RivRetrieve sets
`time_zone="unknown"` because the archive publishes calendar dates without a
time zone or uniform daily clock boundary.

No warning or error issues occurred. The single informational issue reports
that MITECO does not assign an SPDX licence identifier
(`result.provenance.license` is `None`). `result.provenance.citation` is
populated verbatim with MITECO's mandatory attribution line. Follow the
conditions in [Terms and citation](#terms-and-citation).

For this bulk provider, `cache="bypass"` reads the compiled local store. This
example was verified against the retained 2026-12-20 snapshot of the 2021-2022
*Anuario de Aforos*. A successful example at one station and week does not
establish continuous records at that gauge or national coverage. Run the
snippets in order in the same Python session, and see [Usage](../usage.md) for
general selection and result handling.

## Who measures, and who publishes

Spain's *Ministerio para la Transición Ecológica y el Reto Demográfico*
(MITECO) and the *Centro de Estudios Hidrográficos* (CEH) of CEDEX compile and
publish the national *Anuario de Aforos*
([`ceh.cedex.es/anuarioaforos/`](https://ceh.cedex.es/anuarioaforos/default.asp)).
The archive aggregates river gauging records from nine inter-community basin
authorities (*Confederaciones Hidrográficas*: Cantábrico, Duero, Ebro,
Guadalquivir, Guadiana, Júcar, Miño-Sil, Segura, and Tajo) plus Galicia Costa
(*Augas de Galicia*).

`es_cedex` reads the river gauging station tables (`estaf.csv`) and daily
discharge and stage tables (`afliq.csv`) for those ten demarcations. Several
Spanish regional networks and other CEDEX tables fall outside this scope:

- **Excluded regional basins:** Catalonia internal basins (*Agència Catalana de
  l'Aigua*, tracked separately for `es_aca`), Andalusia internal Mediterranean
  and Atlantic basins, Basque internal basins, the Balearic Islands, and the
  Canary Islands are absent from the CEDEX *Anuario de Aforos* demarcation
  downloads.
- **Excluded products:** Real-time SAIH telemetry, reservoir and canal tables
  (`afres`, `afcan`), and monthly or annual summary tables are excluded.

CEDEX publishes the *Anuario de Aforos* by hydrological-year edition (October
through September, such as `2021-2022`) without a formal release timestamp or
fixed publication schedule.

## Downloading the archive

`rr.download("es_cedex")` discovers the active *Anuario de Aforos* edition from
`demarcaciones.asp`, downloads all 20 per-basin CSV files (ten `estaf.csv` and
ten `afliq.csv`) over HTTPS with no credentials, and compiles them into one
local observation store. `ceh.cedex.es` negotiates a legacy TLSv1.2 static-RSA
cipher (`AES256-GCM-SHA384`); RivRetrieve configures host-scoped TLS
compatibility automatically for that host. During December 2026 checks,
`ceh.cedex.es` also returned upstream DNSSEC validation failures (`SERVFAIL`)
on some validating DNS resolvers. On networks using affected resolvers,
`rr.download("es_cedex")` can fail with a DNS resolution error until CEDEX
resolves its DNSSEC configuration. RivRetrieve never starts this
download during `rr.fetch`. Without a compiled store, retrieval returns an
empty result with a `bulk.store_missing` warning and an instruction to run
`download`.

In the verified 2021-2022 edition snapshot (checked 2026-12-20), the 20 raw
CSV files totalled about 460.7 MB across 17,481,590 daily lines. The compiled
local store occupied about 153.5 MB (34,963,180 daily rows across discharge
and stage), peak temporary disk usage during compilation reached about 1.1 GB,
and compilation took three to four minutes on the verification machine.
RivRetrieve checks for at least 2.5 GB of free working space before preparing
and compiling the store. Size and duration vary with edition, network, and
hardware.

Choose a cache location with `RIVRETRIEVE_CACHE_DIR` before preparing the
archive; see [cache configuration](../usage.md#cache-and-bulk-downloads).
After preparation, inspect the local store without downloading it again:

```python
status = rr.cache_status("es_cedex")

print(status.presence.value)
print(status.source_vintage)
```

Output for the verified copy:

```text
present
None
```

`status.source_vintage` remains `None` because CEDEX publishes an annual
hydrological-year edition label (such as `"2021-2022"`) rather than a release
date. RivRetrieve does not substitute HTTP headers, download dates, or the
latest observation date for an unestablished source vintage; the verbatim
edition label is exposed through series annotations instead (see below).

The same compiled copy serves later requests for all stations and periods.
Both `cache="bypass"` and `cache="reuse"` read it locally. `cache="refresh"`
is refused: run `rr.download("es_cedex")` explicitly to replace the local
store with a fresh download. Retrieval does not check for newer editions. A
successful download replaces the store atomically, while a failed download or
malformed CSV preserves any existing committed store.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `caudal` in `afliq.csv` | Daily | Mean | m³/s | m³/s |
| `stage` | `altura` in `afliq.csv` | Daily | Mean | m | m |

Both products use SI units natively (`m3/s` for discharge and `m` for stage)
and require no unit conversion. CEDEX's table schema (*Descripción_Tablas_Mto*)
defines both fields as daily means (*Caudal medio diario* and *Altura media
diaria*), so filtering with `frequency="P1D"` and `statistic="mean"` selects
both discharge and stage.

A station being listed in the catalogue does not guarantee data for every
quantity or requested period. In the verified 2021-2022 snapshot, the packaged
catalogue retains 1,508 river station identities (953 in service and 555
historical): 1,479 have at least one selectable daily series (1,428 discharge,
1,404 stage; 1,353 both, 51 stage-only, and 75 discharge-only), while 29
listed stations have no daily rows in `afliq.csv`. Records in that snapshot
span from `1912-01-01` through `2022-09-30` (the close of hydrological year
2021-2022). Start and end dates vary widely across stations. Treat these
counts and dates as observations from the verified snapshot rather than
permanent availability guarantees.

Station coordinates in the packaged catalogue are projected from CEDEX's
ETRS89 UTM Zone 30 coordinates (`xetrs89`, `yetrs89`, `EPSG:25830`) to
`EPSG:4326`, avoiding upstream coordinate errors in the source `longwgs84`
and `latwgs84` columns. Packaged station metadata exposes `lugar` as station
name, `corriente` as water-body name, `suprest` as station drainage area in
square kilometres (`km²`), and `alti` as station elevation in metres (`m`,
vertical datum unknown; source `0.0 m` values, such as station `1299`, are
preserved verbatim without interpreting them as missing or coastal). Passing `extra=True` to `rr.metadata` additionally exposes `gr_cuenca`,
`munombre`, `prov_nombre`, `serv`, `cod_saih`, `suprcnc` (`km²`), `altimax`
(`m`), `comentario`, and `observ1`. Inspect field definitions offline with
`rr.metadata_fields("es_cedex")`, or see [Station metadata](../station-metadata.md)
and [Fields by provider](../station-metadata.md#fields-by-provider).

## Time, values, and series annotations

Daily observations carry naive dates at midnight
(`YYYY-MM-DDT00:00:00.000000`) with `time_zone="unknown"`. Read `time` and
`time_zone` together. CEDEX documentation does not establish a provider-wide
time zone, timestamp anchor, or daily accumulation boundary, and `rr.to_utc`
refuses to convert these timestamps. In addition, 31 stations in the verified
snapshot explicitly carry `OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)`
in `comentario`, confirming mixed daily accumulation windows across the
network. Stage (`altura`) has no documented vertical reference or datum.

Keep four value states distinct when reading retrieved series:

- **Zero measurements:** Exact `0.0` discharge and stage rows are genuine
  measurements (dry or ephemeral channels and zero-gauge readings), preserved
  as numeric `0.0`.
- **Negative stage:** Negative `altura` values (down to `-10.0 m` in the
  verified snapshot) are legitimate below-zero-gauge readings, preserved
  verbatim. Discharge has no negative values in the verified snapshot.
- **Published blanks:** When a daily `afliq.csv` row exists for a station and
  date but leaves either `altura` or `caudal` empty (or both empty),
  RivRetrieve preserves the row with `value = None` (`null` in `result.data`)
  and records `value_state = "published_blank"` in optional `receipts=True`
  Parquet store excerpts.
- **Absent dates:** Calendar dates with no row in `afliq.csv` emit no row in
  `result.data`. RivRetrieve never fills missing calendar dates.

CEDEX publishes station-level revision and day-definition remarks in
`estaf.csv` (`observ1` and `comentario`) together with the hydrological-year
edition label. RivRetrieve exposes these fields as series-level annotations
under schema `es_cedex.series`. Inspect them alongside retrieved series with
`rr.series(result, annotations=True)` (continuing from the Castejón example
above):

```python
series_notes = (
    rr.series(result, annotations=True)
    .sort("quantity")
    .select("quantity", "unit", "anuario_edition", "observ1", "comentario")
)
print(series_notes.write_csv(), end="")
```

Output:

```text
quantity,unit,anuario_edition,observ1,comentario
discharge,m3/s,2021-2022,DATOS MODIFICADOS DE 1996-97 A 2006-07 (ANUARIO 15-16),
stage,m,2021-2022,DATOS MODIFICADOS DE 1996-97 A 2006-07 (ANUARIO 15-16),
```

Calling `rr.annotations(result)` lists these three `scope="series"` fields
(`anuario_edition`, `observ1`, and `comentario`), and
`rr.annotations(result, schema="es_cedex.series")` returns the series
annotation table directly. Daily `afliq.csv` rows carry no per-day quality or
approval flag, so observation-scope annotations are absent
(`result.to_polars(annotations=True)` adds no observation columns) and
RivRetrieve makes no quality judgements. Optional `receipts=True` returns
Parquet store excerpts (`store_excerpt`) retaining raw `afliq.fecha`,
`afliq.altura`, and `afliq.caudal` text columns; see
[receipts](../usage.md#receipts-optional).

## Terms and citation

MITECO's [IDE Anuario de Aforos download page](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html)
states the reuse and attribution clause for the dataset:

> Esta información se puede usar de modo libre y gratuito siempre que se
> mencione al Ministerio para la Transición Ecológica y el Reto Demográfico
> como autor y propietario de la información de la siguiente manera:
> Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico».

Unofficial English translation: this information may be used freely and at no
cost provided that the Ministry for the Ecological Transition and the
Demographic Challenge is credited as author and owner of the information as
follows: `Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`.

Check these conditions and caveats before reusing or redistributing data:

- **Mandatory attribution:** Every use must credit MITECO with the verbatim
  attribution line `Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`,
  which RivRetrieve populates in `result.provenance.citation` and
  `rr.describe("es_cedex")["citation"]`.
- **No SPDX licence identifier:** MITECO authorizes free reuse under Spain's
  public-sector reuse framework (Ley 37/2007 RISP, linked from MITECO's
  [Aviso Legal](https://www.miteco.gob.es/es/atencion-al-ciudadano/aviso-legal.html))
  without naming a standard SPDX licence identifier. RivRetrieve therefore
  leaves `result.provenance.license` as `None` (emitting the informational
  issue `provenance.license_not_established`). RivRetrieve's MIT licence
  covers RivRetrieve's software only, never MITECO or CEDEX data or packaged
  station metadata.
- **Informative and provisional data disclaimers:** MITECO and CEDEX portal
  pages note that published values are for informational purposes only
  (*"datos sólamente informativos"*) and that individual series or years may
  remain provisional or subject to revision (frequently noted per station in
  `observ1`). CEH-CEDEX's site-wide
  [Aviso Legal](https://ceh.cedex.es/web/aviso_legal.htm) also carries general
  website restrictions; review both MITECO's dataset terms and CEH-CEDEX's
  notices before third-party redistribution.

**Suggested citation** (composed by RivRetrieve for traceability alongside
MITECO's mandatory attribution line):

> Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico».
> Centro de Estudios Hidrográficos del CEDEX, *Anuario de Aforos* (edition
> `<anuario_edition>`, e.g., `2021-2022`), station `<station_id>`, retrieved
> via `https://ceh.cedex.es/anuarioaforos/demarcaciones.asp` on `<date>`.

## Sources

Publisher pages and documents checked for the `es_cedex` port on 2026-12-20
and 2026-12-21:

- [CEDEX Anuario de Aforos portal](https://ceh.cedex.es/anuarioaforos/default.asp) and [per-basin CSV downloads (`demarcaciones.asp`)](https://ceh.cedex.es/anuarioaforos/demarcaciones.asp): ten-demarcation `estaf.csv` and `afliq.csv` archives.
- [MITECO Sistema de Información del Anuario de Aforos](https://www.miteco.gob.es/es/agua/temas/evaluacion-de-los-recursos-hidricos/sistema-informacion-anuario-aforos.html) and [MITECO IDE Anuario de Aforos](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html): scope, reuse conditions, and mandatory attribution.
- [MITECO Aviso Legal](https://www.miteco.gob.es/es/atencion-al-ciudadano/aviso-legal.html) and [CEH-CEDEX Aviso Legal](https://ceh.cedex.es/web/aviso_legal.htm): legal notices and reuse terms.
- CEDEX *Descripción_Tablas_Mto.pdf* and *AnuarioMemoria_2021_2022.pdf*: daily mean field definitions (`caudal`, `altura`) and ETRS89 UTM30 coordinate reference documentation.

The station counts and worked examples describe the verified 2026-12-20
snapshot of edition `2021-2022`. The worked example checks one station and
one week rather than continuous history or national coverage. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the source recordings, ten-basin witness checks, ten-basin E-STREAMS
comparison, and verification limits.
