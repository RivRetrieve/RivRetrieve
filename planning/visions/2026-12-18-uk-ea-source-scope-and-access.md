# uk_ea source, scope and access

Complete [Effort #589](https://github.com/RivRetrieve/RivRetrieve/issues/589):
an evidence-backed source, scope and access baseline for the Environment Agency
(England) provider, `uk_ea`. The Effort covers the continuing private research
record, retained genuine examples and the recorded scope. It does not cover
provider implementation. Verified completion of this vision completes #589;
publishing the vision alone does not.

The port belongs to [#346](https://github.com/RivRetrieve/RivRetrieve/issues/346),
with shared UK context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582).
Follow [provider-port step 1](../../docs/maintenance/provider-ports.md#1-source-scope-and-access) and the
[evidence guide](../../docs/maintenance/evidence.md). Keep all port work on
`port/uk-ea` until the final review
([#598](https://github.com/RivRetrieve/RivRetrieve/issues/598)) approves a merge
into `main`. The scope decisions were confirmed in the
[#589 discussion](https://github.com/RivRetrieve/RivRetrieve/issues/589#issuecomment-7847174372)
on 18 December 2026.

## Settled scope

`uk_ea` reads the Environment Agency **Hydrology API**
(`https://environment.data.gov.uk/hydrology`, documented at `/hydrology/doc/reference`)
on demand, as a `LiveStages` provider. The service holds quality-controlled
history and recent data that runs a few days behind real time. It is not a
real-time feed. On 18 December 2026, the 15-minute flow series at Felsted
(station `bf679fd0-8d8f-4815-a569-ec798d81f324`) ran from 1979-10-02 to
2026-12-13. Its daily mean ended later, at 2026-12-16, with `quality`
`Unchecked` and `completeness` `Incomplete`. Record this gap for #586 and #592
without interpreting it.

`uk_ea` stays separate from `uk_nrfa`, as settled on #582. Overlapping records
are never stitched together or treated as equivalent. EA's `nrfaStationID`
values are kept only as published cross-references.

Include each of these source-published products as its own series. Never
derive one from another:

| Quantity | Products | Unit | `observationType` | Series (18 Dec 2026) |
|---|---|---|---|---|
| Flow | daily mean, min and max (`period` 86400); 15-minute instantaneous (900) | m3/s | Qualified | 1,106 each |
| River level | daily min and max (86400); 15-minute instantaneous (900) | m | Qualified | 2,638 each |
| Water temperature | 15-minute instantaneous (900); daily mean, min and max (86400) | °C | Qualified | 41 each |
| Water temperature | instantaneous (`period` 900, `periodName` `sub-daily`) | °C | Measured | 1,948 |

- **No daily-mean level exists anywhere in the service.** If a user asks for
  one, report it as not published. Never compute it from the 15-minute or
  daily min/max values.
- **Water temperature keeps `observationType` as part of each series'
  identity.** The Qualified and Measured series are different publications.
  Neither is a preferred version of the other, and RivRetrieve must not judge
  quality on the source's behalf. Including the Measured series is
  provisional: the catalogue Effort can narrow it if those sites can't be
  shown to be river sites. Many are water-quality monitoring locations.
- The counts above come from one live `/hydrology/id/measures` inventory. They
  describe what is published, not the station catalogue or non-empty
  observations. The September research on #346 counted 1,103 flow series and 16
daily temperature series each for mean and min, with no daily max. Record these
as dated changes. Keep `period` and `periodName` exactly as published.

### Excluded

Record these in the research record as published but out of scope:

- **Rainfall:** 15-minute and daily totals.
- **Groundwater:** every `level` measure in `mAOD`, both `Groundwater Dipped`
  (no period) and `Groundwater Logged` (sub-daily).
- **Other water-quality parameters:** dissolved oxygen, pH, conductivity,
  turbidity, ammonium, nitrate, chlorophyll, blue-green algae, fDOM and
  salinity.
- **The EA flood-monitoring (real-time) API.** This is a separate publication
  with unvalidated readings and its own identities. Record it as a possible
  future provider. Do not merge it into `uk_ea` and do not use it as a source
  for the recent tail.

**Correction to the exploratory research on #346:** the `mAOD` level measures
are all groundwater. None of them is river stage relative to Ordnance Datum.

## Access and terms

- **No credentials.** Anonymous HTTPS. The legacy fetcher's `http://` base URL
  is not the route to keep.
- **Fair use:** the reference asks automated bulk users to keep, ideally, one
  non-batch request in flight at a time, and reserves the right to block
  excessive use. Record this as a requirement for the request policy that
  [integration #596](https://github.com/RivRetrieve/RivRetrieve/issues/596)
  will set; request sizing belongs to #586.
- **Row limits on readings:** a soft limit of 100,000 rows per call (raised
  with `_limit`) and a hard limit of 2,000,000 that EA may lower. A queued
  batch API exists for larger requests. Choosing a retrieval strategy belongs
  to [retrieval #586](https://github.com/RivRetrieve/RivRetrieve/issues/586).
- **Licence:** Open Government Licence v3, stated in each JSON response's
  `meta` (`license`, `licenseName` `OGL 3`). The data.gov.uk
  "Hydrological open data" record asks for the attribution
  “© Environment Agency copyright and/or database right 2015. All rights
  reserved.” Keep the published year as it is. This was found during NRFA
  research (`research/nrfa-independent-metadata.md` in the private archive).
  Retain the original recordings before quoting either text, and follow the
  verbatim `SourceStatement` rule.
- No correspondence with EA is needed for scope or terms. Revisit this only if
  later Efforts find a material gap.

## Work for this Effort

1. **Mark the tracker first.** Before starting the research, fetch the latest
   [provider ports tracker (#870)](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   body and change only the `uk_ea` line. Change `- [ ]` to `- [ ] 🚧`, and
   replace *(Program scaffolded, Step 1 not yet started)* with
   *(in progress on `port/uk-ea`, #589)*.
2. **Start the continuing research record**,
   `research/uk-ea-source-access.md`, in the private
   [verification-evidence](https://github.com/RivRetrieve/verification-evidence)
   archive. No EA record exists yet; `research/nrfa-source-access.md` is the
   nearest precedent. Record the settled scope and exclusions, the access and
   terms findings, the correction above, and dated checks. For each open
   unknown, say which later claim it affects.
3. **Retain small genuine examples** through the archive's existing intake
   process. As #582 says, either intake the existing local research captures
   through that process or re-check and retain new acquisitions under their own
   identities:
   - a station listing or station description;
   - measures for at least one station with both flow and level;
   - short readings excerpts covering the included product kinds, including
     one Qualified and one Measured temperature series;
   - the recordings of the OGL `meta` and the data.gov.uk attribution
     statement.

   Keep each one small. Distinguish an unavailable route, an empty response
   and evidence that has not been collected.
4. **Leave a safe summary on #589.** Keep provider-specific detail in the
   private record.

This Effort changes nothing in the RivRetrieve repository and opens no PR
against `port/uk-ea`. Its outputs are the archive record and examples, the
#870 line and the #589 summary. No provider code, catalogue or declaration is
in scope here. The step 1 code
target, a `ProviderDeclaration` with `LiveStages`, no required credentials and
a single-request-in-flight service policy, is the baseline that
[integration #596](https://github.com/RivRetrieve/RivRetrieve/issues/596) will
build.

## Handoff to later Efforts

These questions stay open; do not guess at them here.

- **[Catalogue #591](https://github.com/RivRetrieve/RivRetrieve/issues/591):**
  which stations to include and how to treat their status
  (Active/Suspended/Closed); whether the Measured temperature sites are river
  sites; and station identity. The SUID is not always unique, and some
  stations use a composite notation with a WISKI disambiguator.
- **[Series identity #592](https://github.com/RivRetrieve/RivRetrieve/issues/592):**
  the time zone and day definition behind the 09:00 daily stamps; the level
  datum (the reference mentions `AOD`, `ASD` and `BDAT`); and the meaning of
  `quality`, `completeness` and `qflag`, which must be preserved, not
  interpreted; and whether level `qualifier` values (such as Stage,
  Downstream Stage or Tidal Level) split series identity.
- **[Retrieval #586](https://github.com/RivRetrieve/RivRetrieve/issues/586):**
  request sizing under the row limits, whether to use the batch API, and how
  to handle the provisional recent tail.

## Completion evidence

- `research/uk-ea-source-access.md` and the retained examples are admitted to
  the private archive through its normal process. Give the archive commit or
  PR.
- The #870 entry shows `uk_ea` as 🚧 on `port/uk-ea`.
- #589 has a closing summary linking the record by name, without original
  evidence. #589 is then closed.
