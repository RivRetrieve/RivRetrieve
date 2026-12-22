# Argentina: SSRH (SNIH)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `ar_snih` |
| Country | Argentina |
| Published by | *Subsecretaría de Recursos Hídricos de la Nación* (SsRH; named *Secretaría de Infraestructura y Política Hídrica*, SIPH, in `Terminos.aspx`), operating the *Sistema Nacional de Información Hídrica* (SNIH) with contributing federal and regional networks |
| Read from | Official SNIH portal ASP.NET JSON `POST` WebMethods (`snih.hidricosargentina.gob.ar`) |
| Quantities | Discharge, stage, temperature |
| Stations in the catalogue | 778 hydrometric stations (585 active, 193 inactive historical). Availability depends on station, quantity, series and period |
| Station metadata | Station name, water-body name, drainage area (`km²`), elevation (`m`, vertical datum unset), plus curated SNIH hierarchy, location, and operational fields via `rr.metadata(..., extra=True)`. Inspect field definitions with `rr.metadata_fields("ar_snih")`; see [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("ar_snih")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Terms stated by SNIH | Custom permissive open-data terms ([`Terminos.aspx`](https://snih.hidricosargentina.gob.ar/Terminos.aspx), Sections 4 and 7); commercial use, derivatives, and redistribution permitted; mandatory attribution to SIPH and contributing networks, plus last-update date |
| Agency documentation | [SNIH portal](https://snih.hidricosargentina.gob.ar/), [Data query filter](https://snih.hidricosargentina.gob.ar/Filtros.aspx), [Terms and conditions](https://snih.hidricosargentina.gob.ar/Terminos.aspx), [Hydrometeorological publications](https://snih.hidricosargentina.gob.ar/Publicaciones.aspx) |

Retrieve four days of daily mean discharge at station `10604`, Aguas Blancas on
the *Río Bermejo*:

```python
import rivretrieve as rr

selection = rr.find(
    provider="ar_snih",
    station="10604",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2023-01-01", end="2023-01-04", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").sort("time")
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2023-01-01T03:00:00.000000,+00:00,33.40038,m3/s
2023-01-02T03:00:00.000000,+00:00,44.3416138,m3/s
2023-01-03T03:00:00.000000,+00:00,36.97638,m3/s
2023-01-04T03:00:00.000000,+00:00,32.46037,m3/s
4
[('info', 'provenance.license_not_established')]
```

The request returned four published daily means in m³/s. Since September 2008
(outside pre-2009 Daylight Saving Time), Argentine local midnight (`UTC-03:00`)
is labelled `03:00:00` UTC (`time_zone="+00:00"`); see
[Time, vertical reference, and availability limits](#time-vertical-reference-and-availability-limits)
for earlier historical label hours and DST shifts.

The informational issue `provenance.license_not_established` means the packaged
provider catalogue leaves `license` unset (`None`) because SNIH publishes custom
reuse terms in `Terminos.aspx` rather than a standard SPDX licence identifier;
it does not indicate a retrieval failure or mean attribution is optional. See
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, requests SNIH directly
without reading or writing a local cache. Passing `cache="reuse"` stores
retrieved observations locally so repeated queries reuse already-covered dates.
This output was checked live on 2026-12-18. Source records can be updated or
revised over time. See [Usage](../usage.md) for selection options and working
with returned data.

## Who measures, and who publishes

Argentina's Undersecretariat of Water Resources (*Subsecretaría de Recursos
Hídricos de la Nación*, SsRH; named *Secretaría de Infraestructura y Política
Hídrica*, SIPH, in `Terminos.aspx` and 2017–2019 publications) publishes
Argentina's national hydrometric archive through the
[SNIH portal](https://snih.hidricosargentina.gob.ar/). Portal and field
operations for the national network are contracted to EVARSA, and 20 mainstem
hydrometers are maintained by *Dirección Nacional de Vías Navegables* (per SNIH's
*Anuario Hidrológico* methodology documentation).

No API key, account, or session cookie is required. RivRetrieve searches the
packaged offline station catalogue and then issues stateless HTTPS `POST`
requests to SNIH's `MuestraDatos.aspx` JSON WebMethods. Station identifiers are
positive integer SNIH `Codigo` values stored as strings (such as `"10604"` or
`"13050"`). Across all non-stub rows, `Codigo // 10000` equals the contributing
network code (`Red`).

The packaged catalogue retains all `778` distinct stations with coordinates and
at least one in-scope parameter association (`585` active and `193` inactive
historical stations), spanning eight contributing networks:

| Network code (`Red`) | Contributing network | Stations |
|---:|---|---:|
| `1` | *Red Hidrológica Nacional* (RHN) | 712 |
| `27` | CIRHBAS | 21 |
| `6` | INA | 13 |
| `21` | COREBE | 10 |
| `26` | CIRHNOP | 9 |
| `24` | COMIP | 7 |
| `16` | IBERA | 5 |
| `28` | RMET | 1 |

- Two synthetic `Red=99` (`redATUEL`) stub duplicate rows (on `13050` and
  `13339`), seven coordinate-less orphan associations for code `1`, and stations
  carrying only meteorological, snow, groundwater, evaporation-pan, or
  water-quality parameters are excluded.
- Argentina's separate operational INA Alerta5 feed is provided independently by
  [`ar_ina`](ar_ina.md). Where the same physical river location appears in both
  catalogues (including 43 of SNIH's 344 daily-discharge gauges within 1 km of
  `ar_ina` daily-discharge gauges), RivRetrieve retains both independently.

## What you can retrieve

SNIH publishes two distinct observation routes that RivRetrieve keeps separate
and never merges:

- **Historical database (`LeerDatosHistoricos`, *Base de Datos Histórica*):**
  Eight products across stage, discharge, and water temperature. Matching the
  SNIH portal, RivRetrieve passes `validados=true` for networks in SNIH's
  `redesValidadas` (`1`, `21`, `22`) and `validados=false` for other networks
  (such as `Red=6` INA and `Red=24` COMIP), preserving each row's verbatim
  `Validado` flag in the observation annotation table.
- **Raw telemetry (`LeerUltimosRegistros`, *Últimos Registros*):** Unvalidated
  recent stage readings for telemetric stations (`Transmision="T"`), exposed
  strictly as `stage_telemetry_raw` (`variant="1_telemetry_raw"`).

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `stage` | `1` (`H`, historical) / `1_historical` | Irregular / sub-daily | Instantaneous | m | m |
| `stage` | `1` (`H`, raw telemetry) / `1_telemetry_raw` | Irregular / sub-daily | Instantaneous | m | m |
| `discharge` | `101` (`QMD`) / `101` | `P1D` | Mean | `m3/seg` | `m3/s` |
| `discharge` | `102` (`QMM`) / `102` | `P1M` | Mean | `m3/seg` | `m3/s` |
| `discharge` | `103` (`QMaxInst`) / `103` | `P1D` | Max | `m3/seg` | `m3/s` |
| `discharge` | `104` (`QMinInst`) / `104` | `P1D` | Min | `m3/seg` | `m3/s` |
| `discharge` | `105` (`QMDmax`) / `105` | Annual (hydrological year) | Max | `m3/s` | `m3/s` |
| `discharge` | `106` (`QMDmin`) / `106` | Annual (hydrological year) | Min | `m3/s` | `m3/s` |
| `temperature` | `206` (`Temp. Agua`) / `206` | Irregular / grab samples | Instantaneous | `ºC` | `degC` |

- **Hydrological-year extrema (`105`, `106`):** `QMDmax` and `QMDmin` are the
  annual maximum and minimum of daily mean discharge (`101`) over each station's
  hydrological year, stamped on the first day of the station's `MesHidrologico`
  month (available in the `ar_snih.series` annotation table; for example, month
  `9` at `10604` Aguas Blancas and month `7` at `11403` and `12001`). Because
  hydrological-year start months vary by station, `frequency` remains unset
  (`None` / unknown) in `rr.find(...)`; select these series with `variant="105"`
  or `variant="106"` (or omit `frequency`) rather than filtering by
  `frequency="P1Y"`.
- **Sparse water temperature (`206`):** *Temp. Agua* consists of irregular grab
  samples (`frequency=None`), typically a few readings per year.
- **Excluded routes and codes:** Single-snapshot `LeerDatosActuales`, unlisted
  code `100`, manual field gaugings (`Aforos`, `LeerAforosEstacion`), ONS Brasil
  `Info/Series*.xlsx` workbooks, and non-river parameters (groundwater,
  evaporation pan, air/soil temperature, meteorology, snow, and water quality)
  are excluded.

## Source annotations

RivRetrieve preserves SNIH's qualifier, validation, and network metadata as
declared source annotations without modifying `result.data`:

- **Observation annotations (`ar_snih.historical`, historical route only):**
  Access via `result.to_polars(annotations=True)` or
  `rr.annotations(result, schema="ar_snih.historical")`:
  - `calificador` (`String`): Trimmed SNIH `Calificador` code verbatim (`""`
    when blank). SNIH's portal script maps `>`, `<`, `&` (`VNC`), `@` (`ND`),
    `)` (`LDND`), `%` (`SD`), `(` (`NC`), `D` (`Dudoso`), `T` (`Desbordado`),
    `A` (`Acumulado`), `C` (`Congelado`), and `S` (`Río Seco`). Missing-value
    sentinels (`< -998.999`, per SNIH's `NoDataMin`) and nulls are omitted from
    `result.data` with an informational `source.gap_marker` issue; when a
    sentinel carries a non-blank `calificador`, it is retained as an unmeasured
    slot (`measured=False`).
  - `validado` (`Boolean`): Verbatim SNIH `Validado` boolean (`True` for
    validated records, `False` for unvalidated records).
- **Series annotations (`ar_snih.series`):** Access via
  `rr.series(result, annotations=True)`:
  - `red_id` (`Int64`): Numeric SNIH network identifier (`Red`).
  - `red_name` (`String`): Official Spanish network name from
    `leerListaRedes`, retained to support attribution to contributing networks.
  - `validation_tier` (`String`): `"historical"` or `"raw_telemetry"`.
  - `mes_hidrologico` (`Int64`): Starting month (`1`–`12`, or `-1` if unset) of
    the station's hydrological year.

## Time, vertical reference, and availability limits

- **UTC timestamps, historical label hours, and DST:** SNIH encodes timestamps
  as ASP.NET `/Date(<epoch_ms>)/` UTC instants (`time_zone="+00:00"`,
  `clipping_axis=SOURCE_TIMESTAMP`). Across decades, daily `QMD` timestamps
  carry mixed local label hours (`12:00Z` in 1905/1930/1970, `15:00Z` in
  2000–2008, and `03:00Z` post-2008 on long-running stations such as `13050`)
  and shift by 1 hour across pre-2009 Argentina Daylight Saving Time
  transitions (`03:00Z` ↔ `02:00Z`, or `15:00Z` ↔ `14:00Z`) identically across
  regions (central Buenos Aires serialization). Because of these shifts,
  `day_definition`, `label_time`, and aggregate `timestamp_anchor` remain unset
  (`not_established`).
- **Vertical reference, station elevation datum, and metadata caveats:** Stage
  (`H`) is measured relative to each station's local gauge zero
  (`vertical_reference="gauge_zero"`); negative stage readings (for example
  `-0.04 m` at `13050` in July 2021) are physically valid and preserved. Station
  `Cota` (`elevation_m`, `m`) is documented as `ALTITUD (msnm)` on SNIH station
  sheets, but `SistemaCota` uses unlabelled numeric codes, so `elevation_datum`
  stays unset. `CeroEscala` (gauge-zero height) and `SistemaCota` are withheld.
  RivRetrieve preserves SNIH station metadata values verbatim without filtering:
  `Area` includes `-999` (274 stations), `0` (97 stations), and upstream outlier
  `10,200,000 km²` (station `12622`, Puesto Jerez on the *Río Pilcomayo*);
  `Cota` includes `-999` (107 stations), `-99` (station `13413`), and `0` (39
  stations); `Rio` includes literal `"NA"` on two stations (`12627`, `282338`);
  `Alta` includes `1901-01-01` on two stations (`12095`, `13402`); and `Baja`
  uses `2200-12-31` as SNIH's open/active sentinel (585 active, 193 inactive).
  Operational extra columns (`Tipo`, `Transmision`, `Baja`) reflect the
  2026-12-18 listing snapshot and are informational only. Inspect all exposed
  columns and definitions offline with `rr.metadata_fields("ar_snih")`.
- **Horizontal CRS:** SNIH stores `Latitud` and `Longitud` as positive numbers
  and negates them in `Script/Mapa.js`. RivRetrieve exposes `EPSG:4326`
  southern/western hemisphere decimal degrees (corroborated against `ar_ina`,
  median difference `0.000 m` across 457 matched gauges within `50 m`).
- **Historical lag and catalogue availability:** `LeerDatosHistoricos` lags real
  time by roughly 4 to 12 months (records can reach back to 1905 on long-running
  stations such as `13050`). Catalogue `availability="available"` reflects
  SNIH's `LeerListaAsociaciones` snapshot and does not guarantee non-empty
  observations for every station or window (for example, the six `Tipo='N'` snow
  stations and some `COMIP`/`IBERA`/`RMET` stations returned zero observations
  in checked windows). Empty responses for windows extending past retrieval time
  are recorded as `unresolved` rather than permanently empty so future dates are
  not cached as empty. Published `Desde`/`Hasta` dates are omitted because
  SNIH's portal script notes they can clip valid records.
- **Request policy:** SNIH publishes no numeric rate limit. Inspect or adjust
  RivRetrieve's operating recommendation with `rr.policy("ar_snih")`; see
  [Policies by provider](../request-policies.md#policies-by-provider).

## Terms and citation

Observations and station metadata are retrieved from
`https://snih.hidricosargentina.gob.ar/` under SNIH's
[*Términos y condiciones de uso*](https://snih.hidricosargentina.gob.ar/Terminos.aspx)
(Sections 4 and 7). Packaged metadata leaves `license` unset (`None`) and
carries SNIH's verbatim Spanish attribution clause as `citation`; both verbatim
statements and their archive bindings are recorded in `rr.provenance("ar_snih")`.

Under Sections 4 and 7, reuse (including commercial use, derivative works, and
unrestricted redistribution) is permitted provided that users:

1. **Recognise, cite, and/or link** to SIPH (SsRH) and any contributing network
   (recorded per series in `ar_snih.series.red_name`) as the source.
2. **Preserve the original meaning** of the datasets without distortion.
3. **State the date of the last update** (*fecha de la última actualización*)
   and preserve source, update-date, and reuse-condition metadata.

RivRetrieve normalises unit labels `m3/seg` → `m3/s` and `ºC` → `degC` without
rescaling numeric values, negates positive-stored `Latitud`/`Longitud` to
`EPSG:4326`, and omits observation gap sentinels (`< -998.999`) from
`result.data` while preserving station metadata values (`Area`, `Cota`, `Rio`)
verbatim.

Suggested citation:

> Hydrometric data from Argentina's *Sistema Nacional de Información Hídrica*
> (SNIH, https://snih.hidricosargentina.gob.ar/), *Subsecretaría de Recursos
> Hídricos de la Nación* (SsRH / formerly SIPH) and contributing networks,
> accessed via RivRetrieve on YYYY-MM-DD under SNIH *Términos y condiciones de
> uso* (`Terminos.aspx`, Sections 4 and 7).

## Sources

Publisher portal, client scripts, methodology documents, and terms checked on
2026-12-18:

- [SNIH portal (`snih.hidricosargentina.gob.ar`)](https://snih.hidricosargentina.gob.ar/):
  metadata WebMethods (`Filtros.aspx/LeerEstaciones`, `leerListaRedes`,
  `leerListaSistemas`, `leerListaCuencas`,
  `MuestraDatos.aspx/LeerListaAsociaciones`, `LeerCodigosMedicion`), observation
  WebMethods (`LeerDatosHistoricos`, `LeerUltimosRegistros`), and
  [terms (`Terminos.aspx`)](https://snih.hidricosargentina.gob.ar/Terminos.aspx).
- Portal scripts (`Script/Mapa.js`, `Script/Filtros.js`,
  `Script/MuestraDatos.js`) defining coordinate sign negation, excluded
  `redATUEL = 99` stub network, `NoDataMin = -998.999`, `redesValidadas`, and
  `Calificador` labels.
- Official *Publicaciones Hidrometeorológicas* methodology PDFs
  (`Met_Est_Hid.pdf`, `Met_An_Hid.pdf`) and station sheets (`QMM_3050.pdf`,
  `QMM_0604.pdf`) confirming `Area` (`km²`) and `Cota` (`m`, `ALTITUD msnm`)
  units.

The station count (`778`) and product count (`9`) describe the packaged
catalogue snapshot (`2026-12-18`). Live example outputs were checked on
`2026-12-18`. A successful example retrieval does not establish continuous
coverage across other dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs, GRDC-Caravan v0.6 comparison, and verification
commands.
