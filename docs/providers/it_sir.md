# Italy (Tuscany): Regione Toscana SIR

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_sir` |
| Country | Italy (Tuscany) |
| Published by | Settore Idrologico e Geologico Regionale (SIR), Regione Toscana |
| Read from | Official SIR historical archive (`www.sir.toscana.it/archivio/download.php`, `www.sir.toscana.it/open_layers/ajax_stations.php`) and GeoServer OGC WFS (`geo.sir.toscana.it/geoserver/geo/ows`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 223 river stations (218 with selectable archive series across 370 station-series pairs, plus 5 with empty archives). Availability depends on station, quantity, and period |
| Station metadata | Station name, water body (`fiume`), elevation (`quota`, m above sea level; preserves agency-published `0.0` values verbatim on 61 stations), drainage area (`sup_kmq`, km² for 157 of 223 stations), plus `zero_idrometrico` (m, 172 of 223 stations), `comune`, `provincia`, and `zona` in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("it_sir")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by SIR | Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0); mandatory attribution (`Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0.`) |
| Agency documentation | [SIR Consistenza Rete](https://www.sir.toscana.it/consistenza-rete), [SIR Criteri di validazione](https://www.sir.toscana.it/criteri-validazione), [SIR Strati GIS](https://www.sir.toscana.it/strati-gis), [SIR Licenze](https://www.sir.toscana.it/licenze), [OpenToscana Zone Allerta CFR](https://dati.toscana.it/dataset/zone-allerta-395) |

Retrieve the validated 2024 daily mean discharge record at station `TOS01004005`,
Carrara on the Carrione:

```python
import rivretrieve as rr

selection = rr.find(
    provider="it_sir",
    station="TOS01004005",
    quantity="discharge",
)

result = rr.fetch(selection, start="2024-01-01", end="2024-12-31", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
quality = rr.annotations(result, schema="it_sir.quality")
print(quality.group_by("tipo_dato").len().sort("tipo_dato").rows())
```

Output:

```text
time,time_zone,value,unit
2024-01-01T00:00:00.000000,unknown,0.547,m3/s
2024-01-02T00:00:00.000000,unknown,0.521,m3/s
2024-01-03T00:00:00.000000,unknown,0.798,m3/s
366
()
[('V', 366)]
```

The request returns 366 validated daily mean discharges in `m3/s` across leap year
2024, with `time_zone="unknown"` because SIR does not state a time zone or river-day
boundary for daily hydrometric records (see
[Time, vertical reference, and availability limits](#time-vertical-reference-and-availability-limits)).
The empty tuple `()` in `result.issues` indicates no transport, parsing, or coverage
issues, and `rr.annotations(result, schema="it_sir.quality")` confirms that all 366
days carry SIR's validated flag (`'V'`). Attribution and share-alike terms apply
whenever using SIR data; see [Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, contacts SIR directly
without reading or writing a local cache. Passing `cache="reuse"` stores downloaded
intervals locally and serves cached spans offline without re-checking SIR; because
recent months are published as pre-validated (`P`) and later revised to validated
(`V`), pass `cache="refresh"` (or `cache="bypass"`) when checking for updated flags
or values. This output was checked against a live call on 2026-12-22. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

The **Settore Idrologico e Geologico Regionale (SIR)** of **Regione Toscana**
operates Tuscany's regional hydrometric monitoring network and publishes both
contemporary telemetry archives and historical records transferred from the former
*Servizio Idrografico e Mareografico Nazionale (SIMN)* Pisa office.

No API key or registration is required. RivRetrieve filters the packaged catalogue
offline and downloads daily archive CSV files on demand from `www.sir.toscana.it`.
Inspect stations, available series, station metadata, and effective request settings
offline:

```python
station = rr.find(provider="it_sir", station="TOS01004005")
series_table = rr.series(station)
station_info = rr.metadata(station)
request_policy = rr.policy("it_sir")
```

The packaged `it_sir` catalogue contains **223 SIR-managed river stations**
(`REG-TOS` and `SIM-PI`, comprising 194 *Automatiche SIR* stations and 29
*Tradizionali* stations) keyed by SIR's `TOS...` station code:

- **218 stations with selectable archive series** across **370 station-series
  pairs** (`119` daily mean discharge, `203` daily mean stage, and `48` historical
  daily stage).
- **5 stations with empty archive descriptors** retained as station identities in
  the packaged catalogue with no selectable archive series in this snapshot (not
  returned by `rr.find` or `rr.metadata`).
- **Excluded stations and products:** Partner-managed stations (`41`), stations
  without historical archives (`28`), coastal, marine, harbour, lagoon, lake, and
  karst-cave gauges (`12` with historical archives plus `4` Orbetello Lagoon gauges
  in GeoServer WFS), and the form- and CAPTCHA-gated 15-minute stage export
  (`idro_l_15`) are excluded.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `idro_p` (`Portata [mc/s]`, `119` stations) | `P1D` | Mean | `mc/s` | `m3/s` |
| `stage` | `idro_l` (`Livello [m]`, `203` stations) | `P1D` | Mean | `m` | `m` |
| `stage` | `idro_h12` (`Livello [m]`, `48` stations) | `P1D` | Unknown | `m` | `m` |

RivRetrieve converts discharge from SIR's `mc/s` unit code to `m3/s` and retains
stage in `m`. `it_sir` sets no `variant` selector (`variant` is `null` across all
three series). On the 41 stations that publish both daily stage archives (`idro_l`
and `idro_h12`), `rr.find(provider="it_sir", quantity="stage", statistic="mean")`
selects `idro_l` only; to isolate `idro_h12`, inspect `published_id` in
`rr.series(selection)` and pass the corresponding `series_id` to
`rr.pick(..., series_id=...)`.

SIR's archive endpoint serves one whole-record CSV file per station and series,
which RivRetrieve clips to your requested `start` and `end` calendar dates. A
station being listed does not guarantee continuous coverage across every requested
period; multi-year gaps are common across discontinuous station histories (for
example, `TOS01004005` `idro_p` has records in 2006 and resumes in 2022).

## Source annotations

SIR emits a per-row `Tipo Dato` quality and status code in every archive CSV.
RivRetrieve preserves these codes verbatim in the `it_sir.quality` observation
annotation schema, inspectable via `rr.annotations(result, schema="it_sir.quality")`
or projected onto observations with `result.to_polars(annotations=True)`.

Documented `tipo_dato` codes (from SIR's CSV legends and
[validation criteria](https://www.sir.toscana.it/criteri-validazione)):

- `N`: *dato non validato* (unvalidated)
- `R`: *dato ricostruito* (reconstructed)
- `I`: *dato incerto* (uncertain)
- `@`: *dato mancante* (missing)
- `V`: *dato validato* (validated)
- `P`: *dato prevalidato soggetto ad eventuali modifiche* (pre-validated, subject to
  later revision)

Legacy undocumented codes observed in historical transcriptions (such as `A` on
empty rows) are preserved verbatim without interpretation or ranking, and blank
flags on measured rows map to `null`.

Rows flagged `@` (*dato mancante*) are excluded from measured `result.data`, even
when a numeric value appears in the raw CSV, and are preserved as unmeasured slots
(`measured=False`, `tipo_dato="@"`) in
`rr.annotations(result, schema="it_sir.quality")`. Rows with empty value cells are
likewise retained only as unmeasured slots rather than numeric values.

## Time, vertical reference, and availability limits

- **Time zone and day boundary:** Daily timestamps are labelled at `00:00:00` with
  `time_zone="unknown"` because SIR's validation guide specifies a `00:00` to
  `24:00` day boundary only for groundwater stations, omitting the river-day
  boundary and time zone for hydrometric series. `rr.to_utc(result)` refuses
  `it_sir` results rather than inventing a time zone.
- **Historical daily stage (`idro_h12`) statistic:** `idro_h12` (*Osservazioni
  idrometriche giornaliere - Sez. B, Tab. 1*, digitized from *Annali Idrologici*)
  does not state whether daily values are noon readings or daily means. Its
  statistic and temporal support remain `Unknown`, so it does not match
  `statistic="mean"` filters.
- **Stage vertical reference:** Both `idro_l` and `idro_h12` are referenced to
  local staff-gauge zero (`vertical_reference="gauge_zero"`). Passing `extra=True`
  to `rr.metadata(...)` exposes `zero_idrometrico` (metres) for 172 of the 223
  packaged stations published in GeoServer WFS `geo:cf_idrometri` (`null` on 46 of
  the 218 selectable stations and on the 5 empty-archive stations). SIR states no
  vertical datum beyond generic `slm` (above sea level).
- **Publication lag and provisional tail:** Recent automatic records typically
  carry a 2 to 3 month publication lag and pre-validated (`P`) flags subject to
  revision. Requests extending beyond the latest published date leave the post-tail
  span unresolved, and header-only empty CSV files remain unresolved rather than
  being cached as permanently empty.
- **Station metadata caveats:** Inspect exact field definitions offline with
  `rr.metadata_fields("it_sir")` or in
  [Fields by provider](../station-metadata.md#fields-by-provider).
  - Coordinates combine GeoServer WFS `geo:cf_idrometri` (reprojected from
    `EPSG:3003` to `EPSG:4326` for 176 stations) and `ajax_stations.php`
    (`EPSG:4326` for 47 stations). Three traditional stations carrying exact
    `(43.0, 11.0)` placeholder coordinates (`TOS10004750`, `TOS10005700`,
    `TOS10005710`) are masked to `null` with `crs="unknown"`.
  - Elevation (`elevation_m`, from `quota`) preserves agency-published values
    verbatim, including `0.0` on 61 stations (including inland stations where
    `0.0` is an agency missing-elevation sentinel) and genuine negative
    coastal-plain elevations (such as `-0.23 m` at `TOS02004369`, Bocca di
    Serchio). SIR states no vertical datum beyond generic `slm`.
  - Drainage area (`drainage_area_km2`, from `sup_kmq` in GeoServer WFS
    `geo:cf_bacini_sottesi_2022`) covers 157 of 223 stations; `TOS01004731` (Ponte
    di Scandicci) stays `null` because the upstream WFS layer misspells its station
    code as `TO001004731`.

## Terms and citation

Regione Toscana SIR releases its hydrological data under
**Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)**
([sir.toscana.it/licenze](https://www.sir.toscana.it/licenze),
[creativecommons.org/licenses/by-sa/4.0/deed.it](https://creativecommons.org/licenses/by-sa/4.0/deed.it)).
You may copy, redistribute, and adapt the data for any purpose, provided that you
give appropriate credit, link to the licence, indicate any modifications made, and
distribute adapted material under the same CC BY-SA 4.0 licence.

Both `rr.describe("it_sir")` and `result.provenance` expose SIR's verbatim licence
and attribution wording:

> Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0.

**Suggested citation** (for traceability in publications, distinct from SIR's
verbatim attribution example above):

> Settore Idrologico e Geologico Regionale (SIR), Regione Toscana. *Archivio storico idrologico* (`https://www.sir.toscana.it/`). Data licensed under CC BY-SA 4.0 (`https://creativecommons.org/licenses/by-sa/4.0/deed.it`). Retrieved via RivRetrieve on [date], station [station_id], series [idro_p/idro_l/idro_h12].

## Sources

Official SIR pages and services checked on 2026-12-22:

- [SIR Consistenza Rete](https://www.sir.toscana.it/consistenza-rete) and archive
  endpoints (`https://www.sir.toscana.it/open_layers/ajax_stations.php`,
  `https://www.sir.toscana.it/archivio/download.php`): station registry (`quota`
  and WGS84 fallback coordinates) and daily historical CSV archives.
- [SIR Criteri di validazione](https://www.sir.toscana.it/criteri-validazione):
  validation workflow and `Tipo Dato` quality-flag definitions.
- [SIR Strati GIS](https://www.sir.toscana.it/strati-gis) and GeoServer OGC WFS
  (`https://geo.sir.toscana.it/geoserver/geo/ows`): `geo:cf_idrometri` (coordinates,
  `zero_idrometrico`, `zona`) and `geo:cf_bacini_sottesi_2022` (`sup_kmq`).
- [SIR Licenze](https://www.sir.toscana.it/licenze) and
  [CC BY-SA 4.0 deed](https://creativecommons.org/licenses/by-sa/4.0/deed.it):
  open-data licensing and attribution requirements.
- [OpenToscana Zone Allerta CFR](https://dati.toscana.it/dataset/zone-allerta-395):
  regional alert-zone (`zona`) reference dataset.

Station counts (`223` catalogue stations, `218` with selectable series) describe
the packaged catalogue snapshot (`2026-12-21`). The live example was checked on
`2026-12-22`. A successful example retrieval does not guarantee continuous coverage
across other stations, dates, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs and verification commands.
