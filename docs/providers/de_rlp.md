# Germany (Rhineland-Palatinate): LfU RLP Wasserportal

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 2 — Catalogue only):** `de_rlp` currently exposes the
> verified offline station catalogue and station metadata (`rr.find`, `rr.metadata`,
> `rr.describe`, `rr.provenance`). Series physical semantics, observation
> retrieval, and complete provider documentation will follow in subsequent steps
> on `port/de-rlp`.

| | |
|---|---|
| Provider | `de_rlp` |
| Country | Germany |
| Published by | Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP |
| Read from | LfU RLP REST API v01 (`restdienste.rlp-umwelt.de/webservices/lfu/v01/`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 138 state river gauges from `/P/info/messstellen` (`129` with witnessed non-null observations across 4 rolling products) |
| Station metadata | Station name, water-body name, and gauge-zero elevation (`m`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("de_rlp")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Creative Commons Namensnennung 4.0 International](https://creativecommons.org/licenses/by/4.0/deed.de) (`CC BY 4.0`) on [Wasserportal Lizenz & Quellenangaben](https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben) |
| Agency documentation | [Wasserportal RLP](https://wasserportal.rlp-umwelt.de/), [REST-Dienste für Messwerte (draft)](https://wasserportal.rlp-umwelt.de/service/testseite-rest) |
