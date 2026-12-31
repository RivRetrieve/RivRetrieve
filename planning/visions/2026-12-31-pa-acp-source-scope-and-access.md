# Panama Canal Authority (`pa_acp`) source, scope and access

Complete [Effort #1797](https://github.com/RivRetrieve/RivRetrieve/issues/1797) with an evidence-backed source, scope and access handoff for the Autoridad del Canal de Panamá (ACP) river-gauge provider, `pa_acp`. The later Efforts can then build on a justified source and a clear terms position. Verified completion of this vision completes #1797; publishing it does not. It covers research, retained evidence and the handoff, not provider code.

The port belongs to [Program #1153](https://github.com/RivRetrieve/RivRetrieve/issues/1153), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870). Follow [provider-port step 1](../../docs/maintenance/provider-ports.md#1-source-scope-and-access) and the [evidence process](../../docs/maintenance/evidence.md).

## Settled scope

The eventual provider gives users on-demand access to ACP's published river records, keeping ACP's series names and conditions intact. Its only source is ACP's AQUARIUS WebPortal, `https://panama.aquaticinformatics.net/`, read without login. The expected access kind is `LiveStages`; Step 1 confirms it.

Include, at river gauges:

- 15-minute, daily and monthly mean discharge;
- continuous river stage;
- continuous river water temperature where published, currently `LMA` only.

Parallel stage sensors stay separate source series under ACP's own names. RivRetrieve does not choose between them or merge them.

Exclude lake and reservoir elevations, `Field Visits` spot measurements, monthly and annual extremes, forecasts, `Discharge Total` volumes, virtual, test and marine locations, and Panama's national agency IMHPA.

Leave out any series whose quantity, unit or time labelling Step 3 cannot establish. An unknown origin is treated differently. If it remains unclear how ACP produced the early monthly discharge values, include those series with a clear warning to users, provided their quantity, unit and month labelling are established. Do not trim the record to the years that other series at the gauge support, because that would be RivRetrieve judging ACP's data.

## Terms position

ACP's [terms of use](https://pancanal.com/terminos-de-uso/) state:

> Copyright @ ACP 1998-2025 – La información, documentos, reportes, mapas y fotografías que aparecen en este sitio son de propiedad de la ACP; por lo tanto se prohíbe su modificación o alteración, así como su copia, distribución, transmisión, reproducción o publicación con fines comerciales o lucrativos. Su uso con fines comerciales o lucrativos requiere autorización previa y expresa de la ACP.

The wording refers to "este sitio" (this site) and does not name the separately hosted portal. It is also unclear whether the ban on modification applies only to commercial use, and so whether it could reach unit conversion. Treat the terms as applying to the portal, and record that this is RivRetrieve's cautious assumption rather than something ACP has confirmed.

Follow the approach used for [`be_hic`](../../docs/providers/be_hic.md#terms-and-citation):

- fetch observations live and never redistribute observation archives in the package;
- leave the provider's `license` as `None`;
- quote the terms verbatim in Spanish from a retained recording, and state the commercial-use restriction clearly to users;
- exclude packaged station metadata from RivRetrieve's MIT licence through a station-metadata notice.

The port may merge without ACP confirming the terms. If ACP objects, stop and bring the matter back to the maintainer.

**Do not contact ACP during this Effort, and do not draft a message to it.** This replaces the drafting task in the original body of #1797. Look for answers in ACP's own documents first, including the *Anuario Hidrológico* yearbooks. After Step 3, consider a message only if something important is still unresolved. Sending one needs the maintainer's explicit approval.

## What is known so far

These are exploratory checks from 2026-12-31. They guide the work but are not retained evidence, so recapture anything the handoff relies on.

- **Access:** the portal served metadata anonymously, and `robots.txt` returned HTTP 200 with an empty body.
- **Routes:** `POST /Data/Data_List` lists locations, `GET /Data/DataSets?locationId=<id>` lists each location's series, and `GET /Export/DataSet` exports observations as CSV in a ZIP. #1153 describes them in detail.
- **Coordinates:** `LocX` and `LocY` are present for 74 of 93 locations. The keys are omitted, not null, where a location has no coordinates.
- **Stage:** 14 river gauges list continuous stage, all with coordinates: `ALA`, `BURA`, `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `CQA`, `GRM`, `GTC`, `LMA`, `PEL`, `THE` and `TIN`.
- **Discharge:** 8 of those 14 also list 15-minute discharge: `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `CQA`, `GRM` and `PEL`. The same 8 list monthly discharge series, correcting the count of 6 in #1153.
- **Batatilla (`BAT`):** the fifteenth gauge in #1153 lists only `Field Visits`, dated 2006-02-06, so it has nothing within scope.
- **Early monthly records:** monthly series are listed from 1934 at `CNT` and `CAN`, while listed field visits there begin in 2013 and 2000. The listings do not explain how the earlier values were made.

A listed start or end date does not establish continuous coverage.

## Work required

- Work from the existing `port/pa-acp` branch, which holds this vision; do not recreate it. Before starting, mark the `pa_acp` line in #870 in progress, following the [tracker rules](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current). All Step 1–7 pull requests target that branch, never `main`.
- Start one continuing research record for `pa_acp` in the private `RivRetrieve/verification-evidence` repository. None existed on 2026-12-31.
- Retain original responses with acquisition receipts for:
  - ACP's terms page and the portal's `robots.txt`;
  - the location list and series lists;
  - small genuine observation samples covering each included product: 15-minute, daily and monthly discharge, stage, and water temperature.
- Open the portal in a real browser and record any disclaimer shown on its dashboards or data views. #1153 quotes a notice that water levels have not been reviewed by ACP staff. The 2026-12-31 check did not find it, but several dashboard panels did not load, so its absence is not established.
- In the same way, read the [platform terms](https://us.aquaticinformatics.net/legal/terms-of-use) linked from the portal. That page had no readable text when fetched without a browser. Record whether they restrict automated access or reuse of ACP's data; bring any such restriction to the maintainer. If the page is still unreadable, ask the maintainer to open it; do not record the terms as absent.
- Look for published rate limits and any attribution ACP requests. Record what was checked if none are found. Check the attribution wording reported in #1153 against an original ACP source before adopting it.
- Confirm the access kind, countries, credentials and a cautious pacing recommendation for later Efforts.

Keep requests to ACP's portal small and polite. Keep raw source bodies, receipts and private research out of public repositories, issues and pull requests. Provider work stays out of the shared engine.

## Left to later Efforts

- [#1798](https://github.com/RivRetrieve/RivRetrieve/issues/1798) decides admission station by station, including whether `ALA` reflects Gatún Lake rather than a river, and establishes the coordinate reference system.
- [#1799](https://github.com/RivRetrieve/RivRetrieve/issues/1799) establishes units, time labelling, stage reference levels, the differences between near-duplicate discharge series, and what can be learned about the early monthly records.
- [#1801](https://github.com/RivRetrieve/RivRetrieve/issues/1801) establishes request windows and keeps failed requests distinct from empty results.

## Completion

#1797 is complete when:

- the research record accounts for the source, scope, access conditions, terms and attribution, and separates established facts from assumptions and open questions;
- the retained material is published as a private archive collection that passes `archive validate`, and an independent `archive fetch` returns identical bytes;
- #1153 and #1797 carry short, disclosure-safe summaries that state the terms position and any corrections to earlier findings.

Capture method, sample selection and request pacing are left to the implementing agent. Keep #1153 and the later Efforts open.
