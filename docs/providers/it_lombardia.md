# Italy (Lombardy): ARPA Lombardia

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_lombardia` |
| Country | Italy (Lombardy) |
| Published by | ARPA Lombardia (Servizio IdroNivoMeteoClima) via Regione Lombardia Open Data |
| Read from | Regione Lombardia Socrata Open Data portal (`www.dati.lombardia.it`: sensor registry `nf78-nj6b`, validated stage views `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, validated discharge views `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`, and rolling live view `647i-nhxk`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 80 active hydrometric stations (230 station-product pairs). Availability depends on station, quantity, and period |
| Station metadata | Station name (`nomestazione`), plus extra fields `provincia` and `quota` (unstated unit and vertical datum). Core `water_body_name`, `elevation_m`, and `drainage_area_km2` are null. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None (optional `IT_LOMBARDIA_APP_TOKEN` Socrata app token) |
| Request policy | `www.dati.lombardia.it/robots.txt` declares `Crawl-delay: 1`, and an optional Socrata app token (`IT_LOMBARDIA_APP_TOKEN`) selects the keyed tier. Inspect with `rr.policy("it_lombardia")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | Dual licensing across views: Creative Commons CC0 1.0 Universal on `nf78-nj6b`, validated stage archives, and live `647i-nhxk`; Italian Open Data License 2.0 (IODL 2.0) requiring attribution to ARPA Lombardia on validated discharge archives (`3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`). Because licences differ across views, `result.provenance.license` and `result.provenance.citation` are `None` |
| Agency documentation | [ARPA Lombardia Meteo e Clima](https://www.arpalombardia.it/temi-ambientali/meteo-e-clima/), [Sensor registry (`nf78-nj6b`)](https://www.dati.lombardia.it/d/nf78-nj6b), [Validated stage from 2021 (`3e8b-w7ay`)](https://www.dati.lombardia.it/d/3e8b-w7ay), [Validated discharge from 2021 (`ujnt-2rtf`)](https://www.dati.lombardia.it/d/ujnt-2rtf), [Live observations (`647i-nhxk`)](https://www.dati.lombardia.it/d/647i-nhxk), [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/legalcode), [IODL 2.0](https://www.dati.gov.it/content/italian-open-data-license-v20) |

Retrieve two days of validated stage and discharge at station `871` (*Olginate S.Maria Lavello* on the Adda River) together with ARPA Lombardia's validation code (`stato`):

```python
import polars as pl
import rivretrieve as rr

stage_sel = rr.find(provider="it_lombardia", station="871", variant="stage_validated")
discharge_sel = rr.find(provider="it_lombardia", station="871", variant="discharge_validated")

stage = rr.fetch(stage_sel, start="2024-01-01", end="2024-01-02", cache="bypass")
discharge = rr.fetch(discharge_sel, start="2024-01-01", end="2024-01-02", cache="bypass")

preview = (
    pl.concat([stage.to_polars(annotations=True), discharge.to_polars(annotations=True)])
    .select("product_id", "time", "time_zone", "value", "unit", "stato")
    .sort("product_id", "time")
    .group_by("product_id", maintain_order=True)
    .head(2)
)
print(preview.write_csv(), end="")

print((stage.data.height, discharge.data.height))
print([(issue.severity, issue.code) for issue in discharge.issues])
```

Output:

```text
product_id,time,time_zone,value,unit,stato
discharge_validated,2024-01-01T00:00:00.000000,+01:00,140.119,m3/s,1
discharge_validated,2024-01-01T00:10:00.000000,+01:00,140.119,m3/s,1
stage_validated,2024-01-01T00:00:00.000000,+01:00,1.82,m,1
stage_validated,2024-01-01T00:10:00.000000,+01:00,1.82,m,1
(288, 288)
[('info', 'provenance.license_not_established'), ('info', 'provenance.citation_not_established')]
```

RivRetrieve converted stage from centimetres (`182 cm`) to metres (`1.82 m`), kept discharge in `m3/s`, and recorded the published fixed CET offset (`+01:00`). The two informational issues reflect that ARPA Lombardia publishes views under both CC0 1.0 and IODL 2.0, so RivRetrieve leaves top-level `license` and `citation` unset (see [Terms and citation](#terms-and-citation)). `cache="bypass"` queries Regione Lombardia Open Data directly without reading or writing a local cache.

To retrieve recent rolling live observations (`647i-nhxk`) for both quantities in one cross-product query, filter by `statistic="mean"` (optionally setting `IT_LOMBARDIA_APP_TOKEN` in your environment for keyed Socrata access):

```python
import rivretrieve as rr

live_sel = rr.find(provider="it_lombardia", station="871", statistic="mean")
live = rr.fetch(live_sel, start="2026-12-29", end="2026-12-29", cache="bypass")

live_preview = (
    live.to_polars(annotations=True)
    .select("product_id", "time", "time_zone", "value", "unit", "stato", "idoperatore")
    .sort("product_id", "time")
    .group_by("product_id", maintain_order=True)
    .head(2)
)
print(live_preview.write_csv(), end="")
print(live.data.height)
```

Output:

```text
product_id,time,time_zone,value,unit,stato,idoperatore
discharge_live,2026-12-29T00:00:00.000000,+01:00,70.389,m3/s,VA,1
discharge_live,2026-12-29T00:10:00.000000,+01:00,70.389,m3/s,VA,1
stage_live,2026-12-29T00:00:00.000000,+01:00,1.21,m,VA,1
stage_live,2026-12-29T00:10:00.000000,+01:00,1.21,m,VA,1
288
```

Both outputs were checked live on 2026-12-31. A successful example does not guarantee continuous coverage across other stations, series, or periods. See [Usage](../usage.md) for selection, caching, and result handling.

## Who measures, and who publishes

**ARPA Lombardia** (*Agenzia Regionale per la Protezione dell'Ambiente della Lombardia*, *Servizio IdroNivoMeteoClima*) operates Lombardy's hydrometric monitoring network and publishes station metadata and observations on the Regione Lombardia Open Data portal (`www.dati.lombardia.it`) using the Socrata SODA 2.1 API. No registration is required for anonymous access.

Station identifiers (`station_id`) use ARPA Lombardia's numeric `idstazione` codes from sensor registry `nf78-nj6b` (for example `871` for *Olginate S.Maria Lavello* and `826` for *Gavardo SP 116*). The packaged catalogue holds **80 active (`storico='N'`) hydrometric stations** in `EPSG:4326`:

- All 80 stations have an active stage sensor (`Livello Idrometrico`), and 35 co-located stations also have an active river discharge sensor (`Portata fiume`).
- The network includes roughly a dozen lake-level stations (such as Lakes Como, Garda, Iseo, and Maggiore) and cross-border Po-basin and lake-outflow gauges operated by ARPA Lombardia. Seven sites lie within roughly 1 km of gauges already published by neighbouring RivRetrieve providers: `891` (*Isola S. Antonio*) near `it_piemonte` `PIE-006087-700`; four Po mainstem stations (`815` *Arena Po Spessa*, `887` *Cremona SP 10*, `849` *Borgoforte SS 12*, `816` *Sermide e Felonica SP 91*) near `it_arpae` Po gauges (`11265`, `11283`, `11269`, `11280`); and two lake-outflow sites (`1079` *Sesto Calende alzaia*, `870` *Como viale Geno*) near `ch_foen` (`8014`, `7969`). Deduplicate across providers when combining regional networks.
- Six retired (`storico='S'`) stage entries with zero retained archive data and ten uncatalogued historical predecessor sensor IDs are excluded.

## What you can retrieve

RivRetrieve exposes four products spanning seven Socrata views: three disjoint decade tables each for validated stage (`xubc-puka` 1998 to 2010, `gsyu-uxt3` 2011 to 2020, `3e8b-w7ay` from 2021) and validated discharge (`3iu8-z7xf` 1998 to 2010, `rdbp-83r6` 2011 to 2020, `ujnt-2rtf` from 2021), plus one rolling live view (`647i-nhxk`) shared by both live products. Queries crossing the `2010-12-31` / `2011-01-01` or `2020-12-31` / `2021-01-01` decade boundaries stitch automatically into one continuous series per `(station_id, product_id)`.

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Portata fiume` (`discharge_validated`) | Unknown | Unknown | `m3/s` | `m3/s` |
| `stage` | `Livello Idrometrico` (`stage_validated`) | Unknown | Unknown | `cm` | `m` |
| `discharge` | `Portata fiume` (`discharge_live`, `idoperatore='1'`) | Unknown | Mean | `m3/s` | `m3/s` |
| `stage` | `Livello Idrometrico` (`stage_live`, `idoperatore='1'`) | Unknown | Mean | `cm` | `m` |

### Coverage, cadence, and rolling live retention

- **Selecting validated vs. live series:** Filtering by `quantity="discharge"` or `quantity="stage"` without `variant` or `statistic` selects both the validated archive product and the live product for matching stations. Pass `variant="discharge_validated"` or `variant="stage_validated"` for validated archives, or `variant="discharge_live"`, `variant="stage_live"`, or `statistic="mean"` for the rolling live feed.
- **Catalogue availability breakdown:** Across the 230 station-product pairs in the catalogue, 219 are confirmed `available` (72 `stage_validated`, 80 `stage_live`, 35 `discharge_validated`, 32 `discharge_live`) and 11 have `unknown` availability (8 `stage_validated` and 3 `discharge_live` pairs where no rows were observed in the catalogue snapshot, such as newly commissioned or inactive sensors). A station being listed does not guarantee data for every requested period.
- **Variable sub-daily cadence:** Sampling intervals vary by station and era (typically 30 minutes in earlier decades and 10 or 5 minutes in recent years), so product-level `frequency` is `Unknown` in the catalogue.
- **Validated archive reach and archive-to-live gap:** Validated stage and discharge archives extend back to `1998-01-01` on long-running stations (for example `826` *Gavardo SP 116*). Queries entirely before `1998-01-01` return empty results cleanly. ARPA Lombardia updates the `2021+` validated archive views (`3e8b-w7ay`, `ujnt-2rtf`) on a semiannual validation cycle: as of `2026-12-30`, validated stage (`3e8b-w7ay`) ended on `2025-01-01` and validated discharge (`ujnt-2rtf`) ended on `2026-01-01`, while the rolling live view (`647i-nhxk`) began on `2026-05-31`. That leaves an upstream gap between the latest validated archive date and the start of the rolling live window until ARPA Lombardia publishes its next validated release.
- **Rolling live window (`647i-nhxk`):** Although ARPA Lombardia's portal description refers to the current month (*nel mese in corso*), `647i-nhxk` has empirically retained roughly seven months of rolling data (for example `2026-05-31` through `2026-12-31` as of `2026-12-31`). Older dates on live products return empty results cleanly; use `stage_validated` and `discharge_validated` for historical periods.
- **Operator filter on live feeds:** `647i-nhxk` publishes multiple operator aggregations (`idoperatore`). RivRetrieve filters to `idoperatore='1'` (interval mean), so `stage_live` and `discharge_live` declare `statistic="mean"`. Validated archive views omit `idoperatore` and do not state an aggregation statistic, so `statistic` remains `Unknown`.

## Station metadata

Inspect all station-metadata columns with `rr.metadata_fields("it_lombardia")` or in [Fields by provider](../station-metadata.md#fields-by-provider). Key hydrological caveats for `it_lombardia`:

- **No river name or drainage area:** `nf78-nj6b` omits watercourse names and catchment areas, so core `water_body_name` and `drainage_area_km2` are always null.
- **Uncalibrated `quota` field:** Every station includes numeric `quota` (values 10 to 2300), kept as an extra column (`rr.metadata(selection, extra=True)`) because ARPA Lombardia does not declare its unit or vertical datum in Socrata metadata. Core `elevation_m` therefore remains null.
- **Withheld sensor-level `note` remarks:** Three stage sensors carry free-text predecessor-sensor continuation or gauge-zero remarks in `nf78-nj6b` (absent on co-located discharge rows) that are excluded from station-level metadata: sensor `3092` (station `1364`, *Orio Litta v.Francigena*), sensor `22029` (station `886`, *Vigevano SS494*), and sensor `3062` (station `1363`, *Golasecca Miorina misuratore*). Check the registry directly if your study depends on historical gauge-zero shifts or sensor continuations at those sites.

## Observation annotations, quality codes, and sentinels

RivRetrieve attaches source quality metadata through two observation-level annotation schemas (`result.to_polars(annotations=True)` for measured rows, or `rr.annotations(result, schema=...)` for full slot tables including unmeasured rows):

- **Validated observations (`it_lombardia.validated_observation`):** Exposes ARPA Lombardia's numeric `stato` quality code (such as `"1"` recorded good quality, `"2"` processed or reconstructed, `"82"` linearly interpolated, and `"7"` dry riverbed). RivRetrieve retains `stato="7"` values verbatim as measured readings. Unmeasured quality codes (for example `"160"`, `"201"`, `"255"`) are omitted from `result.data` and preserved as `measured=False` slots in `rr.annotations(result, schema="it_lombardia.validated_observation")`.
- **Live observations (`it_lombardia.live_observation`):** Exposes `stato` and `idoperatore`. Rows with measured status codes (`VA`, `VV`, `NI`) are kept in `result.data`, while rows with unmeasured status codes (`NA`, `NV`, `NC`, `ND`) are omitted from `result.data` and preserved as `measured=False` slots in `rr.annotations(result, schema="it_lombardia.live_observation")`.
- **Missing-value sentinels (`-999` and `-9999`):** On both live products, `-9999` is treated as an unmeasured sentinel. For `-999`, `stage_live` preserves `-999 cm` (`-9.99 m`) when `stato` is a measured code (`VA`, `VV`, `NI`) because local stage gauges can record negative values, whereas `discharge_live` treats `-999` as an unmeasured sentinel.

## Time and units

- **Fixed CET (`+01:00`) year-round:** ARPA Lombardia publishes observation timestamps in solar time (UTC+1, `+01:00`) throughout the year with no daylight saving time shift. RivRetrieve records `time_zone="+01:00"` on all rows.
- **Units and stage datum:** RivRetrieve converts stage from centimetres (`cm`) to metres (`m`) and keeps discharge in cubic metres per second (`m3/s`). ARPA Lombardia references stage readings to each station's local hydrometric zero (`vertical_reference="gauge_zero"`), while omitting a geodetic vertical datum or gauge-zero elevation (`vertical_datum` stays unset).

## Access and request policy

`it_lombardia` works without credentials. `www.dati.lombardia.it/robots.txt` declares `Crawl-delay: 1`, and Socrata applies unpublished shared per-IP throttling (`HTTP 429`) to anonymous clients.

If you register a free Regione Lombardia / Socrata application token, set `IT_LOMBARDIA_APP_TOKEN` in your environment (or local `.env` file). RivRetrieve sends it in the `X-App-Token` header to `https://www.dati.lombardia.it` and activates the keyed request-policy tier while continuing to respect `Crawl-delay: 1`. Inspect active policy tiers offline with `rr.policy("it_lombardia")` and see [Request policies](../request-policies.md) for override rules.

## Terms and citation

ARPA Lombardia publishes `it_lombardia`'s Socrata views under two distinct open licences:

- **Creative Commons CC0 1.0 Universal (`CC0 1.0`):** Sensor registry `nf78-nj6b`, validated stage archives (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`), and the rolling live view (`647i-nhxk`).
- **Italian Open Data License 2.0 (`IODL 2.0`):** Validated discharge archives (`3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`), which permit reuse and redistribution provided you attribute the source (**ARPA Lombardia**) and indicate any modifications.

Because these licences differ by dataset, `result.provenance.license` and `result.provenance.citation` remain `None`, and `rr.fetch` emits informational `provenance.license_not_established` and `provenance.citation_not_established` notices. Review the publisher's [CC0 1.0 legal code](https://creativecommons.org/publicdomain/zero/1.0/legalcode) and [IODL 2.0 terms](https://www.dati.gov.it/content/italian-open-data-license-v20) before redistributing data.

### Suggested citation

The following attribution is composed by RivRetrieve as a suggested citation (not publisher-mandated wording):

> ARPA Lombardia (Servizio IdroNivoMeteoClima). Hydrometric station registry and observations (*Stazioni Idro Nivo Meteorologiche*, validated stage and discharge archives, and live hydrometric observations), published via Regione Lombardia Open Data (`https://www.dati.lombardia.it/`). Accessed through RivRetrieve on YYYY-MM-DD.

## Sources

- Catalogue snapshot version: `2026-12-30` (built from Regione Lombardia Socrata Open Data registry `nf78-nj6b` and observation view inventories).
- Live examples verified on `2026-12-31` against `https://www.dati.lombardia.it/`.
- Port tracking issue: [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305).
