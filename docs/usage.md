# Usage

[Documentation index](README.md) · [API reference](reference.md)

Search for series by what they measure, download their data, and check the results.
Run these examples in order in one Python session. Searches work offline, but
downloads need network access. The displayed observations come from recorded source
responses, which can differ from a current live response.

## Find stations

A **provider** publishes observations. A **station** identifies a monitoring site
within that provider. Keep station identifiers as strings so leading zeros survive.
A **source series** is a separately published record at a station.

Start with discharge, then narrow to established daily means at one USGS gauge:

```python
import rivretrieve as rr

# Start with discharge, then ask for established daily means.
discharge = rr.find(provider="usgs_nwis", quantity="discharge")

daily_gauges = rr.pick(discharge, frequency="P1D", statistic="mean")

chosen_gauges = rr.pick(daily_gauges, station=["07374000"])

print(rr.series(chosen_gauges).select("station_id").unique().rows())

# Output:
# [('07374000',)]

print(rr.series(chosen_gauges).select("variant", "description").rows())

# Output:
# [('c9d823a2491f4b639656a11b35a7625d', None)]
```

`find` and `pick` accept the library-wide
[supported physical query values](reference.md#supported-physical-query-values)
for quantity, frequency and statistic, including when filtering a fetched result.
`quantity` and `statistic` matching is exact and case-sensitive. For example, use
`quantity="temperature"`, not `"water temperature"`, and `statistic="mean"`, not
`"average"`. `frequency` uses positive whole-number ISO 8601 durations in three
disjoint families (`PT...H`/`M`/`S`, `P...W`/`D`, and `P...Y`/`M`), reduced to
the largest exact single unit within each family (`PT60M` matches `PT1H`, and
`P7D` matches `P1W`, while calendar `P1D` remains distinct from elapsed `PT24H`).
Unsupported or non-canonical values such as legacy `"daily"` or cross-family
combinations raise `ValueError`, even with `on_issue="ignore"`. No alias or
spelling correction is applied across families.

A supported request can still have no known matches at the selected provider or
station. Conflicting valid filters also leave an empty selection. If `fetch`
refuses an empty selection, its `EmptySelectionError` includes the combined physical
filters. Its reason is `no_match` when absence is established, or
`unresolved_inventory` when the catalogue cannot settle the request. The combined
request does not establish that one filter alone caused the empty selection.

Quantity, frequency, statistic and other physical facts can be known independently.
An explicit filter matches only established matching facts. For example, Swiss
FOEN archive discharge includes published daily means, which match a daily-mean
search. The separate recent raw feed has unknown frequency and statistic, so a
discharge search can include it while a daily-mean search excludes it.
A service's update cadence does not establish the time span represented by a value.
RivRetrieve uses published daily means rather than calculating them.

`rr.series(selection)` shows known identities and their physical facts. Its
`<fact>_state` and `<fact>_evidence` columns distinguish known facts from source
silence or facts that have not been established. A null description means no
source description was recorded. The USGS variant above is a publisher series ID.

The packaged catalogue is a snapshot, not an exhaustive historical inventory.
Retrieval can discover additional matching identities. When physical filters are
given, `find` pushes them down while scanning the packaged Parquet tables and
retains only matching series and their station locations. `pick` narrows an
existing selection's scope in memory without re-scanning Parquet tables;
`rr.series(picked)` reflects the narrowed scope. When only `provider` or
`station` is given to `find`, all known series for those stations stay in the
selection. Unless narrowed by `variant` or `series_id`, a selection retains
every matching supported identity; RivRetrieve does not choose a preferred series
or infer a quality ranking.

### Inspect station metadata

```python
stations = rr.metadata(chosen_gauges)
print(stations.select("station_id", "station_name").rows())

# Output:
# [('07374000', 'Mississippi River at Baton Rouge, LA')]

source_attributes = rr.metadata(chosen_gauges, view="source")
```

The station table contains names and coordinates with their CRS, plus lists of
water-body, drainage-area and elevation fields. When the provider gives a gauge no
name, or several different names, the summary name is null. The source view
preserves names and separate drainage-area fields with exact values, units where
established, and explicit absence states. Both views work offline. The
[column table](station-metadata.md#columns-at-a-glance) lists what to expect, and
[station metadata](station-metadata.md) explains how to interpret it.

### Save a selection

Use a bundle to retain the selection's filters, identities, physical facts and
the provider `catalogue_provenance_sha256` fingerprint in bundle format version 6
(pass `include_provenance=True` when you also want to archive the full Profile 3
catalogue provenance tables inside the bundle):

```python
from pathlib import Path

selection_path = Path("selection.rrbundle")
selection_path.write_bytes(rr.to_bundle(chosen_gauges))
restored_gauges = rr.from_bundle(selection_path.read_bytes())

print(rr.series(restored_gauges).select("station_id").unique().rows())

# Output:
# [('07374000',)]
```

For custom table filtering, inspect `rr.series(selection)` and pass the selected
identifiers back to `pick`. An observation or selection frame alone is not a
lossless export; `from_frame` refuses bare frames. Export bundles from retired
format versions (version 5 and earlier) are refused on import and must be
re-exported from a current selection or result.

## Retrieve and inspect results

```python
result = rr.fetch(chosen_gauges, start="2023-01-01", end="2023-01-01")

print(result.data.select("station_id", "value").rows())

# Output:
# [('07374000', 10562.183778816001)]

print(result.issues)

# Output:
# ()
```

### Series inspection and result views

`result.data` is a Polars table. Discharge uses cubic meters per second, stage metres and water
temperature degrees Celsius. The original unit remains in `source_unit`.
Inspect the source facts and outcomes as well as the numeric values:

```python
print(result.data.select("source_unit", "unit", "time_zone").unique().rows())

# Output:
# [('ft^3/s', 'm3/s', 'unknown')]

returned_series = rr.series(result)

print([(item.station_id, item.status.value) for item in result.outcomes])

# Output:
# [('07374000', 'success')]

# Keep identity and reason when investigating unsuccessful or empty requests.
outcome_details = [
    (item.station_id, item.series_id, item.requested_selector, item.status.value, item.reason)
    for item in result.outcomes
]
```

A null value is a published row without a numeric value. An absent row says nothing
by itself about why data are missing. Outcomes distinguish `success`, `empty`,
`failed`, `unsupported`, `unresolved` and `no_match`. A successful empty series has
no rows; it is different from a failed request. `unresolved` means availability
cannot be established; `no_match` means the evidence establishes that nothing matches.

`rr.series(result)` includes response-discovered identities and outcomes, even for
series with no observations. An outcome without a concrete identity has
`series_id=None`; its requested selector, station, route and reason still matter.
The inspection table includes these outcomes with null identity and fact columns.
Counting observation rows alone misses entirely empty or failed requested gauges.

`result.supporting_outcomes` contains original acquisition records needed to
interpret the returned inventories. For example, an inventory can still refer to
an earlier failed acquisition after a later retrieval succeeds. That earlier
failure remains in `supporting_outcomes`, separate from active `outcomes`, and
does not trigger issue policy. `pick` and bundle exports preserve this evidence.

`pick(result, ...)` filters a result without another request. Original issues,
receipts and provenance remain available and may describe the broader request.
Save the complete result when that context matters:

```python
result_path = Path("result.rrbundle")
result_path.write_bytes(rr.to_bundle(result))
restored_result = rr.from_bundle(result_path.read_bytes())

print(restored_result.data.height, len(restored_result.issues))

# Output:
# 1 0
```

`fetch` accepts one provider. For a selection spanning providers,
`fetch_by_provider` returns separate results keyed by provider.
See the [API reference](reference.md) for returned fields and export methods.

### Source annotations

`result.data` keeps its ten canonical columns without interpreting publisher flags.
Providers that declare source annotations attach them alongside the result with
plain Polars types. Use `rr.annotations(result)` to list each attached field's
scope, schema, Polars dtype, row count, description and reference URL, and use
`annotations=` on `to_polars`, `to_pandas`, or `rr.series` to project them:

```python
print(rr.annotations(result).select("schema", "name", "dtype").rows())

# Output:
# [('usgs_nwis.daily', 'approval_status', 'String'), ('usgs_nwis.daily', 'qualifier', 'List(String)')]

print(result.to_polars(annotations=True).select("station_id", "approval_status", "qualifier").rows())

# Output:
# [('07374000', 'Approved', None)]
```

Pass `annotations=True`, a single field name, or a list of field names to
`result.to_polars(...)` or `result.to_pandas(...)` for observation-grain fields.
Use `rr.series(result, annotations=...)` to join non-identity series-grain
attributes by `series_id`. Call `rr.annotations(result, schema=...)` to read
one declared schema table directly without cross-route null padding, including
any unmeasured source slots marked `measured=False`. Annotations stay attached
across `pick`, `to_utc`, offline cache reuse, manual `cache="refresh"`, and
`.rrbundle` exports.

### When an agency publishes more than one version

Brazil's ANA publishes `bruto` (raw) and `consistido` (quality-checked) daily records.
ANA performs that checking, not RivRetrieve. RivRetrieve does not determine which
record suits a study. Inspect both, then optionally narrow the selection:

```python
brazil = rr.find(
    provider="br_ana", station="15400000", quantity="stage", frequency="P1D", statistic="mean"
)

print(sorted(rr.series(brazil)["variant"].to_list()))

# Output:
# ['bruto', 'consistido']

consistido = rr.pick(brazil, variant="consistido")
```

Set `ANA_IDENTIFICADOR` and `ANA_SENHA` before these downloads; see
[supplied credentials](#supplied-credentials). A source may not have observations
for both versions in every period.

```python
brazil_result = rr.fetch(brazil, start="2020-01-10", end="2020-01-20")

print(sorted(rr.series(brazil_result)["variant"].to_list()))

# Output:
# ['bruto', 'consistido']

consistido_result = rr.fetch(consistido, start="2020-01-10", end="2020-01-20")

print(sorted(rr.series(consistido_result)["variant"].to_list()))

# Output:
# ['consistido']
```

Requesting an unlisted variant can leave availability unresolved when the inventory
is incomplete. RivRetrieve retains the restriction and reports an issue rather
than substituting a known series. Contradictory restrictions instead establish no match.

### Time labels and request windows

`start` and `end` use source wall-clock labels, not UTC instants. Both endpoints
are included. Use ISO date strings, naive ISO datetime strings or naive Python
`datetime` objects. A date-only end includes the date's final instant. Omitting
`end` uses the caller machine's current local date. `start` is required.

Daily calendar labels use whole-date clipping. For established start-labelled
calendar periods with a fixed calendar zone, bounds use that calendar while
returned timestamps remain unchanged. Monthly and yearly timestamp-labelled
series preserve explicit datetime clock bounds. For a UTC+1 calendar with UTC
start labels, a February 2025 date request includes `2025-01-31T23:00` and
excludes `2025-02-28T23:00`, which labels March 1. Year-and-month source labels
without a day of month (such as Chile's monthly discharge archive) select by
calendar-month overlap instead, while timestamped series with unknown calendar
support retain source-timestamp clipping.

Read `time` together with `time_zone`. An `unknown` zone supplies no basis for UTC
conversion. The function `to_utc(result)` requires established zones for every row and
raises an error otherwise, including for the USGS daily result above. Its returned `time` remains
naive, paired with `time_zone="+00:00"`. Converting labels does not establish a
daily aggregation definition. Equal units do not establish equal day definitions,
a water-level datum or scientific comparability. Source quality judgements remain
uninterpreted.

### Issues

Inspect `result.issues` even when rows return. Independent series can succeed while
another fails. The default `on_issue="warn"` emits warnings and returns the result;
`"ignore"` keeps issues without notifications; `"raise"` raises `IssuePolicyError`
for warning or error issues. Informational issues remain available under every policy.

HTTP 404 normally produces a warning issue. A provider-defined no-observations
response in request padding outside the requested interval can be ignored without
an issue. Other unsuccessful statuses, rejected credentials and exhausted transport
retries produce error issues. An all-failed request can return an empty frame with
issues and outcomes. Broken internal contracts raise regardless of issue policy.
Invalid windows and missing required credentials also raise.

Safe-to-repeat requests get up to three attempts for transient failures by default,
with service-declared pacing and retry delays of one and two seconds. For
non-429 responses, valid `Retry-After` guidance can extend each retry wait up to
`max_retry_delay_seconds` (60 seconds by default); longer non-429 retry delays
stop the request. Declared rolling-window quotas and HTTP 429 `Retry-After`
cooldowns follow `max_quota_wait`, which defaults to unbounded (`None`) so large
downloads pause and complete without failing partway. Each attempt enforces a
60-second connect/read timeout by default as an attempt deadline. Permanent TLS,
protocol and decoding failures raise or record a failure without retrying. GET, HEAD
and the established read-only Swiss archive query qualify as safe to repeat; arbitrary
POST requests run once. Invalid caller configuration that violates an established
restriction raises `PolicyViolationError` before execution. When you set a finite
`max_quota_wait` cap and a known-reset quota wait exceeds that allowance, the
affected requests stop early and raise or record a bounded failure according to
`on_issue`. See
[Request policies and rate limits](#request-policies-and-rate-limits) and the
[API reference](reference.md) for policy configuration and retained failure details.

## Supplied credentials

Norway (`no_nve`) requires `NVE_API_KEY`; Brazil (`br_ana`) requires
`ANA_IDENTIFICADOR` and `ANA_SENHA`. Set values in the process environment or a
working-directory `.env` file. Environment values take precedence; a blank value
counts as missing. Keep secrets out of scripts and version control.
[.env.example](../.env.example) lists the required names.

`providers()` reports required variable names and whether they are present; it does
not establish that an agency accepts them. Required credentials are checked even
for cache reads. Mixed-provider requests check all selected providers before any
retrieval starts.

## Request policies and rate limits

Publisher access rules resolve through three policy layers before requests start:

1. **Established publisher restrictions and correctness bounds** declared per service
   (for example, USGS `page_size=50000`, which `RequestPolicy` cannot widen).
2. **Operating recommendations** for conservative default pacing, `batch_size`, and
   `max_in_flight` concurrency when upstream bounds are partial or unconfirmed.
3. **Caller preferences** supplied through `RequestPolicy` (global fields or per-service
   `ServicePolicyOverride` entries), `AccountQuotaAllowance`, or environment defaults
   `RIVRETRIEVE_MAX_QUOTA_WAIT` and `RIVRETRIEVE_MAX_IN_FLIGHT`.

Inspect effective defaults, units, and quota rules offline with `rivretrieve.policy`:

```python
effective = rr.policy("usgs_nwis", auth_tier="keyed")
waterdata = effective.service("usgs_nwis.waterdata")
print(waterdata.batch_size, waterdata.page_size, waterdata.max_in_flight)

# Output:
# 50 50000 4

constrained = rr.policy(
    "usgs_nwis",
    policy=rr.RequestPolicy(max_in_flight=2, minimum_interval_seconds=0.5),
    auth_tier="keyed",
)
limited = constrained.service("usgs_nwis.waterdata")
print(limited.max_in_flight, limited.minimum_interval_seconds, limited.settings["max_in_flight"].basis.value)

# Output:
# 2 0.5 caller_preference
```

Coordination shares host and account pacing within one Python process across live
retrieval, bulk downloads, and maintained capture commands without cross-process state.
By default, `max_quota_wait` is unbounded (`None`) for all known-reset quotas,
including declared rolling-window limits and HTTP 429 `Retry-After` responses.
Small interactive requests keep their normal burst speed, while archive-scale
downloads wait across quota windows so every series completes. When a quota pause
reaches 5 seconds or longer, RivRetrieve emits one `WARNING` log message per pause
episode per service on the `rivretrieve.quota` logger, stating the service, quota
rule or `Retry-After` reason, expected wait duration, and remaining
`max_quota_wait` allowance if a finite cap is set. Unconfigured terminal and
Jupyter sessions print that line to `stderr`; applications and scripts can capture
or silence it with standard Python `logging` (for example,
`logging.getLogger("rivretrieve").setLevel(logging.ERROR)`). Waiting remains
interruptible with `KeyboardInterrupt`.

You can set an explicit finite `max_quota_wait` cap in seconds when you prefer
calls to fail fast rather than wait through long quota windows. Policy precedence runs
from lowest to highest: provider operating recommendation, `RIVRETRIEVE_MAX_QUOTA_WAIT`
in the process environment or `.env`, `RequestPolicy.max_quota_wait`,
`ServicePolicyOverride.max_quota_wait`, and a direct `max_quota_wait` call argument.
Passing `None` at any layer inherits the lower layer's setting. Passing `math.inf`
(or `"inf"` / `"unbounded"` in `RIVRETRIEVE_MAX_QUOTA_WAIT`) overrides a lower
finite cap back to unbounded. When a required wait exceeds a finite `max_quota_wait`
cap, affected requests fail with `QUOTA_WAIT_EXCEEDED` while already completed
requests stay in the result. When a publisher exhausts quota without a known reset
time (such as an HTTP 429 response with no `Retry-After` on a service whose reset
timing is unknown, or exhausted `X-RateLimit-Remaining` headers), RivRetrieve
fails immediately with `QUOTA_EXHAUSTED` regardless of `max_quota_wait`. Attempts
to override hard publisher restrictions raise `PolicyViolationError`. Callers who
hold an agency-granted higher keyed limit can declare an explicit
`AccountQuotaAllowance` in `RequestPolicy`.

## Cache and bulk downloads

Live retrieval defaults to `cache="bypass"`, which neither reads nor writes the
observation cache. Choose `"reuse"` to reuse covered requests, or `"refresh"` to
replace the requested interval with the source's current successful answer:

```python
cached_result = rr.fetch(chosen_gauges, start="2023-01-01", end="2023-01-01", cache="reuse")
status = rr.cache_status("usgs_nwis")

print(status.exists)

# Output:
# True
```

Reuse is decided separately for each station and access route. A covered route can
be reused while another is fetched. Coverage needs both the matching series inventory
and successful retrieval for the requested interval. Cached `consistido` data alone
cannot answer a request for both Brazilian versions. An uncovered route fetches its
full requested scope with normal source padding, not only the missing dates.

A successful empty answer can cover an interval; a failed request cannot.
Reuse returns the saved answer, which may differ from the source today. Refresh
can return fewer rows or none. If a series fails, older cached observations can
remain alongside new issues, with their original retrieval time. A later successful
answer replaces failures only for the identity, physical facts and interval it
establishes. After full recovery, reuse does not repeat the superseded failure.
Rolling snapshots replace matching observation keys; missing keys in a new snapshot
do not establish an empty historical interval.

Local reads check current metadata and the saved byte identities of candidate
product/year files before using their observations. They decode the row groups
needed for the requested stations, source series, physical facts and dates.
Stations and routes in one request share preparation. This avoids a national
observation audit for each small request. Metadata inspection still depends on
store size, and checking a selected file reads all its bytes. Damage confined to
unselected observation bytes can remain undiscovered until a relevant read or
complete audit. When a complete cache is copied to another directory or machine
so its local file identities change, the first local read, status check, audit
or update verifies every saved file and observation against the original seal
and records the new local file witnesses in `integrity.json`. Later reads use
the normal selective check.

Set `RIVRETRIEVE_CACHE_DIR` to override the platform's user cache directory.
The following operations make no source request:

- `cache_status(provider)` checks stored metadata and reports committed data,
  interrupted work, cleanup residue and active ownership separately. It does not
  read every observation byte unless a copied store's local file witnesses need
  initial verification.
- `audit_cache(provider)` checks every saved file and observation. A returned
  `CacheAuditResult` identifies the generation checked and reports partition, row
  and byte counts. Missing or damaged data raises an error. This local check does
  not repeat certification against original publisher artifacts.
- `recover_cache(provider)` validates committed data and finishes recognized
  interrupted work. It returns the resulting status and actions. It refuses an
  active writer or ambiguous state rather than guessing which data to restore.
- `clear_cache(provider)` deletes that provider's store and recognized interrupted
  work, including preserved downloads. This is destructive consent. It leaves the
  small coordination file used to prevent conflicting local operations.

For example, after an interrupted preparation:

```python
recovery_status = rr.cache_status("ca_eccc")
unfinished_paths = recovery_status.interrupted_paths
cleanup_paths = recovery_status.cleanup_paths

recovery = rr.recover_cache("ca_eccc")
actions_taken = recovery.actions
resulting_status = recovery.status
```

A first installation can have unfinished work without any committed observations.
Its status is `interrupted`, not `absent`. Recovery discards that uncommitted stage.
During replacement, the previous committed store remains identifiable. After the
new store is committed, failed cleanup does not undo it. A
`StorePostCommitCleanupError` retains the initiating error, cleanup errors,
authoritative path and remaining paths. Inspect the status before retrying.

The guarantee covers local process interruption while the operating system and
filesystem continue running. Concurrent reading during replacement, distributed
coordination and host or power failure are not covered. The configured cache root
may be a symlink; managed provider directories and store contents must not be.
Clear removes terminal managed symlinks without following their targets and never
removes unrelated siblings. Local observation stores from retired format
revisions (compiled revisions below 12 and accumulated revisions below 11) are
refused on access; run `clear_cache(provider)` for live caches or
`download(provider)` for compiled stores to rebuild in the current format.

Canada (`ca_eccc`), Chile (`cl_dga`) and Poland (`pl_imgw`) read compiled stores from bulk downloads.
Without a store, retrieval returns an empty result and an issue. Use
`download(provider)` to authorize the national download, which can require substantial
bandwidth and disk space. Both `bypass` and `reuse` read these stores; `refresh`
raises. Use `download` to replace a store. Chilean and Polish daily archive series have no
established archive-wide statistic, so they do not match an explicit mean-statistic filter.

### S3-compatible object storage

Set `RIVRETRIEVE_CACHE_DIR` to an `s3://bucket` or `s3://bucket/prefix` URI to store
and reuse the observation cache directly in S3 or S3-compatible object storage. No
extra package installation is needed. Configure the endpoint, region and access
keys in the process environment or a working-directory `.env` file:

```ini
RIVRETRIEVE_CACHE_DIR="s3://hydro-archive/rivretrieve"
RIVRETRIEVE_S3_ENDPOINT_URL="https://fsn1.your-objectstorage.com"
RIVRETRIEVE_S3_REGION="fsn1"
AWS_ACCESS_KEY_ID="your-access-key"
AWS_SECRET_ACCESS_KEY="your-secret-key"
```

Standard AWS variable names (`AWS_ENDPOINT_URL_S3`, `AWS_ENDPOINT_URL`, `AWS_REGION`,
`AWS_DEFAULT_REGION` and `AWS_SESSION_TOKEN`) and `RIVRETRIEVE_S3_*` equivalents are
also accepted, with `RIVRETRIEVE_S3_*` taking precedence. Once configured, normal
retrieval and cache inspection use the bucket without requiring a persistent local
cache copy:

```python
result = rr.fetch(
    chosen_gauges,
    start="2023-01-01",
    end="2023-01-31",
    cache="reuse",
)

status = rr.cache_status("usgs_nwis")
print(status.store, status.exists)

# Output:
# s3://hydro-archive/rivretrieve/usgs_nwis/store True
```

## Provenance

```python
print(result.provenance.provider_id, result.provenance.source)

# Output:
# usgs_nwis live

# Inspect the resolved scope and original source-call records.
request_scope = result.provenance.request
source_calls = result.provenance.calls_made
```

Provenance records request scope, applicable source calls, source terms and cache
context. Returned calls support observations, successful empty answers, applicable
diagnostics or inventory evidence. An inventory retains its original scope and
members, so its dependencies can include evidence beyond the selected rows.
All calls made during the current fetch remain, including attempts outside the requested dates needed for source access, while calls from earlier acquisitions are limited to evidence relevant to the request.

`requested_at` is the local invocation time. `retrieved_at` is the latest known
original acquisition time among the returned calls, whether the result is fresh,
held or mixed. Reuse does not create a new publisher acquisition. If none of the
returned calls establishes a time, `retrieved_at` remains `None`. Individual calls,
outcomes and `served_intervals` retain their original acquisition times and
unknowns. An acquisition keeps its original window and observation keys even
when only part of it contributes held rows. Older and newer acquisitions can
therefore mention the same key in a mixed result. Use `result.data` for the
selected answer; acquisition records do not define one-to-one row ownership.
A source issue's count still describes its acquisition, not a new count
over selected rows. Failed requests can leave no payload origin.

### Catalogue provenance and archival bundles

Discovery selections and `result.provenance` carry each provider's
`catalogue_provenance_sha256` fingerprint rather than parsing archival lineage
on every search. Call `rr.provenance(provider)` when you want the validated
Profile 3 catalogue evidence tables, and pass `include_provenance=True` to
`rr.to_bundle(...)` when archiving a selection or result bundle for
self-contained offline inspection with `rr.bundle_provenance(...)`:

```python
catalogue_evidence = rr.provenance("usgs_nwis")
archival_bundle = rr.to_bundle(chosen_gauges, include_provenance=True)
archived_evidence = rr.bundle_provenance(archival_bundle)

print(
    catalogue_evidence.header.provider_id,
    bool(chosen_gauges.catalogue_provenance_sha256["usgs_nwis"]),
    archived_evidence["usgs_nwis"].header.provider_id,
    rr.bundle_provenance(selection_path.read_bytes()),
)

# Output:
# usgs_nwis True usgs_nwis {}
```

The same `catalogue_provenance_sha256` fingerprint and `include_provenance=True`
option apply to observation results (`result.provenance.catalogue_provenance_sha256`
and `rr.to_bundle(result, include_provenance=True)`).

## Receipts (optional)

Request receipts to inspect source material, such as values before conversion:

```python
receipt_result = rr.fetch(
    chosen_gauges, start="2023-01-01", end="2023-01-01", receipts=True
)

print([entry.authorship.value for entry in receipt_result.receipts.entries])

# Output:
# ['publisher_payload']
```

`publisher_payload` contains bytes handed to the parser. `store_excerpt` contains
cached rows encoded as Parquet by RivRetrieve, not original publisher bytes.
Receipts can include extra rows and native units; they are not a complete
reproducibility archive. Without `receipts=True`, the receipt entries are empty.
See the [receipt reference](reference.md#receipts) for fields and content.

## Maps

For spatial exploration, use the [station map](map.md) or `map(selection)`
with the optional `map` extra. Catalogue descriptions are available offline through
`describe(provider)`; see [catalogue evidence](catalogue-evidence.md).
