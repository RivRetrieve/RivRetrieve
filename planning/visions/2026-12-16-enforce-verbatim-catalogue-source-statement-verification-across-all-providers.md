# Enforce Verbatim Catalogue Source Statement Verification Across All Providers

- **Status:** Standalone vision (no open associated issue)
- **Historical context:** Originated from the follow-up item noted in closed issue [RivRetrieve/RivRetrieve#1172](https://github.com/RivRetrieve/RivRetrieve/issues/1172) (whose documentation changes to `docs/maintenance/provider-ports.md` already landed in commit `a90e656f`). This vision does not reopen or track #1172.
- **Target repositories:** `RivRetrieve/RivRetrieve` (`main`, audited at `0796afcc`) and private `RivRetrieve/verification-evidence` (`main`, audited at `cab4838`).

## Problem and Desired Outcome

`docs/maintenance/provider-ports.md` (Steps 1, 2, and 7) requires every `SourceStatement` marked `verified_public_recording` to copy `exact_text` verbatim from its cited retained source recording in the publisher's original language, without translation, paraphrasing, synthesis, or RivRetrieve-authored notes.

RivRetrieve already implements mechanical verification of that rule in `src/rivretrieve/_internal/acquisition_provenance.py` (`verify_provenance_recordings`, `verify_acquisition_provenance_statements`, and `verify_recorded_statement`), but enforcement is incomplete on `main`:

1. **Coverage gap:** Only 10 earlier providers (`ba_fhmzbih`, `ca_eccc`, `cz_chmi`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `pl_imgw`, `th_thaiwater`, `uk_nrfa`, `usgs_nwis`) verify `exact_text` against retained recordings during catalogue generation, plus `no_nve` in tests only. None of the 17 newer selection-driven / retained-input providers (`ar_ina`, `at_ehyd`, `au_bom`, `be_wal`, `bg_nimh`, `ch_foen`, `cl_dga`, `co_ideam`, `de_pegelonline`, `dk_vanda`, `ee_est`, `fi_syke`, `ie_opw`, `it_arpae`, `nl_rws`, `pe_senamhi`, `si_arso`) calls the shared verifier (only `de_pegelonline` performs an ad-hoc regex HTML check), `br_ana/generate_catalogue.py` does not check `tests/test_data/br_ana_terms_licence.html` at all (`tests/test_deferred_provider_acquisition_gate.py:196-203` checks its SHA-256 only), and `tests/test_catalogue_origin_certification.py` does not enforce statement verification across enrolled providers.
2. **Media-type gap:** `_recording_text()` in `src/rivretrieve/_internal/acquisition_provenance.py` (`lines 1426-1438`) supports only PDF, HTML, and `text/*` (routing all `text/*` through `_HtmlText`). Five enrolled providers quote verified statements from `application/xml` (`at_ehyd`), `application/json` (`co_ideam`, `si_arso`, and currently `nl_rws`), or `application/ld+json` (`dk_vanda`), which `_recording_text()` currently rejects with `FatalContractError`.
3. **Existing non-verbatim provenance on `main`:** Auditing all 19 previously unchecked providers against their genuine retained archive recordings in `verification-evidence` (`cab4838`) shows that 16 pass immediately once XML and JSON/JSON-LD are supported, while 3 (`ee_est`, `it_arpae`, and `nl_rws`) currently ship non-verbatim or unretained statement claims.

**Desired outcome:** Every `verified_public_recording` `SourceStatement` across all 29 enrolled providers is mechanically verified against its genuine retained publisher recording bytes during both offline catalogue construction and the all-provider origin certification gate, `_recording_text()` handles all publisher recording media types used across the fleet (PDF, HTML, XML, JSON/JSON-LD, and plain text / JavaScript), and the 3 failing providers (`ee_est`, `it_arpae`, `nl_rws`) are repaired and republished with truthful verbatim provenance.

## Verified Repository and Archive Facts

### Verifier and media types (`RivRetrieve` at `0796afcc`)

- `verify_acquisition_provenance_statements(provenance, recording_bytes)` (`src/rivretrieve/_internal/acquisition_provenance.py:1342-1381`) checks every `SourceStatement` with `verification_status == "verified_public_recording"` by verifying raw-byte SHA-256 and checking `_normalize_source_text(exact_text) in _recording_text(...)`.
- Across all 29 enrolled providers' packaged `catalogue/provenance.json` files, **every recording referenced by a `verified_public_recording` statement is a direct publisher body** (none is a `RecordingEnvelope`), even for providers such as `br_ana` whose station-inventory recordings are `RecordingEnvelope`s. Calling statement-scoped verification (loading only the recordings referenced by verified statements) therefore works uniformly across all 29 providers without tripping on `RecordingEnvelope` files.
- Media types referenced by `verified_public_recording` statements across all 29 providers:
  - `text/html` (with/without charset)
  - `application/pdf` (covered by unit/governing tests in `tests/test_source_statement_verification.py`)
  - `application/xml` and `application/xml;charset=UTF-8` (`at_ehyd`)
  - `application/json` (`co_ideam`, `si_arso`; `nl_rws` currently points at `acquisition-receipts.json`)
  - `application/ld+json` (`dk_vanda`)
  - `text/javascript` (`bg_nimh`, `consent.js.body`)

### Genuine-archive audit of all 19 previously unchecked providers (`verification-evidence` at `cab4838`)

Auditing every `verified_public_recording` statement of the 19 providers not currently invoking `verify_provenance_recordings` / `verify_acquisition_provenance_statements` in `generate_catalogue.py` against its exact SHA-256-matched archive bytes:

- **16 providers (28 statements) PASS immediately** with XML, JSON/JSON-LD, and text/JS extraction enabled (29 of 34 statements pass overall including `it_arpae.license`):
  `ar_ina`, `at_ehyd` (XML), `au_bom`, `be_wal`, `bg_nimh` (JS), `br_ana`, `ch_foen`, `cl_dga`, `co_ideam` (JSON), `de_pegelonline`, `dk_vanda` (JSON-LD), `fi_syke`, `ie_opw`, `no_nve`, `pe_senamhi`, `si_arso` (JSON + HTML).
- **3 providers (5 of their 6 statements) FAIL (all genuine provenance bugs):**
  1. **`ee_est` (`declarations/ee_est/catalogue.json`):**
     - `license` declares `"CC BY 4.0"`, whereas retained `kp-hudro-avaandmed-html.body` states `"CC-BY 4.0"` (hyphenated).
     - `citation` declares `"Estonian Environment Agency (Keskkonnaagentuur)"`, which does not appear in retained `kaur-viitamine-html.body`. The retained page's verbatim statutory attribution clause is:
       > `Tuginedes keskkonnaseire seaduse § 13 lõikele 4 on riikliku keskkonnaseire andmete kasutamisel ja avaldamisel kohustuslik viidata Keskkonnaagentuurile.`
  2. **`it_arpae` (`declarations/it_arpae/catalogue.json`, `src/rivretrieve/_internal/providers/it_arpae/origins.py`):**
     - `license` (`"Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)"`) passes verbatim.
     - `citation` declares `"Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (https://www.arpae.it/), CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/deed.it)"`, which was synthesized rather than quoted from retained `note-legali.body`. The retained page's verbatim attribution instruction is:
       > `citare la fonte, indicando “Arpae Emilia-Romagna” e l’indirizzo URL: https://www.arpae.it/, e segnalare se sono state apportate modifiche; fornire un link alla licenza (https://creativecommons.org/licenses/by/4.0/deed.it)`
     - `docs/providers/it_arpae.md` already carries a clearly labeled `Suggested citation:` block.
  3. **`nl_rws` (`src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py`):**
     - `nl_rws` never retained `https://www.rijkswaterstaat.nl/copyright` in `verification-evidence` (it was only quoted in `research/nl-rws-source-access.md`). Instead, `read_catalogue_sources()` (`lines 1272-1279`) points both `license` (`"CC0-1.0"`) and `citation` (`"Bron: Rijkswaterstaat – Waterwebservices"`) at `maintenance/catalogue/nl_rws/official/access/acquisition-receipts.json`, which contains neither string.
     - Per `research/nl-rws-source-access.md`, Rijkswaterstaat publishes its site under CC0 (`https://www.rijkswaterstaat.nl/copyright`) and permits reuse without mandatory attribution (`"Bron: Rijkswaterstaat – Waterwebservices"` is a RivRetrieve-recommended citation). Unlike `ee_est` and `it_arpae`, `nl_rws` builds its provenance directly in Python (`generate_catalogue.py:1239-1334`, without a `selection.json`), so replacing `acquisition-receipts.json` requires an explicit retrieval receipt/timestamp for the new copyright recording (satisfying `acquisition.retrieved_at_start == recording.retrieved_at` in `acquisition_provenance.py:1040`), binding the new file under `maintenance/catalogue/nl_rws/official/` (aligning with `tests/test_catalogue_origin_certification.py:1380`), and updating `generate_catalogue.py:1314-1318`, `origins.py:43-50,83-89` (which currently require `source.provider.citation` and `StatementRequirement("citation")`), and `tests/test_nl_rws_integration.py:143`.

## Settled Decisions

### 1. Extend `_recording_text()` in `RivRetrieve`

Update `_recording_text()` in `src/rivretrieve/_internal/acquisition_provenance.py` to strip MIME parameters (such as `;charset=UTF-8`) before matching media-type essences and support all publisher text media types used for statements, failing with `FatalContractError` on malformed or unsupported content:

- **PDF** (`application/pdf`): unchanged (`PdfReader`).
- **HTML** (`text/html`, `application/xhtml+xml`): unchanged (`_HtmlText`).
- **XML** (`application/xml`, `text/xml`, `*+xml` other than XHTML): parse XML, extract element text, tail text, and attribute values joined by spaces (avoiding cross-element concatenation), then normalize via `_normalize_source_text`. Raise `FatalContractError` on parse error.
- **JSON and JSON-LD** (`application/json`, `*+json`): decode and parse with `json.loads`, recursively collecting decoded string **values** (not keys, avoiding false matches against schema field names) joined by spaces, then normalize via `_normalize_source_text`. Raise `FatalContractError` on decode/parse error.
- **Plain text and JavaScript** (`text/*` excluding HTML/XML, `application/javascript`, `application/ecmascript`): decode using `_declared_encoding()` and normalize via `_normalize_source_text` without stripping `<...>` through `_HtmlText`. (Keep existing `text/html` behavior unchanged.)

### 2. Enforce verbatim statement verification across all 29 providers (defense in depth)

- **Catalogue build / source-reading layer:**
  - Wire `verify_acquisition_provenance_statements` into every selection-driven / retained-input provider's `read_catalogue_sources()` (using a shared helper so providers do not duplicate verification boilerplate), replacing `de_pegelonline`'s ad-hoc regex HTML check with the shared verifier.
  - Wire statement-scoped verification (`verify_acquisition_provenance_statements`, rather than `verify_provenance_recordings`, because `br_ana` uses `RecordingEnvelope`s for inventory/observations) into `br_ana/generate_catalogue.py` for `tests/test_data/br_ana_terms_licence.html`, replace the SHA-256-only check in `tests/test_deferred_provider_acquisition_gate.py:196-203`, and verify `no_nve`'s provenance recordings in `no_nve/generate_catalogue.py` when `--evidence-root` is provided.
- **All-provider certification gate:**
  - Add a shared statement-verification check inside `tests/test_catalogue_origin_certification.py` (`test_native_composition_root_rebuilds_committed_artifacts_without_network`, or an equally comprehensive all-29-provider governing check in that module) that loads the retained bytes for every `verified_public_recording` statement of every enrolled provider and runs `verify_acquisition_provenance_statements`. No future enrolled provider may bypass this check.
- **No weakening or allowlists:** Do not add temporary per-provider skips or weaken normalization (such as ignoring hyphen/space differences like `CC-BY 4.0` vs `CC BY 4.0`) to paper over non-verbatim quotes.

### 3. Repair `ee_est`, `it_arpae`, and `nl_rws` across `verification-evidence` and `RivRetrieve`

- **`ee_est`:**
  - Update `declarations/ee_est/catalogue.json` in `verification-evidence` so `license` quotes `"CC-BY 4.0"` verbatim from `kp-hudro-avaandmed-html.body` and `citation` quotes the verbatim Estonian statutory clause from `kaur-viitamine-html.body`.
  - Rebuild and commit `src/rivretrieve/_internal/providers/ee_est/catalogue/` from verified archive inputs; update `tests/test_ee_est_*.py` (`catalogue`, `public`, `discovery`, `documentation`) and `docs/providers/ee_est.md` (which currently state the old `CC BY 4.0` and English citation strings) to match the verbatim strings.
- **`it_arpae`:**
  - Update `declarations/it_arpae/catalogue.json` in `verification-evidence` and `VERIFIED_CITATION` in `src/rivretrieve/_internal/providers/it_arpae/origins.py` so `citation` quotes the verbatim Italian attribution instruction from `note-legali.body`.
  - Rebuild and commit `src/rivretrieve/_internal/providers/it_arpae/catalogue/` from verified archive inputs; update `tests/test_it_arpae*.py` and `docs/providers/it_arpae.md` (if needed) so documentation and packaged terms agree.
- **`nl_rws`:**
  - Perform a fresh live capture of `https://www.rijkswaterstaat.nl/copyright`, intake and publish it as a manifest-bound collection in `verification-evidence` following the archive intake workflow, and bind it in `archive/test_bindings.py` for `nl_rws`.
  - Update `nl_rws` (`generate_catalogue.py`, `origins.py`, and tests) to read the retained copyright HTML recording instead of `acquisition-receipts.json`, quote the actual verbatim Dutch CC0 statement from the captured bytes as `license`, and leave `citation` unset (`None` / `null` in `provider.json`, with no fabricated `kind="citation"` statement).
  - Rebuild and commit `src/rivretrieve/_internal/providers/nl_rws/catalogue/` from verified archive inputs, and verify `docs/providers/nl_rws.md` clearly labels `"Bron: Rijkswaterstaat – Waterwebservices"` as a RivRetrieve-suggested citation.

### 4. Tests and maintainer documentation

- Add focused `--logic-only` unit tests in `tests/test_source_statement_verification.py` covering XML, JSON, JSON-LD, and JavaScript/plain-text extraction, malformed XML/JSON rejection (`FatalContractError`), and rejection of absent/paraphrased statements.
- Update any synthetic `--logic-only` provider catalogue tests (such as `tests/test_nl_rws_generate_catalogue.py`, `tests/test_it_arpae.py`, and other `read_catalogue_sources` unit tests) whose fixture bytes previously used placeholders that omitted the declared statement, and ensure negative coverage verifies non-verbatim quotes fail during `read_catalogue_sources`.
- Add a brief note in `docs/maintenance/provider-ports.md` (Step 2 / Step 6) and `docs/catalogue-provenance.md` stating that `verified_public_recording` `exact_text` parity against retained recordings is enforced automatically during catalogue builds and origin certification.

## Scope Boundaries and Exclusions

- **In scope:** `_recording_text()` media-type support, statement verification across all 29 enrolled providers on `main` (catalogue builders + `tests/test_catalogue_origin_certification.py`), archive/declaration/catalogue/test/doc repairs for `ee_est`, `it_arpae`, and `nl_rws`, and concise maintainer doc updates.
- **Explicitly out of scope:**
  - In-progress provider ports not yet on `main` (such as `de_bayern` or `ie_epa`, which live on separate port branches and will inherit the new gate during their Step 8 alignment).
  - Refactoring unrelated parts of `generate_catalogue.py`, `catalogue_origins.py`, or `verification-evidence` beyond what is needed to wire statement verification and repair `ee_est`, `it_arpae`, and `nl_rws`.
  - Modifying the 26 already-passing providers' packaged catalogues.

## Constraints, Risks, and Open Implementation Choices

- **Verification discipline (`AGENTS.md` and `docs/maintenance/evidence.md`):**
  - Use `uv` exclusively (`--frozen` where needed so `uv.lock` remains on public PyPI URLs).
  - Never commit private evidence bodies, local archive paths, receipts, or credentials into `RivRetrieve`.
  - `verify.py` requires clean, independently reviewed commit SHAs in both `RivRetrieve` and `verification-evidence`, so coordinate the `verification-evidence` commits/release publication before running controlled catalogue rebuilds and governing certification for the updated `RivRetrieve` branch.
- **Live capture risk for `nl_rws`:** `https://www.rijkswaterstaat.nl/copyright` was last checked on 2026-11-25. Quote verbatim from whatever bytes the live capture actually returns; if the page has changed materially or is unavailable, treat it as a real finding rather than falling back to the older research snippet.
  - Update any per-provider verifiers or source tests in `verification-evidence` (for example under `verification/` and `tests/source/`) that assert the previous non-verbatim `ee_est`, `it_arpae`, or `nl_rws` strings.
- **Open to the implementing agent:**
  - Exact helper signature and placement for shared selection-driven statement verification (for example in `src/rivretrieve/_internal/catalogues/selected_provenance.py` or `src/rivretrieve/_internal/catalogues/inputs.py`, or a helper taking `provenance` + `evidence_root` / `recording_bytes`).
  - Exact test function names and organization.

## Externally Observable Evidence of Success

1. **All 29 enrolled providers verify verbatim statements:** Running controlled certification via `verification-evidence/verify.py --catalogue-inputs --tests -- tests/test_catalogue_origin_certification.py` passes for all 29 providers (28 `governing`-marked plus `no_nve`'s `derived`-marked case), including rebuilt `ee_est`, `it_arpae`, and `nl_rws`, with statement verification active for every provider.
2. **Repaired providers carry genuine verbatim provenance:**
   - `ee_est` `provider.json` and `provenance.json` record `"CC-BY 4.0"` and the verbatim Estonian statutory citation clause, matching retained recordings.
   - `it_arpae` `provider.json` and `provenance.json` record the verbatim Italian attribution instruction from `note-legali.body` alongside the verbatim CC BY 4.0 license.
   - `nl_rws` `provider.json` and `provenance.json` bind `license` to a newly retained `https://www.rijkswaterstaat.nl/copyright` HTML recording with its verbatim CC0 text, set `citation` to `null`, and label `"Bron: Rijkswaterstaat – Waterwebservices"` as a suggested citation in `docs/providers/nl_rws.md`.
3. **Negative enforcement proven:** Tampering with or paraphrasing a `verified_public_recording` `exact_text` value (across HTML, PDF, XML, JSON, JSON-LD, or JavaScript recordings) raises `FatalContractError` in both unit tests and `read_catalogue_sources` / certification checks.
4. **Repository quality gates pass:**
   - `uv run pytest --logic-only`
   - `uv run ruff check` and `uv run ruff format --check`
   - `uv run ty check src`
   - `verification-evidence` archive validation (`uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`) and controlled `verify.py` runs covering the updated providers and `tests/test_catalogue_origin_certification.py`.
