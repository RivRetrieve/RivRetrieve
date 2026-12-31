# Italy (Umbria): Regione Umbria Servizio Idrografico

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_umbria` |
| Country | Italy (Umbria) |
| Published by | Regione Umbria, Servizio Idrografico |
| Quantities | Historical daily river discharge (`AVGDAY`, `MINDAY`, `MAXDAY`) and daily river stage (`AVGDAY`, `MINDAY`, `MAXDAY`) |
| Stations in the catalogue | 52 (43 discharge and stage; 9 stage only). Availability depends on period |
| Station metadata | Station name in core; `COMUNE`, `PROVINCIA`, and `LOCALITA` in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (bulk regional CKAN archive download). Inspect with `rr.policy("it_umbria")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Access | Explicit regional CKAN archive download, then local retrieval |
| Terms | Creative Commons Attribution 4.0 International (`CC-BY 4.0`); attribution required. See [Terms and citation](#terms-and-citation) |
| Agency documentation | [Regione Umbria Open Data (`dati.regione.umbria.it`)](https://dati.regione.umbria.it/), [Servizio Idrografico](https://servizioidrografico.regione.umbria.it/) |

First prepare the local archive. This resolves both historical daily ZIP files
through Regione Umbria's CKAN portal and compiles them into a local observation
store; see [Downloading the archive](#downloading-the-archive).

```python
import rivretrieve as rr

rr.download("it_umbria")
```

Then retrieve one week of published `AVGDAY` daily discharge and stage at
station `354500`, Cannara:

```python
selection = rr.find(provider="it_umbria", station="354500")
series = rr.series(selection)
avgday_ids = series.filter(series["published_id"].str.ends_with(":AVGDAY"))[
    "series_id"
].to_list()
selection = rr.pick(selection, series_id=avgday_ids)

result = rr.fetch(
    selection, start="2024-01-01", end="2024-01-07", cache="bypass"
)

preview = (
    result.data.sort("unit", "time")
    .group_by("unit", maintain_order=True)
    .head(2)
    .select("time", "time_zone", "value", "unit")
)
print(preview.write_csv(float_precision=2), end="")

print(result.data.height)
print(result.issues)
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,unknown,0.53,m
2024-01-02T00:00:00.000000,unknown,0.52,m
2024-01-01T00:00:00.000000,unknown,6.84,m3/s
2024-01-02T00:00:00.000000,unknown,6.47,m3/s
14
()
```

The request returned 14 rows for 1 to 7 January 2024 (both endpoint dates
included): seven daily `AVGDAY` stage values in metres (`m`) and seven daily
`AVGDAY` discharge values in cubic metres per second (`m3/s`). The preview
shows the first two rows for each unit rounded to two decimal places.
RivRetrieve sets `time_zone="unknown"` because the publisher gives calendar
dates without a time zone or daily clock boundary.

The empty tuple `()` in `result.issues` indicates no transport, parsing, or
licensing issues. Both `result.provenance.license` (`CC-BY 4.0`) and
`result.provenance.citation` are populated verbatim from Regione Umbria's legal
notice; follow the conditions in [Terms and citation](#terms-and-citation).

For this bulk provider, `cache="bypass"` reads the compiled local store. This
output was checked live against `dati.regione.umbria.it` on 2026-12-31. A
successful example at one station and week does not guarantee continuous
records at that gauge or regional coverage. Run the snippets in order in the
same Python session, and see [Usage](../usage.md) for general selection and
result handling.

## Who measures, and who publishes

Regione Umbria's *Servizio Idrografico* operates Umbria's regional hydrometric
network ([`servizioidrografico.regione.umbria.it`](https://servizioidrografico.regione.umbria.it/))
and publishes open daily archives through Regione Umbria's CKAN portal
([`dati.regione.umbria.it`](https://dati.regione.umbria.it/)).

No API key or registration is required. Inspect stations, series, metadata, and
request settings offline without downloading observations:

```python
station = rr.find(provider="it_umbria", station="354500")
series_table = rr.series(station)
station_info = rr.metadata(station, extra=True)
request_policy = rr.policy("it_umbria")
```

The packaged `it_umbria` catalogue contains **52 flowing-water river stations**
keyed by Regione Umbria's numeric `ID_STAZIONE` identifier (43 stations with
both discharge and stage, and 9 stage-only stations, across 285 station-series
pairs). Several non-river or empty entries published on the portal fall outside
this scope:

- **Excluded non-river gauges (5):** Lake Trasimeno level gauges (`74200`
  Polvese 1, `75000` S.Savino, `485300` Monte del Lago), artificial canal
  station `151800` (Canale Medio Nera), and flood-detention basin station
  `407200` (Cassa Molino di Bagni).
- **Excluded registry-only hydrometric stations (5):** Stations listed in
  `Elenco Stazioni` with zero rows in either historical daily ZIP (`27000`,
  `77400`, `152000`, `152200`, `407300`).
- **Excluded feeds:** The separate rolling current-year CSVs (`anno_corrente`)
  and earlier pre-1990 *Annali Idrologici* records (`annali.regione.umbria.it`)
  are outside this port.

## Downloading the archive

`rr.download("it_umbria")` queries Regione Umbria's two CKAN `package_show`
endpoints (`servizio-idrografico-dati-idrometro-portata-storico` and
`servizio-idrografico-dati-idrometro-livello-storico`), downloads both
historical daily ZIP archives over HTTPS with no credentials, and compiles them
into a single local observation store. RivRetrieve never starts this download
during `rr.fetch`. Without a compiled store, retrieval returns an empty result
with a `bulk.store_missing` warning and an instruction to run `download`.

In the verified 2026-12-30 snapshot, the two compressed ZIP downloads totalled
about 7.6 MB (3.5 MB discharge and 4.1 MB stage), compiled into a 23.4 MB local
store (3,157,362 daily rows across 285 series), and completed in roughly 30
seconds. RivRetrieve checks for at least 500 MB of free working space before
preparing and compiling the store.

Choose a cache location with `RIVRETRIEVE_CACHE_DIR` before preparing the
archive; see [cache configuration](../usage.md#cache-and-bulk-downloads). After
preparation, inspect the local store offline:

```python
status = rr.cache_status("it_umbria")

print(status.presence.value)
print(status.source_vintage)
```

Output for the verified copy:

```text
present
None
```

`status.source_vintage` remains `None` because the publisher refreshes both
historical ZIP archives in place (typically weekly on Mondays) without assigning
an immutable release date or version identifier. Both `cache="bypass"` and
`cache="reuse"` read the compiled local store offline. `cache="refresh"` is
refused: run `rr.download("it_umbria")` explicitly to replace the local store
with a fresh download. A successful download replaces the store atomically,
while a failed download or malformed archive preserves any existing committed
store.

In the verified 2026-12-30 snapshot, non-null daily observations span from
`1990-10-12` to `2026-10-01` for discharge and from `1985-01-01` to
`2026-12-01` for stage, with trailing `"NA"` (`null`) rows extending through
`2026-12-12`. Start and end dates vary by station. Keep two historical-scope
limits in mind:

- **Early-January rollover lag:** Because `it_umbria` compiles the historical
  `storico` ZIP archives rather than merging `anno_corrente`, there can be a
  brief early-January gap while Regione Umbria folds the just-finished year
  into `storico`.
- **Pre-1990 records in *Annali Idrologici*:** Earlier historical daily
  discharge extending back to 1925 to 1929 on some gauges (for example `45300`
  Ponte Nuovo di Torgiano, `354200` Ponte Felcino, and `77200` S.Lucia) is
  published separately on `annali.regione.umbria.it` without an explicit
  open-data redistribution licence and falls outside this CC-BY 4.0 port.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `portata_storico:AVGDAY` | Daily | Unknown | `mc/s` | `m3/s` |
| `discharge` | `portata_storico:MINDAY` | Daily | Min | `mc/s` | `m3/s` |
| `discharge` | `portata_storico:MAXDAY` | Daily | Max | `mc/s` | `m3/s` |
| `stage` | `livello_storico:AVGDAY` | Daily | Unknown | `m` | `m` |
| `stage` | `livello_storico:MINDAY` | Daily | Min | `m` | `m` |
| `stage` | `livello_storico:MAXDAY` | Daily | Max | `m` | `m` |

RivRetrieve converts discharge from Regione Umbria's `mc/s` unit code to `m3/s`
(factor 1.0) and retains stage in `m`. `it_umbria` sets no `variant` selector
(`variant` is `null` across all six series).

### `AVGDAY` daily midrange caveat

Despite the column name `AVGDAY`, Regione Umbria's published `AVGDAY` values
equal `(MINDAY + MAXDAY) / 2` (the daily midrange) on 99.93% of non-flat
discharge days and 97.01% of non-flat stage days rather than a true 24-hour
arithmetic mean. RivRetrieve therefore exposes `AVGDAY` with an unknown
statistic so that `rr.find(provider="it_umbria", statistic="mean")` returns no
series and never mixes daily midrange values into true daily-mean analyses.

- To retrieve daily minima or maxima, filter directly with `statistic="min"` or
  `statistic="max"`.
- To retrieve `AVGDAY`, omit `statistic` or inspect `published_id` in
  `rr.series(selection)` and isolate `:AVGDAY` with `rr.pick(..., series_id=...)`
  as shown in the Cannara example above.

### Station metadata

Station coordinates in the packaged catalogue are native `EPSG:4326` (WGS84)
degrees. Core `rr.metadata(selection)` populates `station_name`;
`water_body_name`, `elevation_m`, `elevation_datum`, and `drainage_area_km2`
are `null` because Regione Umbria's open-data station files do not publish
those attributes. Passing `extra=True` adds `COMUNE`, `PROVINCIA`, and
`LOCALITA`:

- `COMUNE` is populated for all 52 stations directly from the daily archives
  (avoiding HTML-entity encoding defects in `Elenco Stazioni`).
- Station `913200` (Terria di Contra) is absent from `Elenco Stazioni`, so its
  `PROVINCIA` and `LOCALITA` are `null`. Station `913300` (Scheggino) leaves
  `LOCALITA` `null`.

Inspect field definitions offline with `rr.metadata_fields("it_umbria")`, or see
[Station metadata](../station-metadata.md) and
[Fields by provider](../station-metadata.md#fields-by-provider).

## Time, vertical reference, values, and annotations

Daily observations carry naive dates at midnight (`YYYY-MM-DDT00:00:00.000000`)
with `time_zone="unknown"`. Read `time` and `time_zone` together. Regione
Umbria's CKAN metadata do not state a time zone, day boundary, or timestamp
anchor, so `rr.to_utc(result)` refuses `it_umbria` results rather than
inventing a time zone. Stage has no published vertical reference or datum.

Keep three value states distinct when reading retrieved series:

- **Measured values and raw extremes:** Finite numeric values are preserved
  verbatim without filtering or clipping, including raw negative discharge
  values (down to `-0.395 m3/s` in `AVGDAY` and `-0.51 m3/s` in `MINDAY` in
  the verified snapshot) and negative or spike stage readings (`-291.8 m` to
  `+2621.44 m` in the verified snapshot).
- **Published nulls (`"NA"`):** Rows that appear in the source CSV with literal
  `"NA"` values (including trailing dates such as `2026-10-02` to `2026-12-12`
  on stations whose last numeric measurement is earlier) are preserved as rows
  with `value = None` (`null` in `result.data`).
- **Absent dates:** Calendar dates with no row in the archive emit no row in
  `result.data`. RivRetrieve never fills missing calendar dates.

Regione Umbria's historical daily CSVs carry no per-day quality flags or
series-level revision notes, so `rr.annotations(result)` is empty and
`result.to_polars(annotations=True)` adds no extra columns. Optional
`receipts=True` returns Parquet store excerpts retaining raw source fields; see
[receipts](../usage.md#receipts-optional).

## Terms and citation

Regione Umbria publishes these datasets under **Creative Commons Attribution
4.0 International (`CC-BY 4.0`)**
([Note legali](https://dati.regione.umbria.it/notelegali/),
[CC-BY 4.0 Italian legal code](https://creativecommons.org/licenses/by/4.0/legalcode.it)).
You may copy, distribute, and reuse the data for any purpose, provided you cite
the source and, where possible, include the URL of the original web page.

Both `rr.describe("it_umbria")` and `result.provenance` expose Regione Umbria's
licence identifier (`CC-BY 4.0`) and verbatim Italian attribution instruction:

> Questo significa che, ove non diversamente specificato, i contenuti di questo
> sito sono liberamente distribuibili e riutilizzabili, a patto che sia sempre
> citata la fonte e – ove possibile – riportato l’indirizzo web della pagina
> originale.

Unofficial English translation: unless otherwise specified, the contents of this
site may be freely distributed and reused, provided the source is always cited
and, where possible, the web address of the original page is included.

**Suggested citation** (composed by RivRetrieve for traceability alongside
Regione Umbria's attribution instruction above):

> Regione Umbria, Servizio Idrografico. *Servizio idrografico - dati idrometro
> portata storico* / *livello storico* (`https://dati.regione.umbria.it/`).
> Data licensed under CC-BY 4.0
> (`https://creativecommons.org/licenses/by/4.0/legalcode.it`). Retrieved via
> RivRetrieve on `<date>`, station `<station_id>`.

## Sources

Official Regione Umbria pages and CKAN datasets checked on 2026-12-30:

- [Regione Umbria Open Data (`dati.regione.umbria.it`)](https://dati.regione.umbria.it/)
  and CKAN datasets
  [`servizio-idrografico-dati-idrometro-portata-storico`](https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-portata-storico)
  and
  [`servizio-idrografico-dati-idrometro-livello-storico`](https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-livello-storico):
  historical daily discharge and stage ZIP archives.
- [Regione Umbria Note legali](https://dati.regione.umbria.it/notelegali/):
  CC-BY 4.0 open-data licence and attribution wording.
- [Regione Umbria Servizio Idrografico](https://servizioidrografico.regione.umbria.it/):
  regional hydrometric network overview.

Station counts (`52` river stations, `285` series) and archive sizes describe
the verified `2026-12-30` snapshot, and the Cannara worked example was checked
live on `2026-12-31`. One worked example checks a single station and week
rather than continuous history or regional coverage. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs, full-archive checks, and 12-gauge EStreams
comparison.
