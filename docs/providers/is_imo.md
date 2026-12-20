# Iceland: Icelandic Meteorological Office (Veðurstofa Íslands)

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 5 — Provider integration):** `is_imo` is now
> registered for live observation retrieval (`rr.fetch`, `rr.find`, `rr.pick`,
> `rr.series`, `rr.annotations`, `rr.metadata`, `rr.describe`, `rr.provenance`,
> `rr.policy`) across all 11 admitted discharge, stage (`compiled` and
> `sensor_*` variants), and water temperature products. Independent verification
> and full provider documentation follow in Steps 6–7 on `port/is-imo`.

| | |
|---|---|
| Provider | `is_imo` |
| Country | Iceland |
| Published by | Icelandic Meteorological Office (Veðurstofa Íslands, IMO) |
| Read from | KISTERS WISKI Web X static portal (`vedurstofa.wiskiweb.kisters.cloud`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 67 public river stations (`external_web_visible == true`, excluding non-river `V459` and `V416`; 61 `V*` gauges and 6 `vhm*` site-level discharge entries) |
| Station metadata | Station name and water-body name (`drainage_area` and `elevation` withheld in v1). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("is_imo")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/) (`CC BY 4.0`, Icelandic [Act No. 45/2018](https://www.althingi.is/lagas/nuna/2018045.html)) |
| Agency documentation | [Veðurstofa WISKI Web portal](https://vedurstofa.wiskiweb.kisters.cloud/), [Icelandic Meteorological Office](https://en.vedur.is/) |
