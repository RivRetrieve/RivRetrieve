# Panama Canal Authority (`pa_acp`) series identity and physical meaning

Establish what each series published by the Autoridad del Canal de Panamá (ACP) means, so users do not read a value as the wrong month, unit or sensor. Verified completion of this vision completes [#1799](https://github.com/RivRetrieve/RivRetrieve/issues/1799); publishing it does not.

This is Step 3 of [Program #1153](https://github.com/RivRetrieve/RivRetrieve/issues/1153), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870). Follow [provider-port Step 3](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning), the [evidence process](../../docs/maintenance/evidence.md) and the [catalogue provenance rules](../../docs/catalogue-provenance.md). Decisions in the [Step 1](2026-12-31-pa-acp-source-scope-and-access.md) and [Step 2](2026-12-31-pa-acp-station-catalogue-and-metadata.md) visions stand unless changed here.

All pull requests in this repository target `port/pa-acp`, never `main`. This step needs no shared-engine change.

## Outcome

The provisional catalogue lists 63 series with only their quantity established. Replace that with supported definitions for 59 series: 34 discharge, 24 stage and 1 water temperature, at the same 14 gauges. Whatever the evidence does not establish stays explicitly unknown.

Most findings below come from exploratory checks on 2026-12-31. They guide the work but are not retained evidence. Recapture what each adopted fact relies on, and bring any contradiction of a settled decision to the maintainer.

## Discharge series

Give each series a `variant` shared across gauges, so one selector works for the whole network. Keep ACP's exact `DisplayText` as the published identifier, and keep it usable as a selector. Without a `variant`, users receive every matching version as a separate series; RivRetrieve does not merge or rank them.

| `variant` | Meaning | Source unit | Timestamp marks | Gauges |
|---|---|---|---|---|
| `Q` | Current 15-minute series (`*_Q`) | `ft^3/s` | Reading time | `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `CQA`, `GRM`, `PEL` |
| `Q15min` | Older 15-minute series | `ft^3/s` | Unknown | `CDL`, `CHI` |
| `Q15min.Calc` | 15-minute series ACP names as calculated | `ft^3/s` | Unknown | `CDL`, `PEL` |
| `Qdiario` | Daily mean | `ft^3/s` | End: the following day | `CDL`, `CHI` |
| `QPD` | Daily mean | `ft^3/s` | Start: the same day | `CHR` |
| `QAVGM` | Long monthly mean record | `m^3/s` | End: first of the following month | `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `PEL` |
| `QAVGM_CONTINUO` | `QAVGM` to December 2025, then calculated values | `m^3/s` | End | The same six |
| `QAVGM_CALC` | Monthly mean calculated from `Q` | `m^3/s` | End | `CDL`, `CHR`, `PEL`, `CQA`, `GRM` |
| `Qmensual` | Monthly mean of `Qdiario` | `ft^3/s` | End | `CDL`, `CHI` |

- `QAVGM_CALC` is RivRetrieve's grouping of names ACP spells differently: `Discharge.QAVGMCDL_CALC_m3/s@CDL`, `Discharge.QAVGMCHR_CAL(m3/s)@CHR`, `Discharge.QAVGMPEL_CALC@PEL`, `Discharge.QAVGMCQB_CALC_m3/s@CQA` and `Discharge.QAVGCALC_m3/s@GRM`.
- Among discharge series, leave out only `Discharge.QAVGMCHR_CAL@CHR` and `Discharge.QVGM_PEL_CALC@PEL`. They are `ft^3/s` copies of series already listed in `m^3/s`, so they would return the same values after conversion.
- The latest `QAVGM_CONTINUO` or `QAVGM_CALC` value can cover an unfinished month.

Support for these meanings: daily and monthly means computed from the finer series reproduce them at the stated label positions. `QAVGM` agreed within 1% with 456 of 492 monthly means in ACP's yearbooks for 2006, 2014 and 2021 to 2025. Monthly means computed from `Q` typically matched `QAVGM_CALC` within 0.1% in 2024 at `CHR`, `CQA`, `GRM` and `PEL`, and within about 1.5% in 2021 at `CDL` and `PEL`. `QAVGM_CALC` can still differ widely from the long `QAVGM` record: typically by 12% at `PEL` in 2021.

## Stage and water temperature

- Keep parallel stage sensors as separate series under ACP's own names, including `Compuesta` at `CHI`. In 2024 it nearly matched `Telemetria BBLR1 5310`, but ACP's rule for building it is unknown.
- Leave out `OP` at `BURA` and `THE`. Each has about two readings a day and no established meaning, so they fall outside the agreed continuous-stage scope.
- Keep `GTC` in the catalogue, but treat its stage series as unsupported while ACP exports it in metres. ACP's own field visits at `GTC` report almost the same numbers in feet. Do not override the published unit, and do not record either unit as established. This is a deliberate exception to Step 1's rule of leaving out series whose unit cannot be established. Retrieval can start if ACP corrects the label.
- The other stage series are in `ft`; water temperature (`LMA`) is in `°C`.
- Leave the vertical reference and datum unknown. The values look like elevations rather than heights above a local zero, but no ACP source checked names their reference. The yearbook refers station elevations to the canal's Precise Level Datum, and #1153 suggests the same for stage at `ALA`; treat that as an unsupported lead.

## Time and monthly labels

Timestamps are in fixed `UTC-05:00`. Never change them, including end labels.

**ACP changed the monthly labels on 2026-12-31.** At 12:50 UTC, `QAVGMCAN` gave January 2024 as `2024-01-01`; by about 15:15 UTC the same request gave it as `2024-02-01`. The listed dates of all six `QAVGM` series changed the same way, and the exports inside `QAVGM_CONTINUO` now use the new labels too. The values compared were unchanged apart from rounding. `QAVGM_CALC` and `Qmensual` did not move: their listed dates were the same before and after, and their end labels were checked after the change. Step 1's retained `QAVGMCAN` samples hold the old labels.

- **Admit the monthly series on the labels exported on 2027-01-01.** The maintainer decided on 2027-01-01 not to wait for a later recheck. It is enough to know that ACP can change these labels. Leave a note beside the provider's series definitions telling anyone who changes how monthly series are described, requested or parsed to export some again and check their format first.
- **Follow [`it_arpae`](../../docs/providers/it_arpae.md) for end labels.** Record the timestamp as marking the end of the period and document it. Requests still select on ACP's label, so a request for January 2024 returns the row labelled `2024-01-01`, which is December 2023's mean.
- **Keep the leftover row.** At all six `QAVGM` gauges, January 1934's value appears at both `1934-02-01` and `1934-01-01`, in `QAVGM` and `QAVGM_CONTINUO`. The earlier row is a known exception to the end label, not a value for December 1933. Return it unchanged.

## Early monthly records

ACP's yearbooks date level records from September 1947 at `CAN` and `CHR` and April 1943 at `CNT`, with a gap from 1959 to July 1978 at `CAN`. Monthly discharge is nevertheless continuous from 1934. How those values were made is unknown. Under Step 1's decision, keep them and warn users, including for the 1959 to 1978 gap.

## Evidence

Capture and retain in `RivRetrieve/verification-evidence`, extending `research/pa-acp-source-access.md`:

- exports that support each adopted unit, time zone, statistic, label position and series relationship;
- the yearbooks for 2006, 2014, 2021, 2022, 2023 and 2025; 2024 is already retained;
- `GTC` stage and field visits over a common period.

Keep portal requests serial and at least 1 s apart, and keep to the 10 s crawl delay on `pancanal.com`. **Do not contact ACP.** Keep raw source files, receipts and private research out of public repositories, issues and pull requests.

## Still to establish

- **Frequency and statistic of 15-minute and stage series.** Several have irregular timestamps, so a nominal interval is not enough; leave either fact unknown where evidence is weak.
- **Missing values.** `NaN` rows occur, some at `23:59:59` or `00:00:01`. Establish what they represent and keep them distinct from absent rows.
- **Grades and approval levels.** One exploratory export returned neither, but the option names were not confirmed. Check whether ACP publishes them.

## Handed to later steps

**[Step 4 (#1801)](https://github.com/RivRetrieve/RivRetrieve/issues/1801)** designs a check, on every monthly retrieval, that the labels have not moved. It must fail visibly rather than return values for the wrong month. Prefer making it within the same request: the full monthly record took about as long to export as a short extract. Look first for a check that needs no stored ACP values, because Step 1 decided not to package observations. Storing any needs the maintainer's decision.

Step 4 must also keep `GTC` stage unsupported while its export states metres. Reading the unit from the CSV header, as #1153 suggests, would otherwise admit it at about 3.3 times the likely level.

**[Step 7 (#1804)](https://github.com/RivRetrieve/RivRetrieve/issues/1804)** documents on the provider page:

- every `variant`, with its meaning, gauges and exact ACP names, and a `find` and `pick` example;
- beside the first monthly example, that January 2024's mean is labelled `2024-02-01`, and that `Qdiario` is labelled one day later;
- that `QAVGM` best matches ACP's yearbooks, without calling it the right choice for every study;
- that `CQA` and `GRM` have only `QAVGM_CALC`, and that recent calculated values may cover an unfinished month;
- known disagreements: at `PEL` in 2021, `Q` against `Q15min.Calc` and `QAVGM` against `QAVGM_CALC`; `QAVGM` at `CHI` against the 2024 yearbook from May 2024, and `GRM` against the 2021 to 2024 yearbooks;
- the early-record warning, the duplicate 1934 row, the `GTC` unit problem and the reasons for each omission.

## Completion

#1799 is complete when:

- retained exports support the monthly labels, and the provider code carries the note about checking them;
- the research record supports each adopted fact and lists the remaining unknowns;
- new evidence passes `archive validate`, and an independent `archive fetch` returns identical bytes;
- the packaged catalogue is rebuilt reproducibly from verified inputs with the 59 series, their variants and established facts, and the same 14 gauges;
- a monthly mean discharge search finds the 19 monthly series, and `variant="QAVGM"` narrows it to six gauges;
- the required public checks and controlled catalogue verification pass with `pa_acp` exercised rather than skipped, and any unavailable mandatory evidence is reported as blocked;
- #1799, #1801 and #1804 carry short, disclosure-safe summaries of what later steps need.

Mapping and parser structure, capture method and sample selection are left to the implementing agent. Retrieval, `LiveStages` registration and the provider page belong to later steps.
