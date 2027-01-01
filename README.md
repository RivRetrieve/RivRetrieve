# RivRetrieve

[![PyPI version](https://img.shields.io/pypi/v/rivretrieve)](https://pypi.org/project/rivretrieve/)
[![Python ≥3.13](https://img.shields.io/badge/python-%E2%89%A53.13-blue)](https://pypi.org/project/rivretrieve/)
[![Documentation](https://img.shields.io/badge/docs-online-blue)](https://rivretrieve.github.io/)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue)](https://doi.org/10.5281/zenodo.25577404)

RivRetrieve is an open-source Python package for finding and downloading river observations
(discharge, stage and water temperature) directly from national and regional agencies around
the world, through one consistent interface. RivRetrieve also ships a searchable
catalogue of gauging stations, harmonises identifiers, units and columns across agencies, and
records the source of every retrieval, so that results can be traced back to the original
provider. The vision of RivRetrieve is to become a community platform for the world's
openly published river data, one that grows as new agencies are added.

## River data and where to find them

From floods to droughts: understanding and modelling rivers is a central environmental concern. For that, we need data. Preferably open data. Many countries measure their rivers at thousands of stations, but compiling that information is often hard. Different data portals, different languages, different formats. All of that adds up quickly for anyone interested in the data. The data exist, but accessing them is challenging.

RivRetrieve helps close this gap. It lets you find gauges, choose the physical observations you need, and retrieve them
without learning a different Python interface for each agency. The map below shows countries where
providers are already implemented and countries where data are coming soon. Currently, RivRetrieve retrieves observations
from fifty-two different providers in thirty-four countries.

![Countries with implemented providers in solid green and countries coming soon in orange stripes; implemented providers are listed in the table below.](https://rivretrieve.github.io/assets/coverage-map.png)

*Boundaries: [Natural Earth](https://www.naturalearthdata.com/). Their depiction implies no position on territorial status.*

RivRetrieve focuses on time series of discharge, stage and water temperature.
It leaves source quality judgements and study suitability to the reader. Think of RivRetrieve as
a bridge between the original provider and the user.

Some providers require credentials, and some open providers accept an optional API key
for higher rate limits. See the [usage guide](https://rivretrieve.github.io/usage/#supplied-credentials)
for how to supply them.

<details>
<summary>Providers and access</summary>

| Country | Agency | Provider | Stations | Access |
|---|---|---|---:|---|
| Argentina | [Instituto Nacional del Agua (INA), Alerta5](https://rivretrieve.github.io/providers/ar_ina/) | `ar_ina` | 829 | Open |
| Argentina | [Subsecretaría de Recursos Hídricos (SSRH), SNIH](https://rivretrieve.github.io/providers/ar_snih/) | `ar_snih` | 778 | Open |
| Australia | [Bureau of Meteorology (BoM)](https://rivretrieve.github.io/providers/au_bom/) | `au_bom` | 8,120 | Open |
| Austria | [Federal Ministry of Agriculture and Forestry, Climate and Environmental Protection, Regions and Water Management / Bundesministerium für Land- und Forstwirtschaft, Klima- und Umweltschutz, Regionen und Wasserwirtschaft (BMLUK), eHYD](https://rivretrieve.github.io/providers/at_ehyd/) | `at_ehyd` | 744 | Open |
| Belgium | [Flanders Hydraulics Research, Hydrological Information Centre (HIC)](https://rivretrieve.github.io/providers/be_hic/) | `be_hic` | 259 | Open |
| Belgium | [Vlaamse Milieumaatschappij (VMM), Waterinfo.be](https://rivretrieve.github.io/providers/be_vmm/) | `be_vmm` | 1,333 | Open |
| Belgium | [Service public de Wallonie (SPW), Hydrométrie](https://rivretrieve.github.io/providers/be_wal/) | `be_wal` | 338 | Open |
| Bosnia and Herzegovina | [Agencija za vodno područje rijeke Save (AVP Sava)](https://rivretrieve.github.io/providers/ba_fhmzbih/) | `ba_fhmzbih` | 60 | Open |
| Brazil | [Agência Nacional de Águas e Saneamento Básico (ANA)](https://rivretrieve.github.io/providers/br_ana/) | `br_ana` | 17,914 | Credentials required |
| Bulgaria | [National Institute of Meteorology and Hydrology (NIMH)](https://rivretrieve.github.io/providers/bg_nimh/) | `bg_nimh` | 68 | Open |
| Canada | [Environment and Climate Change Canada (ECCC)](https://rivretrieve.github.io/providers/ca_eccc/) | `ca_eccc` | 8,057 | Bulk download |
| Chile | [Dirección General de Aguas (DGA), Ministerio de Obras Públicas (MOP)](https://rivretrieve.github.io/providers/cl_dga/) | `cl_dga` | 784 | Bulk download |
| Colombia | [Instituto de Hidrología, Meteorología y Estudios Ambientales (IDEAM)](https://rivretrieve.github.io/providers/co_ideam/) | `co_ideam` | 1,372 | Open |
| Czechia | [Czech Hydrometeorological Institute (CHMI)](https://rivretrieve.github.io/providers/cz_chmi/) | `cz_chmi` | 831 | Open |
| Denmark | [Miljøstyrelsen (Danish Environmental Protection Agency) / Danmarks Miljøportal (VandA)](https://rivretrieve.github.io/providers/dk_vanda/) | `dk_vanda` | 1,388 | Open |
| Estonia | [Estonian Environment Agency (Keskkonnaagentuur)](https://rivretrieve.github.io/providers/ee_est/) | `ee_est` | 60 | Open |
| Finland | [Finnish Environment Institute (Syke), Hydrologiarajapinta](https://rivretrieve.github.io/providers/fi_syke/) | `fi_syke` | 2,543 | Open |
| France | [Hub'Eau](https://rivretrieve.github.io/providers/fr_hubeau/) | `fr_hubeau` | 7,347 | Open |
| France | [HydroPortail](https://rivretrieve.github.io/providers/fr_hydroportail/) | `fr_hydroportail` | 6,409 | Open |
| Germany | [Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern)](https://rivretrieve.github.io/providers/de_bayern/) | `de_bayern` | 593 | Open |
| Germany | [Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU), Wasserportal Berlin](https://rivretrieve.github.io/providers/de_berlin/) | `de_berlin` | 118 | Open |
| Germany | [LUBW Landesanstalt für Umwelt Baden-Württemberg (UDO 4.0)](https://rivretrieve.github.io/providers/de_bw/) | `de_bw` | 255 | Open |
| Germany | [Bundesanstalt für Gewässerkunde (BfG) / LAWA NIWIS](https://rivretrieve.github.io/providers/de_niwis/) | `de_niwis` | 395 | Open |
| Germany | [Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW)](https://rivretrieve.github.io/providers/de_nrw/) | `de_nrw` | 251 | Bulk download |
| Germany | [Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) / Generaldirektion Wasserstraßen und Schifffahrt (GDWS), PEGELONLINE](https://rivretrieve.github.io/providers/de_pegelonline/) | `de_pegelonline` | 764 | Open |
| Germany | [Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP](https://rivretrieve.github.io/providers/de_rlp/) | `de_rlp` | 138 | Open |
| Germany | [Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH)](https://rivretrieve.github.io/providers/de_sh/) | `de_sh` | 514 | Open |
| Iceland | [Icelandic Meteorological Office (Veðurstofa Íslands, IMO)](https://rivretrieve.github.io/providers/is_imo/) | `is_imo` | 67 | Open |
| Ireland | [Office of Public Works (OPW)](https://rivretrieve.github.io/providers/ie_opw/) | `ie_opw` | 385 | Open |
| Israel | [Israel Water Authority, Hydrological Service (השירות ההידרולוגי)](https://rivretrieve.github.io/providers/il_iwa/) | `il_iwa` | 459 | Open |
| Italy | [Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC)](https://rivretrieve.github.io/providers/it_arpae/) | `it_arpae` | 380 | Open |
| Italy | [Provincia Autonoma di Bolzano – Alto Adige (South Tyrol), Ufficio Idrologia e dighe](https://rivretrieve.github.io/providers/it_bolzano/) | `it_bolzano` | 55 | Open |
| Italy | [ARPA Lombardia (Servizio IdroNivoMeteoClima)](https://rivretrieve.github.io/providers/it_lombardia/) | `it_lombardia` | 80 | Open (optional API key) |
| Italy | [Arpa Piemonte (MeteoIdro)](https://rivretrieve.github.io/providers/it_piemonte/) | `it_piemonte` | 144 | Open |
| Italy | [Settore Idrologico e Geologico Regionale (SIR), Regione Toscana](https://rivretrieve.github.io/providers/it_sir/) | `it_sir` | 218 | Open |
| Italy | [Regione Umbria, Servizio Idrografico](https://rivretrieve.github.io/providers/it_umbria/) | `it_umbria` | 52 | Bulk download |
| Latvia | [VSIA "Latvijas Vides, ģeoloģijas un meteoroloģijas centrs" (LVĢMC), data.gov.lv](https://rivretrieve.github.io/providers/lv_lvgmc/) | `lv_lvgmc` | 74 | Open |
| Lithuania | [Lithuanian Hydrometeorological Service (LHMT)](https://rivretrieve.github.io/providers/lt_lhmt/) | `lt_lhmt` | 97 | Open |
| Netherlands | [Rijkswaterstaat (Waterwebservices DDAPI 2.0)](https://rivretrieve.github.io/providers/nl_rws/) | `nl_rws` | 689 | Open |
| Norway | [Norwegian Water Resources and Energy Directorate (NVE)](https://rivretrieve.github.io/providers/no_nve/) | `no_nve` | 3,804 | Credentials required |
| Peru | [Servicio Nacional de Meteorología e Hidrología del Perú (SENAMHI)](https://rivretrieve.github.io/providers/pe_senamhi/) | `pe_senamhi` | 270 | Open |
| Poland | [Institute of Meteorology and Water Management (IMGW)](https://rivretrieve.github.io/providers/pl_imgw/) | `pl_imgw` | 1,301 | Bulk download |
| Slovenia | [Agencija Republike Slovenije za okolje (ARSO)](https://rivretrieve.github.io/providers/si_arso/) | `si_arso` | 615 | Open |
| South Africa | [Inkomati-Usuthu Catchment Management Agency (IUCMA), Water DSS](https://rivretrieve.github.io/providers/za_iucma/) | `za_iucma` | 48 | Open |
| Spain | [Agència Catalana de l'Aigua (ACA), Catalonia](https://rivretrieve.github.io/providers/es_aca/) | `es_aca` | 91 | Open |
| Spain | [MITECO & CEDEX (Anuario de Aforos)](https://rivretrieve.github.io/providers/es_cedex/) | `es_cedex` | 1,479 | Bulk download |
| Sweden | [Swedish Meteorological and Hydrological Institute (SMHI)](https://rivretrieve.github.io/providers/se_smhi/) | `se_smhi` | 878 | Open |
| Switzerland | [Federal Office for the Environment (FOEN)](https://rivretrieve.github.io/providers/ch_foen/) | `ch_foen` | 558 | Open |
| Thailand | [Hydro-Informatics Institute (HII), ThaiWater](https://rivretrieve.github.io/providers/th_thaiwater/) | `th_thaiwater` | 825 | Open |
| United Kingdom | [Environment Agency (England), Hydrology API](https://rivretrieve.github.io/providers/uk_ea/) | `uk_ea` | 2,984 | Open |
| United Kingdom | [UK National River Flow Archive (UK Centre for Ecology & Hydrology)](https://rivretrieve.github.io/providers/uk_nrfa/) | `uk_nrfa` | 1,604 | Open |
| United States | [U.S. Geological Survey (USGS)](https://rivretrieve.github.io/providers/us_usgs/) | `us_usgs` | 29,370 | Open (optional API key) |

Station counts show gauges with supported series in the packaged catalogues, not guaranteed current data availability.
See the Argentine provider guides for [`ar_ina`](https://rivretrieve.github.io/providers/ar_ina/) and [`ar_snih`](https://rivretrieve.github.io/providers/ar_snih/) network scope, stage references and limitations.
Austria's `at_ehyd` catalogue retains 746 river station identities; 744 have selectable series in this snapshot.
See the [Austrian provider guide](https://rivretrieve.github.io/providers/at_ehyd/) for catalogue coverage and limitations.
Israel's `il_iwa` catalogue retains 459 station identities; 248 have verified non-null observations in this snapshot.
Italy's `it_lombardia` covers Lombardy's active ARPA Lombardia hydrometric network; see the [Lombardy provider guide](https://rivretrieve.github.io/providers/it_lombardia/) for scope, dual `CC0 1.0` / `IODL 2.0` licensing, and limitations.
Italy's `it_sir` catalogue retains 223 river station identities; 218 have selectable series in this snapshot.
See the [Tuscany provider guide](https://rivretrieve.github.io/providers/it_sir/) for catalogue scope, quality flags and limitations.
See the [Umbria provider guide](https://rivretrieve.github.io/providers/it_umbria/) for daily midrange semantics, archive scope, and limitations.
SENAMHI retains 771 station identities; 270 have selectable series in this snapshot.
Slovenia's `si_arso` catalogue retains 619 river and canal station identities; 615 have selectable series in this snapshot.
See the [Slovenian provider guide](https://rivretrieve.github.io/providers/si_arso/) for network scope, coordinate transformations and sentinel drainage areas.
South Africa's `za_iucma` covers the Inkomati-Usuthu Water Management Area; see the [South Africa (IUCMA) provider guide](https://rivretrieve.github.io/providers/za_iucma/) for parallel real-time feeds, merged daily discharge, and terms status.
See the [German NIWIS provider guide](https://rivretrieve.github.io/providers/de_niwis/) for per-station licensing (including `cc by-sa 3.0` on 10 gauges) and overlap with `de_pegelonline`, `de_bayern`, `de_berlin`, `de_bw`, `de_nrw`, `de_rlp`, and `de_sh`.
Germany's `de_nrw` covers checked sub-daily records in North Rhine-Westphalia; see the [North Rhine-Westphalia (LANUK NRW) provider guide](https://rivretrieve.github.io/providers/de_nrw/) for bulk archive requirements, scope, and overlap with `de_niwis` and `de_pegelonline`.
Schleswig-Holstein's `de_sh` overlaps `de_niwis` on 7 curated `DESH` gauges and has zero station overlap with federal waterways in `de_pegelonline`; see the [Schleswig-Holstein (LfU SH) provider guide](https://rivretrieve.github.io/providers/de_sh/) for dual-licence attribution, response-discovered variants, and stage datum caveats.
Spain's `es_aca` covers Catalonia's internal river basins; see the [Catalonia (ACA) provider guide](https://rivretrieve.github.io/providers/es_aca/) for scope, series variants, and attribution terms.
Spain's `es_cedex` catalogue retains 1,508 river station identities; 1,479 have selectable series in this snapshot.
See the [Spanish provider guide](https://rivretrieve.github.io/providers/es_cedex/) for network scope, edition coverage and limitations.
A station can appear under both French services; their series remain separate.
A federal-waterway station in Bavaria can appear under both `de_bayern` and `de_pegelonline` with separate station identifiers and series.

</details>

<details>
<summary>Countries coming soon</summary>

Afghanistan, Armenia, Benin, Burkina Faso, Cameroon, Chad,
Greece, Guinea, Indonesia, Ivory Coast, Malaysia,
Mali, Mexico, New Zealand, Niger, Nigeria, Portugal, Rwanda,
South Korea, Sri Lanka and Taiwan.

Some of these have a fetcher in the legacy
[RivRetrieve-Python](https://github.com/kratzert/RivRetrieve-Python) that awaits porting; others
come from our survey of national services. Sources differ in what they publish, so a country can
arrive with a single agency or a single region first. The map shows whole countries either way.

</details>

Know a data source we’re missing? Suggest it in a
[GitHub issue](https://github.com/RivRetrieve/RivRetrieve/issues), with source links and relevant
access information.

## Install

Requires Python 3.13 or later. We recommend [uv](https://docs.astral.sh/uv/):

```bash
uv add rivretrieve
```

It also installs with pip: `pip install rivretrieve`.

For optional station maps, install the `map` extra: `uv add "rivretrieve[map]"`.

## Use with a coding agent

Copy the prompt below into your coding agent after installing RivRetrieve.

<details id="agent-prompt">
<summary>Show agent prompt</summary>

```text
Use RivRetrieve to find and retrieve river discharge, stage, and water
temperature observations from national and regional agencies.

Check that rivretrieve imports in the project's Python environment and
note its version. If setup fails, report the error. Do not upgrade it
automatically.

Typical workflow:
import rivretrieve as rr

gauges = rr.find(
    provider="us_usgs", quantity="discharge",
    frequency="P1D", statistic="mean",
)
selected = rr.pick(gauges, station=["07374000"])
result = rr.fetch(selected, start="2023-01-01", end="2023-01-01")

# Inspect observations, retrieval issues, source-series outcomes, and source annotations.
result.data
result.issues
rr.series(result)
rr.annotations(result)
result.to_polars(annotations=True)

This illustrates the API; only retrieve data needed for the user's task.
Catalogue searches are offline; fetching contacts providers.

RivRetrieve harmonises units and structure. It does not perform quality
control, gap filling, or aggregation. Published quality flags are preserved
as optional, uninterpreted source annotations. Read timestamps with their
time-zone information. Returned rows do not imply complete coverage or no
failures.

Consult documentation as needed:
- Usage, selections, results, credentials:
  https://rivretrieve.github.io/usage/
- Exact API signatures and returned types:
  https://rivretrieve.github.io/reference/
- Provider-specific access and interpretation:
  follow the relevant provider page from https://rivretrieve.github.io/

Continue the user's task without onboarding questions. If no task was
given, briefly confirm readiness.
```

</details>

## Quick start

The packaged catalogue contains station locations and known source-series facts.
Searching it does not contact the agencies. The following example then contacts USGS to retrieve
one day of daily mean streamflow.

```python
import rivretrieve as rr

# Find daily mean streamflow and choose a gauge.
daily_gauges = rr.find(
    provider="us_usgs", quantity="discharge", frequency="P1D", statistic="mean"
)

chosen_gauges = rr.pick(daily_gauges, station=["07374000"])

result = rr.fetch(chosen_gauges, start="2023-01-01", end="2023-01-01")

# Inspect two columns as a short list of rows.
print(result.data.select("station_id", "value").rows())

# Output:
# [('07374000', 10562.183778816001)]

print(result.issues)

# Output:
# ()

# Discover and project source-published annotations.
print(rr.annotations(result).select("schema", "name", "dtype").rows())

# Output:
# [('us_usgs.daily', 'approval_status', 'String'), ('us_usgs.daily', 'qualifier', 'List(String)')]

print(result.to_polars(annotations=True).select("station_id", "approval_status", "qualifier").rows())

# Output:
# [('07374000', 'Approved', None)]
```

The displayed values come from a recorded USGS response. Live source responses can change.
The empty tuple means this retrieval reported no issues.

`result.data` is a Polars table of harmonised observations. Use `rr.series(result)` to inspect the
returned source series and their outcomes. Use `rr.annotations(result)` to discover provider-specific
source annotations and `annotations=True` on `to_polars` or `to_pandas` to project them; see
[source annotations](https://rivretrieve.github.io/usage/#source-annotations) for series-grain and
direct schema options.
Discharge values use m³/s. Read timestamps together with their zone column. Inspect `result.issues`
even when rows come back. A successful call does not establish continuous records or scientific
comparability. Downloading observations requires internet access.

### When an agency publishes different versions for the same variable

Brazil's ANA publishes `bruto` (raw) and `consistido` (quality-checked) daily records.
ANA performs that checking, not RivRetrieve. Both are available. You choose whether to request
both or just one. You can inspect and select them without credentials or network access:

```python
brazil = rr.find(
    provider="br_ana", station="15400000", quantity="stage", frequency="P1D", statistic="mean"
)

print(sorted(rr.series(brazil)["variant"].to_list()))

# Output:
# ['bruto', 'consistido']

consistido = rr.pick(brazil, variant="consistido")

print(rr.series(consistido)["variant"].to_list())

# Output:
# ['consistido']
```

Fetching `brazil` requests both daily mean water-level series by default. Fetching `consistido`
requests only the quality-checked series. Not every period has observations for both.
The [usage guide](https://rivretrieve.github.io/usage/#when-an-agency-publishes-more-than-one-version) shows the downloads
and explains how to supply ANA credentials.

Next: the [usage guide](https://rivretrieve.github.io/usage/) builds on the same example and covers selections, time windows,
issues, credentials and caching. The [CAMELS-US example](https://rivretrieve.github.io/examples/camels-us/) retrieves
streamflow for several gauges at once.

## What RivRetrieve does and does not do

- **Choose the observations you need.** Search for discharge or narrow to daily means. A source
  appears in a daily-mean search only when its values are known to be daily means. Two matching
  records can still differ in ways that matter for your study.
- **No quality control or gap filling.** RivRetrieve does not assess scientific quality.
  It converts units and formats, and reports retrieval and parsing issues. Published quality flags are preserved as optional source annotations.
  RivRetrieve does not interpret or rank them.
- **No aggregation.** RivRetrieve does not aggregate data (e.g., from hourly to daily). Data are
  returned at the time step the provider publishes: daily data are available only where the
  provider already publishes daily values.
- **No hosting.** RivRetrieve does not host or redistribute the data. Downloads come from the providers' own
  services.
- **Fresh downloads depend on the providers.** Service outages or changes can prevent new
  downloads. Previously cached observations can remain available.

## Documentation

Start with the [documentation index](https://rivretrieve.github.io/).

- [Interactive station map](https://rivretrieve.github.io/map/): browse catalogued gauging stations worldwide and build Python selections.
- [Providers](https://rivretrieve.github.io/providers/): national and regional agencies, station counts, quantities, and reuse terms.
- [Usage](https://rivretrieve.github.io/usage/): selections, results, source annotations, windows, issues, credentials, cache and receipts.
- [Station metadata](https://rivretrieve.github.io/station-metadata/): names, coordinates, areas and elevations, and the
  [field names each provider uses](https://rivretrieve.github.io/station-metadata/#fields-by-provider).
- [Request policies](https://rivretrieve.github.io/request-policies/): rate limits, quota waiting, overrides and
  [policies by provider](https://rivretrieve.github.io/request-policies/#policies-by-provider).
- [Example: Recent streamflow for CAMELS-US gauges](https://rivretrieve.github.io/examples/camels-us/).
- [Public API and software reference](https://rivretrieve.github.io/reference/).
- [Architecture](https://rivretrieve.github.io/architecture/): responsibilities, a traced request and contracts.

## Data rights

Data rights remain with the original providers. The MIT licence in LICENSE applies to
RivRetrieve's code, not to provider data, including packaged catalogues, station metadata
and downloaded observations. Follow each provider's attribution, citation and reuse
conditions. See [station metadata rights](https://rivretrieve.github.io/station-metadata/#data-rights) and
the [provider guides](https://rivretrieve.github.io/providers/).

## Citation

If you use RivRetrieve in your work, please cite it using the Zenodo DOI
([10.5281/zenodo.25577404](https://doi.org/10.5281/zenodo.25577404)) or GitHub's
**Cite this repository** button (backed by
[`CITATION.cff`](https://github.com/RivRetrieve/RivRetrieve/blob/main/CITATION.cff)).
This Concept DOI always resolves to the latest release; for exact reproducibility,
you can cite the version-specific DOI listed on Zenodo. Remember to also cite the
original data providers according to their terms.

```bibtex
@software{lazaro_rivretrieve,
  author    = {Lazaro, Nicolas and do Nascimento, Thiago and Moulds, Simon and Kratzert, Frederik},
  title     = {{RivRetrieve}: A {Python} package for downloading global river gauge data},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25577404},
  url       = {https://doi.org/10.5281/zenodo.25577404}
}
```

## Background

RivRetrieve is under active development. Breaking changes should be expected between release
versions. See the [issues](https://github.com/RivRetrieve/RivRetrieve/issues) for what is being
worked on.

The package began as a Python translation of
[RivRetrieve for R](https://github.com/Ryan-Riggs/RivRetrieve) by
[Ryan Riggs](https://github.com/Ryan-Riggs), made by
[Frederik Kratzert](https://github.com/kratzert) with the Gemini CLI and a few manual
fixes for API changes. It has grown into a collaborative effort since, with
[Simon Moulds](https://github.com/simonmoulds),
[Thiago Nascimento](https://github.com/thiagovmdon) and
[Nicolas Lazaro](https://github.com/CooperBigFoot).

Questions, bug reports and collaboration are welcome through the
[issues](https://github.com/RivRetrieve/RivRetrieve/issues).

## Acknowledgements

Importantly, this project would not exist without the open APIs of so many data providers. We thank
them for their data and for supporting the philosophy of open data.

We also thank Henning Plessow at the Global Runoff Data Centre (GRDC) for the exchanges leading
up to RivRetrieve’s first release. Their R package
[hydrodownloadR](https://github.com/bafg-bund/hydrodownloadR) offers related access to station
catalogues and daily time series from public national and regional APIs.
