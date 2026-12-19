# uk_ea station catalogue and metadata

Establish Step 2 of the `uk_ea` port: a reproducible catalogue builder and
packaged catalogue that support offline discovery of the agreed scope. Verified
implementation of this vision completes
[Effort #591](https://github.com/RivRetrieve/RivRetrieve/issues/591); publishing
the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582).

Follow [Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
the [evidence guide](../../docs/maintenance/evidence.md) and the
[Step 1 vision](2026-12-18-uk-ea-source-scope-and-access.md). Work on
`port/uk-ea` and target it with every pull request for this Effort. Do not merge
provider code into `main`; that waits for final review
([#598](https://github.com/RivRetrieve/RivRetrieve/issues/598)).

The decisions below were confirmed in a `grill-me` discussion of #591 on
19 December 2026. Counts come from a live research read of
`/hydrology/id/stations.json?_limit=20000` that day (9,545 stations). That read
was not retained as evidence. Rebuild every count from retained acquisitions.

## Starting point

Continue the private research record `research/uk-ea-source-access.md` in the
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
archive. Do not start another record. Its handoff table lists the open
questions this Effort answers. Step 1 retained small examples in collection
`uk_ea-access-2026-12-18-v1`. That collection includes the API reference
(`uk-ea-hydrology-reference`) and the `waterflow`, `level` and `temperature`
measure inventories. It holds no full station listing.

The station listing is the main input. Each station record lists its own
`measures`, each with `@id`, `parameter`, `period` and `valueStatistic`. The
listing therefore states which products each station publishes.

## Scope change from Step 1

Drop **Measured water temperature** (`observationType` Measured; 1,948
series). Record it in the research record as published but out of scope, with
the reasons:

- every one of its sites is typed `WaterQualityStation`, never
  `RiverStation`, and none carries `riverName`;
- the same sites carry dissolved oxygen, pH, conductivity and other
  water-quality measures;
- 1,791 are closed, and many labels name sewage works, canals, drains, landfill
  or quarry outfalls.

The source gives no way to show which sites are river gauges. **Qualified
water temperature stays in scope**: 41 stations, all typed `RiverStation`. Each
publishes 15-minute and daily mean, minimum and maximum series. Flow and river
level are unchanged from Step 1.

## Station universe and identity

- **Membership:** every station in the listing with at least one in-scope
  measure: flow, river level in `m`, or Qualified temperature. Status
  (Active, Suspended, Closed) does not filter membership. The live read gave
  2,984 stations: 2,878 Active, 47 Closed and 59 Suspended.
- **Selecting measures:** identify in-scope measures from published fields
  (`parameter`, `period`, `valueStatistic`, `unitName`, `observationType`).
  The measure inventories carry the fields that the embedded station
  `measures` lack. Retain the listing and the inventories it needs in the same
  acquisition batch. If an embedded measure cannot be classified from a
  retained inventory, fail the build. Never drop or guess it. Do not classify
  measures by pattern-matching notation strings.
- **`station_id`:** the station's `notation`, exactly as published. It is
  unique across the listing, and every measure `@id` starts with it.
  - The reference says the SUID (`stationGuid`) is not always unique. Such
    stations use a composite notation: the SUID plus a disambiguator,
    typically a WISKI identifier.
  - The live read had 115 such stations, in groups such as Loudsmill,
    Loudsmill Combined and Loudsmill Fishpass, or Upton Mill and Upton Mill
    Total. Each is its own station. Never merge stations or treat them as
    equivalent.
  - `stationGuid` and `colocatedStation` are published links only.
- **Station-product associations:** come only from each station's own
  `measures` list. Never match by name or proximity. Each published measure
  is its own source series, keyed by its `@id`. On 19 December 2026 no
  station listed two in-scope measures for the same parameter, period and
  statistic. If a later listing does, fail the build and take the case to
  #592 rather than merging or choosing between them.

## Availability

Every in-scope station-product is `unknown`. The `availability_reason` says
that EA lists the measure for the station and that readings were not checked.
`published_record_start_date` and `published_record_end_date` stay null.
Set `last_catalogue_check` to the retrieval date of the retained listing.

- Use neither `available` nor `unavailable`. A listing does not show that
  readings exist. On 18 December 2026, 34 of the 41 listed Qualified
  daily-mean temperature measures returned no `latest` reading. Probing every
  measure was considered and deferred. Checked readings may come later, as a
  catalogue-wide change.
- Station-level `dateOpened` and `dateClosed` describe stations, not products.
  Do not use them as product record bounds.

## Coordinates

Map `lat` and `long` to `latitude` and `longitude`, and publish
`crs = "unknown"`. The API reference defines neither `lat`/`long` nor
`easting`/`northing` ("No definition found"). One in-scope station has no
coordinates (`32f5b1ea-29f7-4d6c-b473-a9e5da0e59d1_U30028`, Banks Road), and
they stay null.

Record two checks in the research record as supporting context. Neither one
certifies a CRS:

- Converting the published British National Grid `easting`/`northing`
  (EPSG:27700) to WGS84 reproduces `lat`/`long` within about 1–2 m for all
  9,544 stations with coordinates. Read as OSGB36 geographic coordinates
  instead, the median offset is about 110 m.
- For the 851 stations with `nrfaStationID`, the median distance to the NRFA
  position, an established EPSG:4326 coordinate, is 1.4 m. 617 are within 5 m
  and 798 within 25 m. Thorpe Lakes (`nrfaStationID` `39042`) lies 86 km from
  its NRFA position. Record that as published, without interpreting it.

Draft a short question asking the EA which reference system `lat`/`long` use,
and keep it with the research record. **Do not send it without explicit
maintainer authorization.** Adopt a CRS only from an EA statement, retained
under the evidence rules.

## Descriptive metadata

Use only the existing shared roles:

- **Station name:** `label`.
- **Water body name:** `riverName`.
- **Several published values:** one in-scope station publishes two labels
  (`Beach's Mill`, `Beach'S Mill`). 83 publish more than one `riverName`, for
  example `Afon Tanat` and `River Tanat`.
  - The shared metadata path accepts exactly one native string per station
    and field, so it cannot keep every value.
  - At those stations, publish no value for that role. Never pick, join or
    encode the values.
  - Do not change shared metadata code, and do not split values across
    `source_scope` partitions.
  - Record the gap and the affected stations in the research record. Include
    it in the #602 comment as a case for multi-valued fields.
- **Drainage area:** `catchmentArea`, in km², as the reference defines it
  ("Area of the catchment related to this sampling point in km^2"). 731
  stations carry it, all of them flow stations. Missing values stay missing.
- **Elevation:** none. The reference defines `datum` as "the datum level for
  the measurement point on OS datum", but no in-scope station carries it; it
  appears only on groundwater sites.

Leave these fields out of the catalogue, because no shared column holds them:
status, `statusReason`, `dataQualityMessage`, `dateOpened`, `dateClosed`,
`stationGuid`, `wiskiID`, `RLOIid`, `rloiStationLink`, `stationReference`,
`nrfaStationID`, `nrfaStationURL` and `colocatedStation`. Record them in the
research record as EA candidates for provider-specific station metadata.
Comment on [#602](https://github.com/RivRetrieve/RivRetrieve/issues/602) with
the field names and the multi-valued name case only. This Effort does not wait for #602.

## Products

Product rows must not claim more than earlier Efforts have established.
[Step 3 (#592)](https://github.com/RivRetrieve/RivRetrieve/issues/592) owns
temporal support, day definition, time zone and level datum. Facts it has not
yet established stay `unknown` in the product table, as other providers do;
never give them provisional values. Quantity and source unit are established
by Step 1 and the measure inventories. As in the Ireland EPA port, frequency
and statistic are Step 3 facts under the provider-port guide. They stay
`unknown` here even though EA publishes `period` and `valueStatistic`. Products
are told apart by `product_id` and `native_id`, and #592 adopts those facts
later.

## Inputs and build

- **Retained originals only:** the build reads retained originals and makes
  no live calls. Follow the selection-driven builder and origins pattern named
  in the guide (for example `dk_vanda`).
- **New acquisitions:** take a full station listing, and any fresher
  measure inventories the build needs, through the archive's normal intake.
  Use serial anonymous HTTPS with one request in flight.
- **Scratch reads:** the 19 December research reads are not evidence. Do
  not admit or cite them.
- **Licence and attribution:** `provider.json` licence and attribution follow
  the catalogue provenance rules. Quote only from retained recordings, under
  the verbatim rule.

## Completion evidence

- **Tracker:** update the `uk_ea` note on the provider ports tracker
  ([#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) to #591.
  Fetch the latest body first and change only that line.
- **Builder and catalogue:** the builder and packaged catalogue are on
  `port/uk-ea` through a reviewed pull request.
  - They rebuild reproducibly from the retained inputs.
  - `uk_ea` is enrolled in the shared rebuild in
    `tests/test_catalogue_origin_certification.py`, as the
    [testing guide](../../docs/maintenance/testing.md) describes.
  - `uv run pytest --logic-only` passes.
  - Merge that pull request with a merge commit, never a squash, because
    catalogue provenance pins branch commits.
- **Research record:**
  - its scope section reflects the Measured temperature narrowing;
  - it gains a Step 2 section with the field mappings, coverage limits, the
    coordinate checks, the drafted EA question and the #602 candidates;
  - its handoff table is updated.
  Give the archive commit or PR.
- **Public record:** #591 has a safe closing summary without original
  evidence, and #602 has the field-name comment.
