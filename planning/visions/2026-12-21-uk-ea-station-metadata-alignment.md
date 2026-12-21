# uk_ea station metadata alignment

Move `uk_ea` to the station metadata format now used on `main`, and publish the
Environment Agency (EA) station fields that the earlier format could not hold.
`main` stores a fixed set of shared columns plus each agency's own columns under
their original names (format v4). `port/uk-ea` still uses the earlier format, so
it cannot merge into `main`, and it leaves out opening dates, identifiers and
station condition notes. Retrieval of readings stays exactly as it is.

This is the `uk_ea` part of
[#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432). That issue also
covers seven other ports, so **this vision does not complete it: leave #1432
open** and post a short completion comment there instead. The redesign
belongs to [#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) and
the port to [#346](https://github.com/RivRetrieve/RivRetrieve/issues/346). The
decisions below were confirmed in a `grill-me` discussion of #1432 on
21 December 2026.

Follow the station metadata rules in `main`'s
[provider-port guide](https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata)
(the copy on `port/uk-ea` predates them), the
[evidence guide](../../docs/maintenance/evidence.md), and
`docs/station-metadata-review.md` in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
archive.

## Starting point

- `port/uk-ea` is at `f6d48038`, 20 commits behind `main` at `ffd3f7fa`. A trial
  merge conflicts in 12 files, all documentation and tests.
- `uk_ea` declares three `MetadataField` entries in `origins.py`, and
  `station_metadata.py` leaves a name unpublished where a station has several.
- The native table keeps only a count when a station has several names, and holds
  none of the extra fields below. It must be rebuilt from the retained listing.
- The archive has no `declarations/uk_ea/station_metadata.json`. The earlier
  review is embedded in `declarations/uk_ea/catalogue.json` as
  `station_metadata_review`; replace it rather than keeping both. Archive code
  that expects the earlier state must change with it:
  `tests/test_station_metadata_review.py` (`IN_FLIGHT_PORTS`),
  `verification/uk_ea/catalogue.py` (the name-count columns) and
  `tests/source/test_uk_ea_catalogue.py`.

Counts below come from the retained 19 December 2026 listing
(`uk-ea-stations-listing-full`), for the 2,984 stations in the catalogue.

## Settled decisions

**Publish these fields under their EA names:**

| Field | Stations with a value | Stations with several |
|---|---|---|
| `label` | 2,984 | 1 |
| `riverName` | 2,759 | 83 |
| `dateOpened` | 2,983 | 0 |
| `dateClosed` | 47 | 1 |
| `stationGuid` | 2,984 | 1 |
| `wiskiID` | 2,984 | 2 |
| `stationReference` | 2,238 | 0 |
| `RLOIid` | 1,805 | 52 |
| `nrfaStationID` | 850 | 0 |
| `colocatedStation` | 217 | 45 |
| `status` | 2,984 | 59 |
| `statusReason` | 105 | 0 |
| `dataQualityMessage` | 17 | 0 |

- **Several values.** A field with several values at any station is a list
  column, including at stations with only one value. Keep every published
  value. Never choose, join or drop one.
- **Shared columns.** `label` fills `station_name` and `riverName` fills
  `water_body_name` only where EA publishes exactly one value; otherwise the
  shared column is null. `catchmentArea` (731 stations, km²) fills
  `drainage_area_km2`. Elevation and its datum stay null, because EA publishes
  no elevation for these stations.
- **`status`** is a list of EA's labels, for example
  `["Suspended", "Level Suspended"]`. EA publishes each status as a web
  identifier with a label. Each identifier has exactly one label in the listing,
  so leaving out the identifiers loses nothing. EA's reference mentions only
  active, suspended and closed, so do not explain "Level Suspended" or "Flow
  Suspended" beyond their labels.
- **Order.** Keep list values in the order EA publishes them, without implying
  that the order means anything.
- **Condition fields go out of date.** `status`, `statusReason` and
  `dataQualityMessage` describe the station on 19 December 2026. State that date
  in each of the three column descriptions and in the station metadata notice.
  They are information only: they must not filter stations or affect fetching.
  RivRetrieve has no agreed schedule for refreshing packaged catalogues, and the
  maintainer accepted publishing them with that known.
- **Withhold these fields**, with reasons in the archive declaration:
  `rloiStationLink` and `nrfaStationURL` only repeat `RLOIid` and
  `nrfaStationID` as web addresses, and `easting` and `northing` repeat the
  station's position in a second form. Also record `type` and `observedProperty`
  as withheld, because they repeat what the station-products already say.
- **Reuse the 19 December listing.** Do not make a new capture. Published
  stations, coordinates, products, station-products and series must be the same
  after the rebuild, so any difference there signals a mistake.

EA's retained Hydrology API reference has a definition for all 13 fields. Follow
the guide's rule for descriptions: summarise what EA documents and add no
guesses. The snapshot date is RivRetrieve's own fact and is
required either way.

## Branches and delivery

- **Start by merging current `main` into the port**, through a reviewed pull request
  to `port/uk-ea`. This replaces the "do not merge `main`" rule in the
  [integration vision](2026-12-21-uk-ea-provider-integration.md), which applied
  only to that Effort. The merge and the `uk_ea` change will need to share
  one pull request: `main` has removed the shared metadata functions that
  `uk_ea` imports, so the merge alone would break it.
- **Do not merge the port into `main`.** That waits for Thiago's explicit
  approval in [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598).
- Keep merge history. Do not squash a pull request whose catalogue provenance
  refers to its own commits.
- Archive changes go through their own reviewed pull request. Published
  provenance must refer to merged archive revisions.
- Keep the behaviour that both sides added when resolving conflicts, including
  `main`'s newer providers and the `uk_ea` retrieval tests.

## Observable completion

- `rr.metadata` returns the shared columns for `uk_ea`, and with `extra=True`
  the agreed EA columns. `rr.metadata_fields("uk_ea")` describes them.
- Tests against the retained listing show that every published value survives,
  that absent values stay null, and that the counts in the table above hold.
- A comparison with the catalogue at `f6d48038` shows that stations,
  coordinates, products, station-products and series are unchanged.
- The retrieval, series and public API tests from Steps 3 to 5 pass without
  weakened assertions, and `uk_ea` acquisition code is unchanged unless the
  merge requires otherwise.
- The archive holds the v4 review declaration with its bindings, and its
  `uk_ea` source tests check the new format.
- `uv run pytest --logic-only`, formatting, lint, type checks,
  `uv run python docs/scripts/metadata_fields.py --check`, the generated
  reference check and controlled verification pass against reviewed revisions,
  and again on the merged `port/uk-ea`. Report unavailable mandatory evidence as
  blocked.
- Public text is accurate: the station metadata notice, the `uk_ea` entries in
  `docs/station-metadata.md`, provider counts after the merge, and any statement
  that several names are left unpublished.
- The private research record `research/uk-ea-source-access.md` describes the
  result and closes the multi-valued and extra-field items in its handoff table.
  The comment on #1432 hands over to
  [#588](https://github.com/RivRetrieve/RivRetrieve/issues/588).

## Not included

- the full provider page ([#585](https://github.com/RivRetrieve/RivRetrieve/issues/585));
- completed-port verification and the CAMELS-GB comparison (#588);
- the other ports in #1432, and metadata audits of providers already on `main`;
- a policy or mechanism for refreshing catalogues, which affects every provider;
- the shared cache bug [#1483](https://github.com/RivRetrieve/RivRetrieve/issues/1483).

Exact column types, description wording, how `colocatedStation` links are
represented, module layout and conflict resolution are left to the implementer.
If the shared format cannot hold a required field faithfully, raise a dedicated
shared-engine issue rather than hiding a rule in provider code. Return to the
maintainer if evidence would reopen a settled decision.
