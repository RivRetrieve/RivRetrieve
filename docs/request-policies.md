---
description: Upstream API rate limits, pacing defaults, quota wait handling, and per-provider request policies in RivRetrieve.
---

# Request policies and rate limits

RivRetrieve declares a request policy for each upstream service before any
network call starts. Policies keep requests within known publisher limits,
apply conservative pacing where an agency publishes no numeric limit, and let
callers tighten or tune operating defaults without bypassing hard bounds.

Inspect effective defaults, units, basis labels, and quota rules offline with
`rr.policy(...)`. Calling `rr.policy(...)` reads built-in service declarations
and local configuration without contacting any agency. See the
[API reference](reference.md#policy) for full parameter and return-type
signatures.

## Policy layers and precedence

Every resolved setting carries a `ConstraintBasis` showing why that value
applies:

1. **Established publisher restrictions (`established_publisher_restriction`)
   and correctness bounds (`correctness_bound`):** hard limits declared per
   service from agency documentation or protocol requirements (for example, the
   USGS 50,000-row page cap or Syke's 500-row OData page size). Caller settings
   can tighten these limits, but attempting to relax them raises
   `PolicyViolationError` before any request runs.
2. **Operating recommendations (`operating_recommendation`):** RivRetrieve's
   conservative defaults for pacing, concurrency, batching, paging, and window
   splitting when an agency publishes no numeric bound or allows a wider range.
3. **Caller preferences (`caller_preference`) and account allowances
   (`account_allowance`):** overrides supplied through environment variables,
   `RequestPolicy`, `ServicePolicyOverride`, direct `max_quota_wait` arguments,
   or an explicit `AccountQuotaAllowance` for an agency-granted higher keyed
   limit.

Policy precedence runs from lowest to highest:

1. Provider operating recommendation for the active `auth_tier`.
2. Process environment or working-directory `.env` defaults:
   `RIVRETRIEVE_MAX_QUOTA_WAIT` and `RIVRETRIEVE_MAX_IN_FLIGHT`.
3. Global fields on `RequestPolicy`.
4. Per-service entries in `RequestPolicy.services[service_id]`
   (`ServicePolicyOverride`).
5. A direct `max_quota_wait` argument passed to `fetch`, `download`, or
   `policy`.

Passing `None` at any layer inherits the lower layer's value. For
`max_quota_wait`, passing `math.inf` (or `"inf"` or `"unbounded"` in
`RIVRETRIEVE_MAX_QUOTA_WAIT`) overrides a finite lower-layer cap back to
unbounded waiting.

## Inspect policies offline

Pass a provider identifier to inspect its services. When a provider supports
both anonymous and keyed access (such as `us_usgs`), setting its optional
credential in the process environment or working-directory `.env` switches
`rr.policy(...)` and retrieval automatically from `anonymous` to `keyed` (see
[Supplied credentials](usage.md#supplied-credentials)). Pass `auth_tier`
explicitly so offline inspection does not depend on whether local `.env`
credentials are present:

```python
import rivretrieve as rr

effective = rr.policy("us_usgs", auth_tier="keyed")
waterdata = effective.service("us_usgs.waterdata")

print(waterdata.batch_size, waterdata.page_size, waterdata.max_in_flight)
# 50 50000 4

print(waterdata.settings["page_size"].basis.value)
# established_publisher_restriction
```

`RequestPolicy` overrides operating recommendations within hard publisher
bounds, and records `caller_preference` as the resulting basis:

```python
constrained = rr.policy(
    "us_usgs",
    policy=rr.RequestPolicy(max_in_flight=2, minimum_interval_seconds=0.5),
    auth_tier="keyed",
)
limited = constrained.service("us_usgs.waterdata")

print(limited.max_in_flight, limited.minimum_interval_seconds, limited.settings["max_in_flight"].basis.value)
# 2 0.5 caller_preference
```

Call `to_polars()` on an `EffectivePolicy` to inspect all resolved settings and
quota rules as a flat Polars table without exposing secrets:

```python
import polars as pl

quotas = rr.policy("lt_lhmt").to_polars().filter(pl.col("kind") == "quota")

for row in quotas.select("name", "value", "basis").iter_rows():
    print(row)
# ('ip_minute', '180/60s', 'established_publisher_restriction')
# ('ip_day', '20000/86400s', 'established_publisher_restriction')
```

Callers who hold an agency-granted higher quota on a keyed account can declare
an explicit `AccountQuotaAllowance` using the service and rule identifiers from
`rr.policy(...)`:

```python
higher_allowance = rr.policy(
    "us_usgs",
    policy=rr.RequestPolicy(
        account_allowances=(
            rr.AccountQuotaAllowance(
                service_id="us_usgs.waterdata",
                rule_id="keyed_hourly",
                max_attempts=5000,
                period_seconds=3600.0,
                reason="Agency-granted higher USGS API key allowance",
            ),
        ),
    ),
    auth_tier="keyed",
)
quota = higher_allowance.service("us_usgs.waterdata").quotas[0]

print(quota.max_attempts, quota.basis.value, quota.account_allowance_applied)
# 5000 account_allowance True
```

## Coordination, waiting, and failure codes

Coordination is process-local. Within one Python process, RivRetrieve shares
host and account pacing across live retrieval, bulk downloads, observation
recording, and maintained capture commands. It does not persist usage across
process restarts and cannot observe requests sent by other processes or machines
sharing an IP address or account.

By default, `max_quota_wait` is unbounded (`None`) for all known-reset quotas,
including declared rolling-window limits and HTTP 429 `Retry-After` responses.
Small interactive requests run at their normal pace, while archive-scale
retrievals wait across quota windows so every series completes. Waiting remains
interruptible with `KeyboardInterrupt`.

When a quota pause lasts 5 seconds or longer, RivRetrieve emits one `WARNING`
message per pause episode per service on the `rivretrieve.quota` logger. The
message states the service identifier, the quota rule or `Retry-After` reason,
the expected wait duration, and the remaining `max_quota_wait` allowance when a
finite cap is set. Unconfigured terminal and Jupyter sessions print that line to
`stderr`; scripts and applications can capture or silence it with standard
Python logging (for example,
`logging.getLogger("rivretrieve").setLevel(logging.ERROR)`).

Policy and quota failures use distinct codes and exceptions:

- **`PolicyViolationError`:** raised before execution when caller configuration
  attempts to relax an established publisher restriction or correctness bound,
  or supplies an inapplicable `AccountQuotaAllowance`.
- **`QUOTA_WAIT_EXCEEDED`:** reported when a finite `max_quota_wait` cap is set
  and a required wait exceeds the remaining allowance. Affected requests stop
  according to `on_issue`, while already completed requests stay in the result.
- **`QUOTA_EXHAUSTED`:** reported immediately when a publisher exhausts quota
  without a known reset time (such as an HTTP 429 response with no `Retry-After`
  header on a service whose reset timing is unknown, or exhausted
  `X-RateLimit-Remaining` headers), regardless of `max_quota_wait`.

## Shared transport defaults

Across all 59 built-in services, the following transport defaults are uniform
and omitted from the per-service table below:

- `timeout_seconds`: `60.0` s per HTTP attempt.
- `max_attempts`: `3` total attempts per replay-safe request, using
  `backoff_seconds=(1.0, 2.0)` s between retries.
- `max_retry_delay_seconds`: `60.0` s cap on non-429 retry delays (HTTP 429
  `Retry-After` waits follow `max_quota_wait`).
- `max_pending_results`: `8` completed worker responses buffered in memory.
- `max_quota_wait_seconds`: `None` (unbounded for known-reset quotas).

Streaming defaults for bulk downloads differ on six services:
`stream_read_timeout_seconds` is `120.0` s on `ca_eccc.hydat`,
`cl_dga.mop_bulk`, `de_nrw.opengeodata_nrw`, `es_cedex.cedex_portal`,
`it_umbria.ckan_bulk`, and `pl_imgw.danepubliczne` (`60.0` s elsewhere), and
`stream_chunk_bytes` is `262,144` bytes on `ca_eccc.hydat`, `cl_dga.mop_bulk`,
`de_nrw.opengeodata_nrw`, `es_cedex.cedex_portal`, and `it_umbria.ckan_bulk`
(`65,536` bytes elsewhere).

Header-guided rate-limit feedback (`rate_limit_feedback`) is currently declared
only by `us_usgs.waterdata`, which reads `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, and `Retry-After` (USGS does not publish a reset
timestamp header).

## Policies by provider

The table below is generated offline from the built-in provider declarations
and checked on every documentation build. Untagged values are RivRetrieve
operating recommendations (`operating_recommendation`). Tags identify hard
limits that `RequestPolicy` cannot relax: `(publisher)` marks an
`established_publisher_restriction`, and `(correctness)` marks a
`correctness_bound`. `none` means no limit or quota is declared for that
column.

<!-- service-policies:start -->
| Provider | Service | Tier | Operations | Min interval | Concurrency | Batch / page / window | Quotas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [`ar_ina`](providers/ar_ina.md) | `ar_ina.alerta5` | public | `observations`, `lookup` | 0.5 s | 2 | none | none |
| [`ar_snih`](providers/ar_snih.md) | `ar_snih.portal` | public | `observations`, `catalogue_capture` | 0.5 s | 2 | none | none |
| [`at_ehyd`](providers/at_ehyd.md) | `at_ehyd.ehyd` | public | `observations`, `lookup` | 0.5 s | 2 | none | none |
| [`au_bom`](providers/au_bom.md) | `au_bom.kiwis` | public | `observations`, `lookup` | 0.25 s | 2 | batch 20 | none |
| [`ba_fhmzbih`](providers/ba_fhmzbih.md) | `ba_fhmzbih.vodostaji` | public | `observations`, `lookup` | 0.25 s | 4 | none | none |
| [`be_hic`](providers/be_hic.md) | `be_hic.kiwis` | public | `observations`, `lookup` | 1 s | 1 | none | none |
| [`be_vmm`](providers/be_vmm.md) | `be_vmm.kiwis` | public | `observations`, `lookup` | 1 s | 1 | none | none |
| [`be_wal`](providers/be_wal.md) | `be_wal.kiwis` | public | `observations`, `lookup` | 0.25 s | 2 | none | none |
| [`bg_nimh`](providers/bg_nimh.md) | `bg_nimh.opendata` | public | `observations`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`br_ana`](providers/br_ana.md) | `br_ana.hidroweb` | keyed | `observations`, `auth_exchange` | 0.5 s | 2 | window 366 d (publisher) | none |
| [`ca_eccc`](providers/ca_eccc.md) | `ca_eccc.hydat` | public | `bulk_probe`, `bulk_download` | 0.1 s | 4 | none | none |
| [`ca_eccc`](providers/ca_eccc.md) | `ca_eccc.msc_geomet` | public | `catalogue_capture` | 0.25 s | 2 | page 1,000 | none |
| [`ch_foen`](providers/ch_foen.md) | `ch_foen.bafu_graphql` | public | `observations`, `catalogue_capture` | 0.1 s | 4 | page max 10,000 (publisher) | 500 / 5 min per IP, rolling (publisher) |
| [`cl_dga`](providers/cl_dga.md) | `cl_dga.mop_bulk` | public | `bulk_download` | 0.25 s | 2 | none | none |
| [`co_ideam`](providers/co_ideam.md) | `co_ideam.s3_csv` | public | `observations` | 0.1 s | 4 | none | none |
| [`cz_chmi`](providers/cz_chmi.md) | `cz_chmi.opendata` | public | `observations`, `catalogue_capture` | 0.1 s | 4 | none | none |
| [`de_bayern`](providers/de_bayern.md) | `de_bayern.gkd` | public | `observations`, `catalogue_capture` | 1 s | 1 | none | none |
| [`de_berlin`](providers/de_berlin.md) | `de_berlin.wasserportal_berlin` | public | `observations`, `catalogue_capture` | 1 s | 1 | none | none |
| [`de_bw`](providers/de_bw.md) | `de_bw.udo` | public | `observations`, `catalogue_capture` | 1 s | 1 | none | none |
| [`de_niwis`](providers/de_niwis.md) | `de_niwis.api` | public | `observations`, `catalogue_capture` | 0.5 s | 2 | window 14,000 d (correctness max 14,999 d) | none |
| [`de_nrw`](providers/de_nrw.md) | `de_nrw.opengeodata_nrw` | public | `bulk_index`, `bulk_download`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`de_pegelonline`](providers/de_pegelonline.md) | `de_pegelonline.rest_v2` | public | `observations` | 0.25 s | 2 | none | none |
| [`de_rlp`](providers/de_rlp.md) | `de_rlp.restdienste` | public | `observations`, `catalogue_capture` | 1 s | 1 | none | none |
| [`de_sh`](providers/de_sh.md) | `de_sh.hsi` | public | `observations` | 1 s | 1 | none | none |
| [`de_sh`](providers/de_sh.md) | `de_sh.opendata` | public | `catalogue_capture` | 10.5 s (publisher min 10 s) | 1 | none | none |
| [`dk_vanda`](providers/dk_vanda.md) | `dk_vanda.vanda` | public | `observations` | 0.25 s | 2 | none | none |
| [`ee_est`](providers/ee_est.md) | `ee_est.estmodel` | public | `observations` | 0.2 s | 4 | window 25 y | none |
| [`ee_est`](providers/ee_est.md) | `ee_est.keskkonnaandmed` | public | `observations`, `lookup` | 0.25 s | 2 | page max 20,000 (publisher); window 365 d | none |
| [`es_aca`](providers/es_aca.md) | `es_aca.socrata` | public | `observations`, `catalogue_capture` | 1.15 s (publisher min 1 s) | 1 | none | none |
| [`es_aca`](providers/es_aca.md) | `es_aca.sig_wfs` | public | `catalogue_capture` | 1.15 s | 1 | none | none |
| [`es_cedex`](providers/es_cedex.md) | `es_cedex.cedex_portal` | public | `bulk_index`, `bulk_download`, `catalogue_capture` | 0.5 s | 2 | none | none |
| [`fi_syke`](providers/fi_syke.md) | `fi_syke.odata` | public | `observations` | 0.25 s | 2 | page 500 (correctness) | none |
| [`fr_hubeau`](providers/fr_hubeau.md) | `fr_hubeau.api` | public | `observations` | 0.2 s | 4 | batch 50; page 2,500 (publisher max 20,000) | none |
| [`fr_hydroportail`](providers/fr_hydroportail.md) | `fr_hydroportail.ajax` | public | `observations` | 0.5 s | 2 | window 1,000 d | none |
| [`ie_opw`](providers/ie_opw.md) | `ie_opw.hydro_data` | public | `observations` | 1 s | 1 | none | none |
| [`il_iwa`](providers/il_iwa.md) | `il_iwa.data_gov_il` | public | `observations`, `lookup`, `catalogue_capture` | 1 s | 1 | batch 25; page 10,000 | none |
| [`is_imo`](providers/is_imo.md) | `is_imo.wiskiweb` | public | `observations`, `lookup`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`it_arpae`](providers/it_arpae.md) | `it_arpae.eve_rest` | public | `observations`, `lookup` | 0.25 s | 2 | none | none |
| [`it_arpae`](providers/it_arpae.md) | `it_arpae.dati_simc` | public | `observations` | 0.5 s | 2 | none | none |
| [`it_arpae`](providers/it_arpae.md) | `it_arpae.rt_data` | public | `observations`, `lookup` | 0.5 s | 2 | none | none |
| [`it_bolzano`](providers/it_bolzano.md) | `it_bolzano.meteo_v1` | public | `observations`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`it_lombardia`](providers/it_lombardia.md) | `it_lombardia.socrata` | anonymous | `observations`, `catalogue_capture` | 1.15 s (publisher min 1 s) | 1 | batch 25; page 50,000 | unpublished per IP (publisher) |
| [`it_lombardia`](providers/it_lombardia.md) | `it_lombardia.socrata` | keyed | `observations`, `catalogue_capture` | 1 s (publisher) | 2 | batch 25; page 50,000 | unpublished per account (publisher) |
| [`it_piemonte`](providers/it_piemonte.md) | `it_piemonte.meteoidro` | public | `observations`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`it_piemonte`](providers/it_piemonte.md) | `it_piemonte.rischi_naturali` | public | `observations`, `catalogue_capture` | 0.25 s | 2 | none | none |
| [`it_piemonte`](providers/it_piemonte.md) | `it_piemonte.webgis_flora` | public | `observations`, `catalogue_capture` | 0.5 s | 2 | none | none |
| [`it_sir`](providers/it_sir.md) | `it_sir.portal` | public | `observations`, `catalogue_capture` | 1.25 s | 1 | none | none |
| [`it_sir`](providers/it_sir.md) | `it_sir.geoserver` | public | `catalogue_capture` | 1.25 s | 1 | none | none |
| [`it_umbria`](providers/it_umbria.md) | `it_umbria.ckan_bulk` | public | `bulk_index`, `bulk_download` | 0.5 s | 2 | none | none |
| [`lt_lhmt`](providers/lt_lhmt.md) | `lt_lhmt.meteo_lt` | public | `observations`, `catalogue_capture` | 0.35 s | 2 | none | 180 / min per IP, rolling (publisher); 20,000 / day per IP, rolling (publisher) |
| [`lv_lvgmc`](providers/lv_lvgmc.md) | `lv_lvgmc.datagovlv_ckan` | public | `observations` | 0.25 s | 2 | none | none |
| [`nl_rws`](providers/nl_rws.md) | `nl_rws.ddapi20` | public | `observations` | 1 s | 1 | none | none |
| [`no_nve`](providers/no_nve.md) | `no_nve.hydapi` | keyed | `observations`, `lookup`, `catalogue_capture` | 0.25 s | 2 | batch 25 | none |
| [`pe_senamhi`](providers/pe_senamhi.md) | `pe_senamhi.api` | public | `observations` | 1 s (publisher) | 1 (publisher) | none | none |
| [`pl_imgw`](providers/pl_imgw.md) | `pl_imgw.danepubliczne` | public | `bulk_index`, `bulk_download` | 0.1 s | 4 | none | none |
| [`se_smhi`](providers/se_smhi.md) | `se_smhi.hydroobs` | public | `observations`, `catalogue_capture` | 1 s | 1 | none | none |
| [`si_arso`](providers/si_arso.md) | `si_arso.hidarhiv` | public | `observations` | 0.25 s | 2 | none | none |
| [`si_arso`](providers/si_arso.md) | `si_arso.amp` | public | `observations` | 0.25 s | 2 | none | none |
| [`th_thaiwater`](providers/th_thaiwater.md) | `th_thaiwater.api_v3` | public | `observations`, `catalogue_capture` | 0.25 s | 2 | window 365 d | none |
| [`uk_ea`](providers/uk_ea.md) | `uk_ea.hydrology` | public | `observations`, `lookup`, `catalogue_capture` | 1 s | 1 | none | none |
| [`uk_nrfa`](providers/uk_nrfa.md) | `uk_nrfa.ws` | public | `observations`, `lookup` | 0.25 s | 2 | none | none |
| [`us_usgs`](providers/us_usgs.md) | `us_usgs.waterdata` | anonymous | `observations`, `catalogue_capture` | 0.5 s | 1 | batch 50; page 50,000 (publisher) | unpublished per IP (publisher) |
| [`us_usgs`](providers/us_usgs.md) | `us_usgs.waterdata` | keyed | `observations`, `catalogue_capture` | 0.1 s | 4 | batch 50; page 50,000 (publisher) | 1,000 / h per account, header-guided (publisher) |
| [`za_iucma`](providers/za_iucma.md) | `za_iucma.waterdss` | public | `observations` | 0.5 s | 2 | none | none |
<!-- service-policies:end -->

See the [API reference](reference.md#policy) for `policy`, `RequestPolicy`,
`ServicePolicyOverride`, `AccountQuotaAllowance`, and returned policy types.
