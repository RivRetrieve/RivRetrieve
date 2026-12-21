# Netherlands: Rijkswaterstaat

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `nl_rws` |
| Country | Netherlands |
| Published by | Rijkswaterstaat (executive agency of the Dutch Ministry of Infrastructure and Water Management) |
| Read from | Rijkswaterstaat Waterwebservices DDAPI 2.0 (`ddapi20-waterwebservices.rijkswaterstaat.nl`) |
| Quantities | Discharge, stage and surface water temperature |
| Stations in the catalogue | 689. Availability depends on quantity and product |
| Station metadata | Station name (`Naam`), plus location description (`Omschrijving`) in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("nl_rws")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by Rijkswaterstaat | Public Domain Mark 1.0 / CC0 1.0 |
| Agency documentation | [Rijkswaterstaat Waterdata](https://rijkswaterstaatdata.nl/onze-data/waterdata/) |

RivRetrieve reads open surface-water observations from Rijkswaterstaat's
Waterwebservices DDAPI 2.0. Retrieve one week of daily mean discharge at
Lobith (`lobith.bovenrijn.tolkamer`) on the Rhine:

```python
import rivretrieve as rr

selection = rr.find(
    provider="nl_rws",
    station="lobith.bovenrijn.tolkamer",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2020-03-01", end="2020-03-07", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
```

Output:

```text
time,time_zone,value,unit
2020-03-01T00:00:00.000000,+01:00,4312.0,m3/s
2020-03-02T00:00:00.000000,+01:00,4487.0,m3/s
2020-03-03T00:00:00.000000,+01:00,4721.0,m3/s
7
()
```

The request returned seven daily mean discharge values in m³/s from March 1 to
7, 2020, with the first three shown in the preview. Every timestamp carries
`+01:00`, and the empty tuple `()` means retrieval reported no issues (it does
not establish the quality of the values).

`cache="bypass"` requests Rijkswaterstaat's service directly without reading or
writing a local cache.

This output was checked live on 2026-11-30. Published values can change, so a
later retrieval need not reproduce this output exactly. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

Rijkswaterstaat manages the national water network of the Netherlands and
publishes surface-water measurements through Waterwebservices DDAPI 2.0.
RivRetrieve admits only measured surface-water observations
(`Compartiment = "OW"`, `ProcesType = "meting"`, `Groepering = ""`). Forecasts
(`verwachting`), astronomical tides (`astronomisch`), and all non-empty
`Groepering` series (such as `EXTMWTHTE2`, `GETETBRKD2`, `GETETM2`, and
`GETETMSL2`) are excluded.

The packaged catalogue contains 689 stations reported by Rijkswaterstaat in
`ETRS89` and packaged as `EPSG:4258`, with station names from Rijkswaterstaat's
`Naam` field and full location descriptions from `Omschrijving` available via
`rr.metadata(..., extra=True)`. It applies a provider-specific pre-release filter to retain
European Netherlands river, tidal lower-river, and flowing inland canal gauges.
Offshore and North Sea coastal gauges, Wadden Sea and Ems-Dollard stations,
Zeeland sea arms and Delta Works impounded basins (including Haringvliet and
open Hollandsch Diep), IJsselmeer, Markermeer, and Randmeren stations,
coastal and lake barrier sluices, isolated recreational and swimming lakes, and
Caribbean Netherlands (Bonaire) locations are excluded. No credentials or API
keys are required. A station being listed does not guarantee data for every
product or requested period, and Rijkswaterstaat's catalogue endpoint does not
publish start or end dates per station.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q` (`NVT`, `discharge_m3s_nvt`) / `WaardeBepalingsMethode` | Unknown | Unknown | m³/s | m³/s |
| `discharge` | `Q` (`GEM24H`, `discharge_m3s_gem24h`) / `WaardeBepalingsMethode` | Daily (`P1D`) | Mean | m³/s | m³/s |
| `stage` | `WATHTE` (`NAP`, `NVT`, `stage_nap_nvt`) / `WaardeBepalingsMethode` | Unknown | Unknown | cm | m |
| `stage` | `WATHTE` (`NAP`, `GEM24H`, `stage_nap_gem24h`) / `WaardeBepalingsMethode` | Daily (`P1D`) | Mean | cm | m |
| `stage` | `WATHTE` (`PLAATSLR`, `NVT`, `stage_plaatslr_nvt`) / `WaardeBepalingsMethode` | Unknown | Unknown | cm | m |
| `stage` | `WATHTE` (`TAW`, `NVT`, `stage_taw_nvt`) / `WaardeBepalingsMethode` | Unknown | Unknown | cm | m |
| `temperature` | `T` (`NVT`, `water_temperature_nvt`) / `WaardeBepalingsMethode` | Unknown | Unknown | °C | °C |
| `temperature` | `T` (`GEM24H`, `water_temperature_gem24h`) / `WaardeBepalingsMethode` | Daily (`P1D`) | Mean | °C | °C |

RivRetrieve converts stage published in centimetres (`cm`) to metres (`m`).
Discharge in `m3/s` and water temperature in degrees Celsius (`oC` in the API,
returned as `degC`) require no numeric rescaling.

### Vertical datums

Each stage series is relative to its named source datum in `vertical_datum`
(`NAP`, `TAW`, or `PLAATSLR`). Series on different datums use distinct zero
levels and must not be mixed without datum conversion:

- **`NAP`** ([Normaal Amsterdams Peil](https://www.aquo.nl/index.php/Id-89c7de6c-bc0b-4687-9468-67180ee00922)):
  Dutch national vertical reference plane (historically mean summer high water
  of the IJ at Amsterdam; close to mean sea level at the Dutch coast, though
  defined by a benchmark datum rather than mean sea level). Packaged with
  `vertical_reference="above_sea_level"` and `vertical_datum="NAP"`.
- **`TAW`** ([Tweede Algemene Waterpassing](https://www.aquo.nl/index.php/Id-2eaec7ee-b3b3-455c-a854-a3aa99484b1f)):
  Belgian national vertical reference plane equal to mean low water of ordinary
  spring tide at Oostende (*Oostends Peil*). Aquo notes that TAW zero lies
  2.33 m below NAP zero. Packaged with `vertical_reference="above_sea_level"`
  and `vertical_datum="TAW"`.
- **`PLAATSLR`** ([t.o.v. plaatselijk referentievlak](https://www.aquo.nl/index.php/Id-23adb8b9-d3b7-4b1e-ac74-4f8cd49699f8)):
  local reference plane whose vertical-reference category and relationship to
  national datums are not established in the service metadata. Packaged with
  `vertical_reference` unknown and `vertical_datum="PLAATSLR"`.

What remains unconfirmed in the retained evidence: DDAPI 2.0 `OphalenCatalogus`
names these `Hoedanigheid` codes without publishing local zero offsets for
`PLAATSLR` stations. Cross-check local datum metadata before converting between
datums at transboundary or local-reference gauges.

## Parallel measurement methods (`variant`)

Rijkswaterstaat can publish more than one measurement method
(`WaardeBepalingsMethode`) for the same station and product. For example,
Lobith publishes discharge under both `other:F216` and `other:F230`. RivRetrieve
keeps each measurement method as its own series rather than merging them,
exposing the method code in `variant`. Inspect `variant` when selecting or
comparing series at a station so you do not combine parallel methods
unintentionally.

## `NVT` and `GEM24H` series, historical depth, and unestablished semantics

Rijkswaterstaat distinguishes unaggregated measurements (`NVT`) from 24-hour
daily means (`GEM24H`):

- **`GEM24H`** series are daily means (`frequency="P1D"`, `statistic="mean"`).
  At major gauges they can span historical decades, though the exact day anchor
  used to define each 24-hour mean is not established in the catalogue.
- **`NVT`** series carry unaggregated observations whose sampling interval and
  statistic are not established in the catalogue (`frequency="unknown"`,
  `statistic="unknown"`). At many gauges modern `NVT` records are high
  frequency (such as 10-minute intervals), while at some long-running gauges
  such as Lobith `NVT` also includes historical daily readings reaching back to
  1901.

Because `NVT` cadence and statistic, `GEM24H` day anchor, and `PLAATSLR`
vertical-reference category are not established by the service metadata,
RivRetrieve leaves those facts unknown rather than assuming them.

## Time zone

Waterwebservices DDAPI 2.0 reports observation timestamps with a fixed `+01:00`
offset throughout the year, including across European daylight-saving
transitions. There is no spring or autumn clock jump in returned timestamps.

## Quality annotations and missing values

Every observation can carry source metadata under the `nl_rws.observation`
annotation schema with two fields:

- `statuswaarde`: Rijkswaterstaat's validation status from DDAPI 2.0
  `OphalenCatalogus` `StatuswaardeLijst` (for example `Ongecontroleerd`,
  `Gecontroleerd`, or `Definitief`).
- `kwaliteitswaardecode`: the Aquo quality code from the
  [`Kwaliteitsoordeel` domain table](https://www.aquo.nl/index.php/Id-1e17d9e6-4e0e-4f88-8fe5-c71f6a7931db)
  attached to the observation (for example `"00"` for normal value, `"25"` for
  a value interpolated in space and time, and `"99"` for gap value).

Rijkswaterstaat marks missing observations using numeric sentinel values
(`abs(value) >= 1e37`, such as `9.99999e+37`, or `.999999E+38` in
`Waarde_Alfanumeriek`) and `Kwaliteitswaardecode = "99"` (*Hiaat waarde*).
RivRetrieve converts sentinel values (`abs(value) >= 1e37`, non-finite values,
`.999999E+38`) and missing `Waarde_Numeriek` fields to `null` in `value`. A row
with `Kwaliteitswaardecode = "99"` and a finite numeric reading keeps that
numeric reading in `value`, and the code `"99"` remains attached in
`nl_rws.observation` so you can apply the agency's quality judgement yourself.
In both cases the timestamp row and its annotation remain in the table.

Pass `annotations=True` to `result.to_polars(...)` or `result.to_pandas(...)`
to include `statuswaarde` and `kwaliteitswaardecode` alongside the readings, or
call `rr.annotations(result)` to inspect the annotation schema and table. See
[Source annotations](../usage.md#source-annotations) for general options. A
period with no published observation supplies no row, and a failed request
remains an issue alongside any successful records; check
[issues](../usage.md#issues) before interpreting an empty result.

## Terms of use and attribution

Rijkswaterstaat publishes Waterwebservices data under its Creative Commons Zero
(CC0) notice ([rijkswaterstaat.nl/copyright](https://www.rijkswaterstaat.nl/copyright))
without a mandatory attribution clause, so `rr.describe("nl_rws")` and
`result.provenance` expose Rijkswaterstaat's verbatim Dutch CC0 statement as
`license` and leave `citation` unset (`None`).

Suggested citation (RivRetrieve recommendation, not a publisher requirement):

> Bron: Rijkswaterstaat – Waterwebservices

See [Rijkswaterstaat Waterdata](https://rijkswaterstaatdata.nl/onze-data/waterdata/)
for current service terms, and `rr.policy("nl_rws")` or
[Request policies](../request-policies.md) for request pacing details.

## Sources

Publisher pages, Aquo standards, and endpoints checked on 2026-11-25 through 2026-11-30:

- [Rijkswaterstaat Waterdata](https://rijkswaterstaatdata.nl/onze-data/waterdata/): service overview, licence, and attribution guidance.
- Rijkswaterstaat Waterwebservices DDAPI 2.0 (`https://ddapi20-waterwebservices.rijkswaterstaat.nl`): `OphalenCatalogus` and `OphalenWaarnemingen` endpoints.
- [Aquo Kwaliteitsoordeel domain table](https://www.aquo.nl/index.php/Id-1e17d9e6-4e0e-4f88-8fe5-c71f6a7931db): quality codes `"00"`, `"25"`, and `"99"`.
- [Aquo GEM24H (Etmaalgemiddelde)](https://www.aquo.nl/index.php/Id-4b3daf74-8b50-4a9f-a959-7ddfd48a7da8): daily mean aggregation method.
- Aquo Hoedanigheid vertical datum definitions: [`NAP`](https://www.aquo.nl/index.php/Id-89c7de6c-bc0b-4687-9468-67180ee00922), [`TAW`](https://www.aquo.nl/index.php/Id-2eaec7ee-b3b3-455c-a854-a3aa99484b1f), and [`PLAATSLR`](https://www.aquo.nl/index.php/Id-23adb8b9-d3b7-4b1e-ac74-4f8cd49699f8).
- E-STREAMS (do Nascimento et al., 2024, *Scientific Data*): independent hydrological cross-check against 6 matched Rijkswaterstaat stations with overlapping daily discharge records (10,787 daily pairs, 4 exact matches and `r >= 0.9999` across all 6).

The station count describes the packaged catalogue. The example was retrieved
live on 2026-11-30. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains commands, source checks, exact output and limitations.
