# Sweden: SMHI Hydrological Observations (`se_smhi`) — user documentation

Write the complete user-facing provider guide for Sweden *Sveriges
meteorologiska och hydrologiska institut* (`SMHI`) Hydrological Observations
(`se_smhi`) on `port/se-smhi` under
[Effort #1490](https://github.com/RivRetrieve/RivRetrieve/issues/1490) and
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)), update
documentation indices, regenerate the coverage map so Sweden displays as
implemented, and add automated offline and recorded documentation tests.
Completing the documentation updates, coverage-map regeneration, and tests
described here completes `#1490`; publishing this vision alone does not.

Follow [Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation)
and [docs/AGENTS.md](../../docs/AGENTS.md). Target `port/se-smhi` as the base
branch (**never `main`**). Keep `#870` unchecked (`- [ ] 🚧`) until Step 8
merges `port/se-smhi` into `main`. No changes to `RivRetrieve/verification-evidence`
are required: the opening retrieval example reuses the retained Step 1/4 capture
already bound under `maintenance/observations/se_smhi/retrieval`.

## Established context

Build on the completed [Step 1 access record (#1484)](2026-12-21-se-smhi-source-scope-and-access.md),
[Step 2 Format v4 station catalogue (#1485)](2026-12-21-se-smhi-station-catalogue-and-metadata.md),
[Step 3 series identity and physical meaning (#1486)](2026-12-21-se-smhi-series-identity-and-physical-meaning.md),
[Step 4 retrieval behavior (#1487)](2026-12-21-se-smhi-retrieval-behavior.md),
[Step 5 provider integration (#1488)](2026-12-21-se-smhi-provider-integration.md),
and [Step 6 verification (#1489)](2026-12-22-se-smhi-verification.md) at
`port/se-smhi` revision `19f36975249715271943de2dc7f66392ac61f818` and
`RivRetrieve/verification-evidence` `main` revision
`57748a85e67ce0c51e6a149a1f297aeb7cbb9872`.

`mkdocs.yml`, `README.md`, `docs/scripts/coverage_map.py`,
`docs/station-metadata.md`, `docs/request-policies.md`, and
`docs/_generated/reference-tables.md` are already synced for `se_smhi` (`878`
stations across `2,012` station-product pairs: `697` daily discharge, `458`
15-minute discharge, `681` monthly discharge, `176` historical river water
temperature; `297` active and `581` inactive stations in the `2026-12-21`
snapshot). However, `docs/providers/se_smhi.md` is still the Step 2
catalogue-only stub, `docs/README.md` omits Sweden from its provider list, and
`docs/assets/coverage-map.png` still shades Sweden as *Coming soon*.

## Deliverables

### 1. Complete user-facing provider guide (`docs/providers/se_smhi.md`)

Replace the Step 2 catalogue-only stub in `docs/providers/se_smhi.md` with a
complete user guide following the shared provider-page layout verbatim and
obeying all prose rules in `docs/AGENTS.md` (factual explanatory voice, zero em
dashes `\u2014`, no rhetorical contrastive negation, no internal `product_id`,
`result.outcomes`, or verification-diary leakage):

1. **Opening summary table:**
   - Keep the exact shared rows (`Provider`, `Country`, `Published by`,
     `Read from`, `Quantities`, `Stations in the catalogue`, `Station metadata`,
     `Credentials`, `Request policy`, `Licence stated by SMHI`,
     `Agency documentation`).
   - Update `Stations in the catalogue` to remove the stale Step 2
     catalogue-only phrasing (`878` river stations across `2,012`
     station-product pairs; availability depends on station, product, and period).
   - Keep the `Station metadata` row linking to
     `../station-metadata.md#fields-by-provider`, and the `Request policy` row
     stating no published numeric rate limit with `rr.policy("se_smhi")` and
     `[Policies by provider](../request-policies.md#policies-by-provider)`.
2. **Verified opening practical example:**
   - Demonstrate live daily discharge retrieval for station **`2357` (*ABISKO*)**
     over `2024-01-01` to `2024-01-05` (`cache="bypass"`, `frequency="P1D"`),
     checked both live against SMHI and against the retained
     `se-smhi-p1-s2357-ca-csv` capture in `maintenance/observations/se_smhi/retrieval`.
   - Print preview rows (`time`, `time_zone`, `value`, `unit`, `quality` via
     `result.to_polars(annotations=True)`), row count (`5`), and
     `[(issue.severity, issue.code) for issue in result.issues]`
     (`"[('info', 'provenance.citation_not_established')]"`), matching other
     provider guides where `citation` is `null`.
   - Explain clearly that `provenance.citation_not_established` is an expected
     informational notice because SMHI publishes CC BY 4.0 SE attribution
     guidance without a single verbatim citation string (it does not indicate a
     transport, parsing, or data error), and state that a successful five-day
     example does not establish continuous coverage.
3. **Who measures, and who publishes:**
   - Explain SMHI's role as Sweden's national hydrological agency, open
     credential-free access, integer station identifiers stored as strings
     (e.g., `"2357"`, `"364"`), and the network scope: `878` river stations
     (`297` active, `581` inactive in the `2026-12-21` snapshot; historical
     records reaching back to `1851` on long-running daily/monthly gauges such
     as `20039` *FÄGGEBY E NORSLUND*, `1946` on historical water temperature,
     and `1967` on populated 15-minute gauges).
   - Explicitly note excluded SMHI HydroObs parameters: parameter `3`
     (*Vattenstånd*, 10 large lakes) and snow/ice parameters `5`–`9`.
4. **What you can retrieve:**
   - Use the exact shared table header verbatim:
     ```markdown
     | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
     ```
   - List all four admitted products (`discharge` param `1` *Vattenföring (Dygn)*
     `P1D`, `discharge` param `2` *Vattenföring (15 min)* `PT15M`, `discharge`
     param `10` *Vattenföring (Månad)* `P1M`, `temperature` param `4`
     *Vattendragstemperatur* `P1D`) with `Statistic = Unknown` (SMHI does not
     publish a uniform aggregation statistic across the historical record),
     source units `m³/s` / `°C`, and returned units `m3/s` / `degC` (no numeric
     unit conversion).
   - State clearly that `variant` is `null` across all four products (select by
     `quantity` and `frequency`, e.g., `frequency="P1D"`, `"PT15M"`, or `"P1M"`),
     and note that river water temperature (`quantity="temperature"`) is a
     historical dataset (`1946`–`2003`, `176` stations, all inactive). Refer to
     products in plain hydrological terms or by public filters throughout
     `docs/providers/se_smhi.md`, keeping internal `product_id` strings
     (`discharge_daily`, `discharge_15min`, `discharge_monthly`,
     `water_temperature`) out of user-facing prose.
5. **Selecting and inspecting series:**
   - Include a concise offline selection and metadata code block using
     `rr.find`, `rr.pick`, `rr.series`, `rr.metadata`, and
     `rr.metadata_fields("se_smhi")`.
6. **Station metadata and coordinates:**
   - Keep prose short and focused on material hydrological caveats rather than
     duplicating the auto-generated field glossary in `docs/station-metadata.md`:
     - Coordinates are `EPSG:4326` across all `878` stations; six inactive
       stations where SMHI's listing publishes `(0.0, 0.0)` and CSV headers
       leave coordinates blank have `latitude` and `longitude` masked to `null`
       (while retaining `crs="EPSG:4326"`).
     - `drainage_area_km2` (`catchmentSize`, `km2`) masks SMHI sentinels
       (`-9999.0` on `203` stations and `0.0` on station `90050`) to `null`.
     - `catchmentName` is Sweden's main river basin (*huvudavrinningsområde*),
       not necessarily the local river at the gauge (`water_body_name` stays
       unmapped).
     - Gauge elevation is not published (`elevation_m` and `elevation_datum`
       stay unmapped).
     - `owner="-"` is preserved verbatim on the `176` historical temperature
       stations where SMHI publishes no owner name.
   - Direct readers to `rr.metadata_fields("se_smhi")` and
     `../station-metadata.md#fields-by-provider`.
7. **Time, annotations, rolling updates, and missing data:**
   - Explain time zones and `rr.to_utc(...)`:
     - `discharge_daily` (`1`) and `water_temperature` (`4`): fixed Swedish
       summer time (`+02:00` year-round; `YYYY-MM-DD 00:00:00`, i.e., `22:00 UTC`
       the previous day); `rr.to_utc(...)` shifts cleanly to UTC.
     - `discharge_15min` (`2`): UTC (`+00:00`, start-of-step timestamps, 96
       steps/day across Swedish spring and autumn DST transitions).
     - `discharge_monthly` (`10`): bare `YYYY-MM` labels placed at the first of
       the month with `time_zone="unknown"` (`rr.to_utc(...)` refuses rather
       than assuming an offset).
   - Document the `se_smhi.quality` observation annotation (`quality`: `"G"`
     controlled and approved, `"Y"` roughly controlled / suspect or aggregated,
     `"O"` uncontrolled), preserved verbatim without filtering or ranking, and
     how to project it with `result.to_polars(annotations=True)`.
   - Explain SMHI's multi-period feeds accurately by product: historical queries
     fetch `corrected-archive` only; recent 15-minute discharge queries
     automatically reconcile `corrected-archive`, `latest-day`, and
     `latest-hour` (preferring archive over rolling rows on overlap); recent
     daily discharge queries reconcile `corrected-archive` and `latest-day`
     only; and monthly discharge and historical water-temperature queries read
     `corrected-archive` only.
   - Explain missing data, empty responses, and caching:
     - SMHI omits missing timestamps rather than emitting null rows; RivRetrieve
       never fabricates missing rows.
     - Some catalogued `discharge_15min` stations (for example `1702`, `1969`,
       and `90038`) currently serve valid header-only `0`-row archives;
       RivRetrieve returns zero rows with an unresolved outcome rather than
       claiming confirmed absence.
     - Recommend `cache="reuse"` for repeated queries inside already-fetched
       spans so settled archive data reuses local storage with zero repeated
       downloads, honoring SMHI's fair-use guidance. Do not repeat RivRetrieve's
       internal pacing defaults (`minimum_interval_seconds`, `max_in_flight`);
       link to `../request-policies.md` and `rr.policy("se_smhi")`.
8. **Terms and citation:**
   - State SMHI's published licence verbatim (`Creative commons Erkännande 4.0 SE`,
     CC BY 4.0 SE: attribute SMHI and indicate changes) and note that
     `provider.json` leaves `citation` as `null` because SMHI publishes no
     prescribed verbatim citation string (explaining `provenance.citation_not_established`).
   - Provide a clearly labeled **Suggested citation** (distinguished from
     SMHI's own wording) recommending SMHI attribution, station identifier,
     parameter, requested period, and retrieval date.
9. **Sources:**
   - List the checked official SMHI HydroObs documentation, terms, data policy,
     and CC BY 4.0 SE links, note the catalogue snapshot date (`2026-12-21`) and
     live-checked example date (`2026-12-22`), and link the private verification
     archive (`https://github.com/RivRetrieve/verification-evidence#readme`)
     without exposing private verification internals or E-STREAMS data.

### 2. Documentation index & coverage map

- **`docs/README.md`:** Add `- [Sweden: SMHI](providers/se_smhi.md)`
  alphabetically between Slovenia and Switzerland.
- **`docs/assets/coverage-map.png`:** Regenerate via
  `docs/scripts/coverage_map.py --out docs/assets/coverage-map.png` and visually
  verify that Sweden renders in solid teal (*Implemented*).

### 3. Automated documentation verification (`tests/test_se_smhi_documentation.py`)

Add `tests/test_se_smhi_documentation.py` (mirroring
`tests/test_si_arso_documentation.py`):

- **Offline test:** Verifies no em dashes (`\u2014`) in `docs/providers/se_smhi.md`,
  valid Python syntax in all fenced blocks, no internal tokens (`product_id`,
  `result.outcomes`, `discharge_daily`, `discharge_15min`, `discharge_monthly`,
  `water_temperature`), exact `"What you can retrieve"` table header and row
  parity against the packaged `se_smhi` catalogue (products, quantities,
  frequencies, statistics, units, time zones, null `variant`), offline
  selection/metadata snippet execution with sockets blocked, catalogue count
  accuracy (`878` stations, `297` active / `581` inactive via
  `rr.metadata(all_smhi, extra=True)`, `6` null-coordinate stations with
  `crs="EPSG:4326"`, `204` null drainage areas, `2,012` series), links present
  in `docs/README.md`, `mkdocs.yml`, and `docs/station-metadata.md`, and the
  Sweden provider table row in `README.md`.
- **Recorded example test:** Marked
  `@pytest.mark.recorded("maintenance/observations/se_smhi/retrieval")`,
  replaying `se-smhi-p1-s2357-ca-csv` through the opening code block of
  `docs/providers/se_smhi.md` and asserting exact printed stdout parity,
  expected `provenance.citation_not_established` issue, verbatim
  `"Creative commons Erkännande 4.0 SE"` licence on `result.provenance.license`,
  and clean `rr.to_utc(result)` conversion (`+02:00` → `+00:00`).

## Explicit exclusions & deferred steps

- Do **not** rebase or align `port/se-smhi` with `main`, open the final PR into
  `main`, tick `#870`, or start [Step 8 (#1491)](https://github.com/RivRetrieve/RivRetrieve/issues/1491).
- Do **not** add new collections or PRs in `RivRetrieve/verification-evidence`.
- Do **not** include private E-STREAMS files, personal paths, or internal
  verification logs in public docs.

## Verification & acceptance criteria

1. Opening example in `docs/providers/se_smhi.md` is verified live against SMHI
   on `2026-12-22` AND matches retained capture output verbatim in
   `tests/test_se_smhi_documentation.py`.
2. `ruff format --check`, `ruff check`, `ty check` (on `se_smhi` and new test),
   `docs/scripts/metadata_fields.py --check`, and `scripts/generate_reference.py --check`
   pass.
3. Offline tests pass: `tests/test_se_smhi_documentation.py` (`--logic-only`),
   `tests/test_documentation.py`, and `tests/test_coverage_map.py`.
4. `docs/assets/coverage-map.png` is visually verified showing Sweden as
   *Implemented*.
5. Controlled `verify.py` passes (`"status": "passed"`) on
   `tests/test_se_smhi_documentation.py` against the exact reviewed commit and
   `RivRetrieve/verification-evidence` `main`, with ephemeral `verify.py`
   subdirectories immediately pruned after log inspection.
6. Independent read-only PR review returns `APPROVED`, CI passes,
   `closingIssuesReferences == []`, PR squash-merges cleanly into `port/se-smhi`,
   target branch verifies, disposable worktree is removed, and `#1490` is closed
   (`COMPLETED`) while `#870` stays `- [ ] 🚧`.
