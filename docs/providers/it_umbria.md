# Italy (Umbria): Regione Umbria Servizio Idrografico

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_umbria` |
| Country | Italy |
| Published by | Regione Umbria — Servizio Idrografico |
| Quantities | Historical daily river discharge (`discharge_daily_avgday`, `discharge_daily_min`, `discharge_daily_max`) and daily river stage (`stage_daily_avgday`, `stage_daily_min`, `stage_daily_max`) |
| Stations in the catalogue | 52 (43 discharge and stage; 9 stage only). Availability depends on period |
| Station metadata | Station name in core; `COMUNE`, `PROVINCIA`, and `LOCALITA` in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (bulk CKAN archive download). Inspect with `rr.policy("it_umbria")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Access | Explicit regional CKAN archive download, then local retrieval |
| Terms | Creative Commons Attribution 4.0 International (CC-BY 4.0); attribution required. See [Terms and citation](#terms-and-citation) |
| Agency documentation | [Regione Umbria Open Data (`dati.regione.umbria.it`)](https://dati.regione.umbria.it/), [Servizio Idrografico](https://servizioidrografico.regione.umbria.it/) |

First prepare the local bulk archive. This resolves both daily `storico` ZIP
archives via Regione Umbria's CKAN API and compiles them into a local native
observation store:

```python
import rivretrieve as rr

rr.download("it_umbria")
```

Then select stations and retrieve observations from the local store:

```python
selection = rr.find(provider="it_umbria", quantity="discharge")
result = rr.fetch(selection, start="2024-01-01", end="2024-01-07")
```

## Published products and physical meaning

- **`AVGDAY` (`discharge_daily_avgday`, `stage_daily_avgday`):** Published
  `AVGDAY` equals `(MINDAY + MAXDAY) / 2` (daily midrange) on 99.93% of
  non-flat discharge days and 97.01% of non-flat stage days rather than a true
  24-hour arithmetic mean. RivRetrieve exposes these products with
  `statistic="unknown"` so `rr.find(statistic="mean")` does not silently mix
  daily midrange values into true daily-mean analyses.
- **Daily extrema (`*_min`, `*_max`):** `MINDAY` and `MAXDAY` are exposed with
  `statistic="min"` and `statistic="max"`.
- **Units, time, and vertical reference:** Discharge (`mc/s`) is converted to
  `m3/s` (factor `1.0`); stage is in `m`. Regione Umbria's CKAN metadata do not
  state a time zone, day boundary, or stage vertical datum, so observations
  carry `time_zone="unknown"` and stage vertical reference/datum remain
  unestablished (`SOURCE_SILENT`).
- **Missing values and raw extremes:** Literal `"NA"` entries are preserved as
  null values (`PUBLISHED_NULL`), and finite raw extremes are preserved
  verbatim without filtering.

## Terms and citation

Regione Umbria publishes these datasets under **CC-BY 4.0**
([Note legali](https://dati.regione.umbria.it/notelegali/)). Always cite the
source and, where possible, include the original web page URL:

> Questo significa che, ove non diversamente specificato, i contenuti di questo
> sito sono liberamente distribuibili e riutilizzabili, a patto che sia sempre
> citata la fonte e – ove possibile – riportato l’indirizzo web della pagina
> originale.
