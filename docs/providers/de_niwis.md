# Germany (Nationwide): BfG / LAWA NIWIS

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 2 — Catalogue only):** `de_niwis` currently exposes the
> verified offline Format v4 station catalogue and station metadata (`rr.find`,
> `rr.metadata`, `rr.metadata_fields`, `rr.describe`, `rr.provenance`). Series
> physical semantics, observation retrieval, and complete provider documentation
> will follow in subsequent steps on `port/de-niwis`.

| | |
|---|---|
| Provider | `de_niwis` |
| Country | Germany |
| Published by | Bundesanstalt für Gewässerkunde (BfG) on behalf of LAWA and participating federal/state authorities |
| Read from | NIWIS public REST JSON API (`niwis-online.de/api/daten`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 395 curated surface-water gauges across 15 German jurisdictions (WSV Federal plus 14 *Länder*) |
| Station metadata | Station name, water-body name, catchment area (`km²`), gauge-zero elevation (`m` + `hoehensystem` datum), plus per-station `lizenz`, `landcode`, `institution`, `betreiber`, agency links, `gkz`, `lageGewaesser`, and `bemerkung` via `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (15,000-row per-request cap). Inspect with `rr.policy("de_niwis")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | Per-station open licences (`dl-zero-de/2.0`, `dl-by-de/2.0` / `dl-de/by-2-0`, `cc-by/4.0`, and `cc by-sa 3.0` on 10 gauges: 9 `DEMV` + `DESM_DEXX581000`), exposed per station via `rr.metadata(..., extra=True)` under [NIWIS Nutzungsbedingungen](https://niwis-online.de/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN) and [Datenquellen und Lizenzen](https://niwis-online.de/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN) |
| Agency documentation | [NIWIS portal](https://niwis-online.de/), [NIWIS public API documentation](https://niwis-online.de/redaktion/seite/215) |
