# Spain: MITECO & CEDEX Anuario de Aforos (`es_cedex`) — source, scope and access

Establish Step 1 of the `es_cedex` provider port: who measures and publishes
Spain's *Anuario de Aforos* river hydrometric data, which basins, stations, and
observation products RivRetrieve will cover in v1, which programmatic routes
and access kind are adopted, what TLS/transport constraints exist, and under
what terms and attribution wording the data may be reused. Later Efforts build
the station catalogue, series semantics, retrieval behavior, provider
integration, verification, and user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451), Step 1 of
[Program #341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/es-cedex` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/es-cedex` already exists on GitHub
(branched from `main`); reuse it. Step 1 itself makes **no provider code or
catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧` when Step 1 execution starts), and the safe public handoff summary
on `#1451`. Earlier notes in `#341` (2026-09-22 and 2026-11-28) are leads to
verify against retained genuine originals, not adopted authority.

## Source and access

- **Publisher and network:** Co-edition of **Ministerio para la Transición
  Ecológica y el Reto Demográfico (MITECO / MITERD)** (statutory owner under
  Art. 33 of *Ley 10/2001, de 5 de julio, del Plan Hidrológico Nacional*) and
  **Centro de Estudios Hidrográficos (CEH) del CEDEX** (*Centro de Estudios y
  Experimentación de Obras Públicas*, Ministerio de Transportes y Movilidad
  Sostenible — MITMS). Data originate from the *Red Integrada de Estaciones de
  Aforos (SAIH-ROEA)* operated by **9 *Confederaciones Hidrográficas***
  (Miño-Sil, Cantábrico, Duero, Tajo, Guadiana, Guadalquivir, Segura, Júcar,
  Ebro) plus **Augas de Galicia – Xunta de Galicia** (Galicia Costa).
- **Current edition and cadence (probed 2026-12-20):** Annual hydrological-year
  publication. The live portal serves edition **2021–2022**
  (`AnuarioMemoria_2021_2022.pdf` dated April 2026; `default.asp` updated
  `16/09/2026`; `afliq.csv` `Last-Modified: 2025-12-11`), spanning `1911/1912`
  through hydrological year `2021–2022`.
- **Provider identity and adopted access kind:** `provider_id` is `es_cedex`.
  Adopt anonymous **`BulkStore`** (`required_credentials=()`,
  `optional_credentials=()`) over the **10 per-basin `afliq.csv` files**
  discovered dynamically from
  `https://ceh.cedex.es/anuarioaforos/demarcaciones.asp` (following the
  multi-artifact `BulkStore` pattern established by `cl_dga`). Offline
  catalogue builds in Step 2 use the 10 per-basin `estaf.csv` files plus
  companion lookup tables (`cdr.csv`, `gr_cuenca.csv`, `muni.csv`, `prov.csv`)
  and `Descripción_Tablas_Mto.pdf`.
- **Route reachability and URL quirks (probed 2026-12-20; retain and verify in
  Step 1):**
  - `https://ceh.cedex.es/robots.txt` returns a soft-404 (`HTTP 200` with HTML
    `<title>ERROR 404</title>`) — no crawler restrictions.
  - `demarcaciones.asp` links 10 basin index pages:
    `GALICIA COSTA_csv.asp`, `CANTABRICO_csv.asp`, `DUERO_csv.asp`,
    `EBRO_csv.asp`, `GUADALQUIVIR_csv.asp`, `GUADIANA_csv.asp`,
    `JUCAR_csv.asp`, `MINO_SIL.asp` (note: omits `_csv`), `SEGURA_csv.asp`,
    and `TAJO_csv.asp`.
  - File `href` attributes on basin pages point to `ceh-flumen64.cedex.es`
    (`301` → `ceh.cedex.es`), use Windows backslash (`\`) separators, and
    include a space (`GALICIA COSTA`) and non-ASCII `Ñ` (`MIÑO-SIL`).
  - All 10 `estaf.csv` (**0.35 MB** total) and all 10 `afliq.csv`
    (**460.36 MB** total: `11.29 MB` Galicia Costa up to `124.72 MB` Ebro)
    returned `HTTP 200` with `Content-Length`, `ETag`, `Last-Modified`, and
    `Accept-Ranges: bytes`.
- **TLS compatibility constraint (applies to Step 1 capture and carries forward
  to Steps 4–5):**
  - Default OpenSSL 3.5.6 (`requests`) fails against `ceh.cedex.es` with
    `ConnectionResetError(54)` because the server only negotiates **static RSA
    key exchange** (`TLSv1.2`, `AES256-GCM-SHA384`, without ECDHE/DHE).
  - Enabling `DEFAULT:AES256-GCM-SHA384` succeeds on **both** OpenSSL 3.5.6 and
    macOS LibreSSL 2.8.3 without lowering security level to `@SECLEVEL=1`
    (which fails on LibreSSL with `No cipher can be selected`). Step 1 capture
    needs this cipher setting when probing and archiving `ceh.cedex.es` (and
    `ceh-flumen64.cedex.es` redirects), whereas Step 2 builds offline from
    archived inputs.
  - Because `RivRetrieve` enforces `TID251` (no direct HTTP client imports in
    provider modules) and `src/rivretrieve/_internal/transport.py` does not yet
    expose a host-scoped TLS cipher compatibility option, Steps 4–5 must add
    host-scoped TLS cipher compatibility inside shared transport (e.g., via
    `PublisherServicePolicy` or transport policy) rather than weakening TLS
    globally or adding provider-local HTTP clients.
- **Request pacing and published limits:** Neither MITECO nor CEDEX publishes a
  numeric request-rate limit (only general non-abusive use wording in
  `aviso_legal.htm`). Use conservative pacing during Step 1 probes and treat a
  bounded multi-artifact bulk policy (aligned with `cl_dga`'s bulk transfer
  baseline) as the working direction for Steps 4–5 unless Step 4 observes
  throttling.

## Settled product and station scope

### In-scope observation products (v1)

Scope v1 strictly to the two daily river-station columns in `afliq.csv`
(`indroea;fecha;altura;caudal`). Descriptions below are working scope
descriptions from `Descripción_Tablas_Mto.pdf` and live probes; formal physical
meaning, units, decimal/missing-value encodings, day and hydrological-year
semantics, vertical references, and any source annotations are established
independently in Step 3
([#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453)).

1. **Daily river discharge** (`caudal`, documented as *Caudal medio diario*,
   `m³/s`).
2. **Daily river stage** (`altura`, documented as *Altura media diaria*, `m`).

### In-scope basins and stations (v1)

- **All 10 basins and all `1,508` river gauging stations** in `estaf.csv`
  (`1,457` across the 9 *Confederaciones Hidrográficas* + `51` in Galicia
  Costa; `953` in service `serv=1` and `555` historical/decommissioned
  `serv=0`, per `AnuarioMemoria_2021_2022.pdf` p. 20). Retain both active and
  historical stations, preserving operational status (`serv`) as descriptive
  metadata in Step 2.
- **Geographic boundary vs. regional Spanish providers:** Covers Spain's 9
  inter-community basins (including Catalan rivers inside the Ebro basin such
  as the Segre) plus Galicia Costa. It does **not** cover other
  intracomunitaria river basins — notably Catalonia's internal basins
  (*Conques Internes de Catalunya*, tracked separately as `es_aca` in
  [#542](https://github.com/RivRetrieve/RivRetrieve/issues/542)), Basque
  internal basins, Andalusian intracomunitaria basins, or the Balearic and
  Canary islands. Document this boundary clearly for users in Step 7.

### Explicit exclusions (out of v1 scope)

- **Non-river station networks:** Canals (`canal.csv` / `afliqc.csv`),
  reservoirs (`embalse.csv` / `afliqe.csv`), and evaporimetric stations
  (`estev.csv` / `evap.csv`).
- **Non-daily and derived summary tables:** Monthly, annual, instantaneous
  monthly-maximum, and statistical summary tables (`mensual_*`, `anual_*`,
  `afliqi.csv`, `extremos_*`, `estadis_*`).
- **River water temperature:** Verified absent on 2026-12-20 from
  `Descripción_Tablas_Mto.pdf` and `afliq.csv`. The only temperature columns in
  the *Anuario de Aforos* (`temedmax`, `temedmin`, `temedsec1..3`,
  `temedhum1..3` in `evap.csv`) are monthly **air** temperatures at
  evaporimetric stations.
- **Alternative retrieval routes:** Keep the stateful per-station ASP form
  (`estaf-datos_descarga.asp`) and MITECO's lagging IDE archive
  (`TablaAnuario2020-21.zip`, one edition behind CEDEX) out of scope.

## Terms, licence, and attribution

Live inspection on 2026-12-20 established an explicit free-reuse authorization
from MITECO alongside restrictive site-wide boilerplate on CEH/CEDEX:

- **MITECO free-reuse authorization and statutory RISP basis:**
  - MITECO's *Anuario de Aforos* IDE download page
    (`https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html`)
    states verbatim (verified in raw UTF-8 HTML bytes):
    > `Esta información se puede usar de modo libre y gratuito siempre que se mencione al Ministerio para la Transición Ecológica y el Reto Demográfico como autor y propietario de la información de la siguiente manera: Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico».`
  - MITECO's official legal notice
    (`https://www.miteco.gob.es/es/atencion-al-ciudadano/aviso-legal.html`)
    explicitly cites **Ley 27/2006** (environmental information access),
    **Ley 37/2007** (public-sector information reuse / RISP), and
    **Real Decreto 1495/2011** art. 7, authorizing full or partial reuse
    without prior express authorization provided the source is cited.
- **CEH/CEDEX site-wide boilerplate and data caveats:**
  - `https://ceh.cedex.es/web/aviso_legal.htm` (linked from `Pie.htm` on
    `ceh.cedex.es/anuarioaforos/default.asp`) uses restrictive
    website-copyright boilerplate (*"copias privadas autorizadas siempre que
    los elementos reproducidos no sean cedidos posteriormente a terceros..."*)
    with the carve-out *"a menos que se cuente con la autorización del titular
    de los correspondientes derechos o ello resulte legalmente permitido"*.
  - CEDEX pages (`default.asp`, `estaf-datos*.asp`) and
    `AnuarioMemoria_2021_2022.pdf` (§5.1 *Alerta sobre los datos*) warn that
    parts of the data are provisional/informative, subject to later revision,
    and may have rating-curve or station-homogeneity limits (including omitted
    high/low flows on some Cantábrico, Guadiana, and Guadalquivir gauges, and
    stage-only years).
  - Neither MITECO, CEDEX, nor their `datos.gob.es` catalogue entries
    (`e05068001-sistema-de-informacion-del-anuario-de-aforos` and
    `e00125801-anuario-de-aforos`) declares a structured SPDX licence
    identifier.
- **Settled Step 1 decision:**
  - **Proceed without agency correspondence** on MITECO's explicit free-reuse
    authorization and Spanish Ley 37/2007 RISP basis. Do not send external
    emails to CEDEX or MITECO without explicit maintainer authorization.
  - **Target `provider.json` representation (for Step 2):** Leave `license` as
    `null`; record MITECO's verbatim `Condiciones` clause as `kind="terms"`;
    record MITECO's prescribed attribution wording
    (`Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`)
    as `kind="citation"`. Verify every substring verbatim against raw retained
    response bytes so `verified_public_recording` `exact_text` parity passes
    with no paraphrase or translation inside `exact_text`. Per
    `docs/catalogue-provenance.md`, keep each issuing body's statements on that
    body's own `SourceRecord` in Step 2: bind `provider.citation` solely to
    MITECO as statutory owner/issuer, and keep CEH–CEDEX as portal `operator`
    or a separate `SourceRecord` whose `aviso_legal.htm` stays on CEH's
    material rather than being merged into MITECO's `provider.citation`
    binding.
  - Retain verbatim recordings of **both** MITECO (`anuario-de-aforos.html`,
    `aviso-legal.html`) and CEH/CEDEX (`aviso_legal.htm`, `default.asp`,
    `estaf-datos.asp?indroea=1080`,
    `estaf-datos_dia.asp?indroea=1080&ano_hidr=2010`,
    `AnuarioMemoria_2021_2022.pdf`) in `RivRetrieve/verification-evidence`, and
    document CEH–CEDEX, the 10 basin authorities, CEH's site-wide legal notice /
    informative-only & provisional caveats, and a clearly labeled suggested
    citation in Step 7 (`docs/providers/es_cedex.md`).

## Downstream handoffs (out of Step 1 scope)

- **Step 2 ([#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452)):**
  Station catalogue and metadata from all 10 `estaf.csv` files + companion
  lookup CSVs (`cdr.csv`, `gr_cuenca.csv`, `muni.csv`, `prov.csv`), verifying
  packed DMS WGS84 (`longwgs84`, `latwgs84`) sign/format edge cases across all
  1,508 stations, `suprest` vs. `suprcnc` catchment-area mapping, `serv`
  status, and station-product presence against `afliq.csv`.
- **Step 3 ([#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453)):**
  Series identity and physical meaning for `afliq.csv` (`altura`, `caudal`),
  confirming dot-decimal and empty-cell encodings vs. sentinels, stage-only
  years, day/hydrological-year/time-zone semantics across all 10 basins,
  vertical references, and any `AnnotationSchema` candidates.
- **Step 4 ([#1454](https://github.com/RivRetrieve/RivRetrieve/issues/1454)):**
  Dynamic `demarcaciones.asp` URL discovery and normalization, host-scoped
  shared-transport TLS cipher compatibility (`DEFAULT:AES256-GCM-SHA384` under
  `TID251`), multi-artifact `BulkStore` download/staleness/compile lifecycle,
  and empty/null/error semantics.
- **Steps 5–8 ([#1455](https://github.com/RivRetrieve/RivRetrieve/issues/1455)–[#1458](https://github.com/RivRetrieve/RivRetrieve/issues/1458)):**
  `BulkStore` provider integration on `port/es-cedex`, stratified 10-basin
  verification and bounded observational comparison (`n > 0` overlapping pairs,
  evaluating `E-STREAMS` / regional Spanish datasets), user documentation
  (`docs/providers/es_cedex.md`), and Step 8 manual review by `@thiagovmdon`
  before merging `port/es-cedex` into `main` and ticking `#870`.

## Evidence, verification, and handoff

No `es_cedex` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `es_cedex`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/es-cedex` and `#1451`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Stage temporary captures
   and the independent `archive fetch` validation directory **outside source
   checkouts** per `docs/maintenance/evidence.md`. Capture, publish, and
   register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence` (validated via `python -B -m archive validate`
   and an independent `python -B -m archive fetch` check per the archive README)
   covering:
   - `https://ceh.cedex.es/robots.txt` (soft-404 witness);
   - CEDEX portal and legal pages: `https://ceh.cedex.es/anuarioaforos/default.asp`,
     `https://ceh.cedex.es/anuarioaforos/demarcaciones.asp`,
     `https://ceh.cedex.es/web/Pie.htm`,
     `https://ceh.cedex.es/web/aviso_legal.htm`, a representative river station
     page (`https://ceh.cedex.es/anuarioaforos/afo/estaf-datos.asp?indroea=1080`)
     capturing station-homogeneity/rating-curve notices, and a representative
     daily page (`https://ceh.cedex.es/anuarioaforos/afo/estaf-datos_dia.asp?indroea=1080&ano_hidr=2010`)
     capturing the *"datos sólamente informativos"* disclaimer;
   - MITECO terms, portal, and `datos.gob.es` records:
     `https://www.miteco.gob.es/es/agua/temas/evaluacion-de-los-recursos-hidricos/sistema-informacion-anuario-aforos.html`,
     `https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html`,
     `https://www.miteco.gob.es/es/atencion-al-ciudadano/aviso-legal.html`,
     `https://datos.gob.es/apidata/catalog/dataset/e05068001-sistema-de-informacion-del-anuario-de-aforos.json`,
     and `https://datos.gob.es/apidata/catalog/dataset/e00125801-anuario-de-aforos.json`;
   - Official CEDEX documentation: `Descripción_Tablas_Mto.pdf` and
     `AnuarioMemoria_2021_2022.pdf`;
   - All 10 basin CSV index pages (`GALICIA COSTA_csv.asp` through
     `TAJO_csv.asp`, including `MINO_SIL.asp`) — confirming the presence of
     links to companion lookup CSVs (`cdr.csv`, `gr_cuenca.csv`, `muni.csv`,
     `prov.csv`; full download deferred to Step 2) — plus live reachability and
     metadata receipts (`HEAD` or bounded range probes recording `HTTP 200`,
     `Content-Length`, `ETag`, `Last-Modified`, `Accept-Ranges`, URL
     normalization, and TLS handshake behavior) across all 10 `estaf.csv` and
     `afliq.csv` targets;
   - Small genuine sample slices (not full 460 MB downloads during Step 1) of
     `estaf.csv` and `afliq.csv` from distinct basins (e.g., Galicia Costa,
     Cantábrico, and Ebro) plus a small `evap.csv` header/sample witness
     substantiating the absence of river water temperature.
   - If a newer yearbook edition (such as `2022–2023`) is live on capture day
     with the same CSV structure and open MITECO reuse terms, record the actual
     retained edition, station counts, and file sizes and note the delta
     against 2026-12-20; pause and escalate to the maintainer only on a
     material contradiction (such as revoked free-reuse terms, removed CSV
     routes, or newly blocked access).
3. **Create the single continuing private research record:** Author
   `research/es-cedex-source-access.md` in `RivRetrieve/verification-evidence`,
   strictly scoped to Step 1 (verified publisher and network facts,
   `robots.txt`, TLS static-RSA diagnosis across OpenSSL/LibreSSL, settled
   scope and exclusions, verbatim MITECO and CEH terms/attribution excerpts
   verified against raw retained bytes, dated live checks, reconciliation
   against `#341`, and material unknowns with downstream impacts). Later
   Efforts extend this same file rather than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals are published and
   merged alongside `research/es-cedex-source-access.md` in
   `RivRetrieve/verification-evidence` and substantiate every source, access,
   terms, and scope claim above, post a concise, safe public handoff summary on
   [#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451) (keeping
   private originals out of public issues and this repository), mark `#1451`
   complete (closed), and ensure `#870` stays `- [ ] 🚧` (not ticked until
   Step 8 merges into `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1451`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
