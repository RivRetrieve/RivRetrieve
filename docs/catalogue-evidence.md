---
description: Machine-readable Croissant 1.0 JSON-LD catalogue evidence profile (Profile 3) and offline provenance resolution in RivRetrieve.
---

# Catalogue evidence

## Profile 3

Profile URI: `https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/catalogue-evidence.md#profile-3`.

`describe(provider)` reads the packaged Croissant 1.0 JSON-LD offline. Its
`schemaVersion` identifies this profile. `version` and `datePublished` still name
the source catalogue date, when established. The descriptor describes relational files without expanding the national acquisition
graph. Individual fact lineage can be resolved offline when needed.

### Packaged files and trust boundary

The descriptor declares exact identities for `provider.json`, `products.parquet`,
`stations.parquet`, `station_products.parquet`, `provenance.json`, and the five
evidence Parquets below. Catalogue publication also includes `format.json` (version 4,
recording `provenance_sha256` alongside the format version), `source_series.parquet`,
`physical_facts.parquet`, and `series_claims.parquet`. A catalogue with explicit
`build_inputs` includes `station_metadata.parquet` and `metadata_fields.json`;
providers with packaged lookup tables also include `monitoring_locations.json` or
`station_codes.json`. Each distribution records its relative `contentUrl`,
SHA-256, byte count (`contentSize`) and media type.

Native tables are archive inputs, not packaged files. A descriptor's `isBasedOn`
link preserves the historical native-table Git identity when established. It does
not locate the current archived input. The header's `build_inputs` identifies
which archive members the build actually adopted.

Validate the descriptor distributions and the schema-version-3 header against the
actual supplied bytes before reading relations. The header's `files` key set is
exactly the five evidence basenames. Each value's `path` equals its key. Absolute
paths, URL authority, directories, parent traversal and symlinks are not permitted.
The composition root reads those exact local files; no resolver discovers files or
fetches an agency. Header identities also carry exact row counts and schema version.

The header preserves ordered source records, descriptions, transformation
declarations, withholding and row-locator requirements. Source records preserve
issuer, operator, evidence recording identities, source statements and private
verification states. They do not inline acquisitions. Private verification remains
redacted. This profile does not publish private source bodies or interpret licences.

### Explicit build and archived support

`header.build_inputs` records an explicit executable build reference, authored
code declarations, and adopted retained inputs. Each code reference names the
owning repository, a full Git revision, a repository path and a symbol.
Library transformations refer to RivRetrieve; reviewed evidence ledgers and
source-certification verifiers can refer to the private archive. These safe
references identify code without granting access or publishing restricted contents. A null
symbol names a whole authored file, such as a reviewed ledger; executable
references require a symbol. Each retained input names its archive revision, collection, manifest digest, artifact,
member digest and byte size. Consumer and verifier paths remain in the restricted
archive receipt; packaged references contain neither locator. Archive `role`
describes the material; build `usage`
describes how this catalogue uses it. Neither classification substitutes for the
other.

Each adopted input lists the exact existing source or native fact names it
supports. These references must resolve to bound facts. Equal digests do not merge
distinct archive members. Adding a member to the archive does not adopt it into a
catalogue. `build_inputs.inputs` records consumed build inputs. Separately,
`build_inputs.support` records reviewed supporting members after complete positive
source checks. Each supporting member names its fact dependencies,
`verification_kind="full_positive"`, and the verifier's exact code reference.
A `member_selector`, when present, preserves an established member name inside
an archived container. Public references omit local verifier paths. This support
record is distinct from archive integrity checks and native-table rebuilds.

In serialized normalized headers, `build_inputs.encoding_version=1` stores exact
support member identities once in `support_references`, and verifier code identities
once in `support_verifiers`. Each support entry retains its facts, member selector
and verification kind, with integer `reference` and `verifier` indices into those
pools. Indices must resolve; pool identities must be unique and all must be used.
Decoding restores the logical build-input models and shares the pooled identity
objects across their support entries. Equal digests alone do not merge identities.
The build/CLI input JSON remains the separate, uninterned logical representation.
`provenance.json` uses compact JSON; the five evidence relations are unchanged.

Historical headers can omit `build_inputs`; new publication requires explicit
inputs. See [verification evidence](maintenance/evidence.md) for controlled archive
access and genuine-input checks.

Transformation declarations retain separate `executable` and `declaration` code
references. Catalogue transformations identify the provider's catalogue builder;
metadata transformations identify the shared projection or the explicit provider
implementation that supplies the projected fields. Provider declarations
map each observation transformation group to its actual operation: Canadian HYDAT
row construction, Swiss parsing, or shared Czech and Lithuanian physical conversion.
These references do not claim that observations were processed during the catalogue
build. Authored constants have a declaration and no executable
reference. The build's composition entry point remains in `build_inputs.build`.
These code identities do not replace source acquisition methods, times or request
scopes.

### Station metadata support

`station_metadata.parquet` is a wide table at `(provider_id, station_id)` grain
holding the seven shared core storage columns (`provider_id`, `station_id`,
`station_name`, `water_body_name`, `drainage_area_km2`, `elevation_m`,
`elevation_datum`) followed by the provider's verbatim typed extra columns
(`in_extra=True`), including `source_scopes` (`List(String)`) on partial
multi-source providers. Canonical geometry (`latitude`, `longitude`, `crs`) is
joined at read time from `stations.parquet`.

The companion `metadata_fields.json` catalog records schema-level metadata for
every declared field and is read offline by `rr.metadata_fields(...)`. Each
entry stores `provider_id`, `column`, `source_field`, `core_column`, `in_extra`,
`dtype`, `source_unit`, `datum`, `datum_column`, `source_scope`, `support_fact`,
`datum_support_fact`, `description`, and `reference_url`. `metadata_fields.json`
is listed in `croissant.json`'s `distribution`.

For each declared field, `support_fact` names an exact `metadata.<source_field>`
fact, or `metadata.<source_scope>.<source_field>` for a scoped field; native
datum-field rows (`core_column="elevation_datum"`) reference their owning
elevation field's `.datum` fact (`metadata.<elevation_source_field>.datum` or
`metadata.<source_scope>.<elevation_source_field>.datum`).
`datum_support_fact`, when present on an `elevation_m` row, names that same
`.datum` fact. The synthesized `source_scopes` column carries `support_fact=null`. In
`croissant.json`, each supported `cr:Field` in the `station_metadata` RecordSet
carries a `subjectOf` CreativeWork fact locator (or list of locators when
multiple source fields map into one shared core column) pointing to
`provenance_facts.parquet`, and `elevation_datum` carries the
`datum_support_fact` locators from its associated `elevation_m` fields.

A metadata fact records the actual projection implementation and field declaration.
Its dependencies identify the adopted source values and any supporting definitions.
A default historical-native projection must match the native values exactly.
An explicit projection names its actual sources instead of inheriting historical
native lineage. A station-to-site projection also records the native association
used to link those records. Datum support establishes the association between a
datum and that particular elevation field; it does not create an elevation value.

Every row in `station_metadata.parquet` matches the canonical station identities
in `stations.parquet` exactly. Providers declaring zero metadata fields package
an empty JSON array `[]` in `metadata_fields.json` and null shared core metadata
columns. The [station metadata guide](station-metadata.md) explains core
harmonization, verbatim extra columns, and how `source_scopes` distinguishes
sub-source absence from published null values.

### Fixed physical relations

All integer keys are `UInt32`. Strings use Parquet string columns. Material byte
counts are `Int64`. `?` means nullable. Every other column and every list member is
non-null. The physical column order below is normative.

| Relation and basename | Columns in physical order |
| --- | --- |
| facts: `provenance_facts.parquet` | fact_id:UInt32, name:String, carrier:String?, station_id:String?, product_id:String?, locator_role:String? |
| acquisitions: `provenance_acquisitions.parquet` | acquisition_key:UInt32, source_ordinal:UInt32, acquisition_ordinal:UInt32, acquisition_id:String, method:String, instant_type:String, description_id:UInt32, requested_from:List(String), retrieved_at_start:String?, retrieved_at_end:String?, recording_ids:List(String), material_filename:String?, material_sha256:String?, material_byte_count:Int64? |
| bindings: `provenance_bindings.parquet` | binding_id:UInt32, fact_group:String, source_ordinal:UInt32?, acquisition_key:UInt32?, transformation_id:UInt32? |
| binding_facts: `provenance_binding_facts.parquet` | binding_id:UInt32, position:UInt32, fact_id:UInt32 |
| external_inputs: `provenance_external_inputs.parquet` | binding_id:UInt32, position:UInt32, source_ordinal:UInt32?, fact_id:UInt32 |

Croissant RecordSets are named `provenance_` plus the relation name. Every column
has its exact extraction source and scalar `dataType`. List columns declare
`isArray: true`, `arrayShape: "-1"`. RecordSet keys are `fact_id`,
`acquisition_key`, `binding_id`, and `(binding_id, position)` for each edge table.
Croissant `references` connects foreign `fact_id`, `binding_id`, and
`acquisition_key` to the exact owning file and column, using standard
`fileObject` and `extract.column`. This is the same key exposed by its owning
RecordSet Field. Physical-column references support the reference loader's actual
extraction; its cross-RecordSet `references.field` path currently fails when a join
receives a record generator rather than a DataFrame. No loader patch or bypass is
required. A reference is a foreign-key relation, not an instruction to interpret
a Parquet file as an RDF graph.

The physical widths, nullable shapes, header-array indices, ownership constraints
and tuple order are profile rules enforced by the evidence validator. Croissant
alone does not certify them. Empty tables carry the same complete schema.

IDs are unique contiguous zero-based original positions. Source-local acquisition
ordinals preserve acquisition order. Descriptions and transformation declarations
are deduplicated only by exact value in first-occurrence order. Binding membership
and external input positions preserve original tuple order and repeated inputs.
Names and fact groups are unique. Every fact has exactly one producer or withholding
account. Bindings are either an exact source/acquisition pair or a transformation,
never both. All references, source ownership and statement acquisition links must
close. Runtime observation acquisitions cannot ground packaged catalogue facts,
directly or transitively. Cycles and incompatible absence markers are rejected.

`source_ordinal` indexes `header.source_records`. `description_id` indexes
`header.descriptions`. `transformation_id` indexes `header.transformations`.
Acquisitions preserve ordered retrieval locations, retrieval instants or intervals,
recording IDs and optional material identities. A public location can be an
endpoint used as retrieval context rather than a complete replay URL. For filtered
Hub'Eau site responses, descriptions state this limit; exact request filters remain
in the private archive. Equal public endpoints do not merge separate acquisitions.
These records are not campaign summaries.
A material identity is all three material columns present or all three null.

### Exact fact and row location

Every canonical Croissant Field has `subjectOf` containing a standard CreativeWork
locator. Its `identifier` is the exact `facts.name` key. Its `url` names the fact
relation, and `conformsTo` names this profile. This locator is not an inline RDF
ancestor. RecordSets reference the locator schema, not a national list of row nodes.

A non-row fact has all four locator columns null. A station locator has carrier
`station`, exact station ID and role, with null product ID. A station-product
locator has carrier `station_product`, exact station ID, exact product ID and role.
Non-null locator keys are unique. Availability uses role `availability`. Required
roles cover every exact canonical key, including unknown availability. Fact names
are checked against literal established key productions. Never split or truncate
an ID, generate a station × product cross-product or replace a source fact with a
derived name. Unlocated facts remain individually selectable by exact name.

Availability and its precise reason belong to the canonical station-product row.
They are not duplicated in the evidence tables or inferred from acquisition text.

### Offline Python and Polars inspection

Load validated Profile 3 catalogue evidence on demand with `rr.provenance(provider)`.
The loader checks `format.json` `provenance_sha256` against `provenance.json`, verifies
all five relation SHA-256 digests, checks DAG closure and row locators, and verifies
that `provider.json` terms match `verified_catalogue_terms`. Each call returns a
`CatalogueEvidence`. Access source words through `evidence.header.source_records`;
inspect acquisition records through Polars relations.

```python
import polars as pl
import rivretrieve as rr

selection = rr.find(provider="ba_fhmzbih", station="2101-B", quantity="temperature")
evidence = rr.provenance("ba_fhmzbih")
row = rr.series(selection).row(0, named=True)
fact = evidence.facts.filter(
    (pl.col("station_id") == row["station_id"])
    & (pl.col("product_id") == row["product_id"])
    & (pl.col("locator_role") == "availability")
)
producer = fact.join(evidence.binding_facts, on="fact_id").join(
    evidence.bindings, on="binding_id"
)
# This availability fact is transformed from an acquired workbook fact.
inputs = producer.select("binding_id").join(evidence.external_inputs, on="binding_id")
input_facts = inputs.select("fact_id").join(evidence.facts, on="fact_id")
input_producers = input_facts.join(evidence.binding_facts, on="fact_id").join(
    evidence.bindings, on="binding_id"
)
direct = input_producers.join(evidence.acquisitions, on="acquisition_key")
# For other transformed facts, follow their exact dependencies in the same way.
# source_ordinal identifies the issuing source, not an inferred measurement producer.
```

To archive validated catalogue provenance inside an exported bundle and inspect it later
offline without reading current packaged catalogues, export with `include_provenance=True`
and call `rr.bundle_provenance(bundle_bytes)`:

```python
archival_bundle = rr.to_bundle(selection, include_provenance=True)
archived = rr.bundle_provenance(archival_bundle)
archived_header = archived["ba_fhmzbih"].header
```

For catalogue-maintenance work, the internal pure resolver supplies standard
JSON-LD for exact fact names. It takes validated evidence and performs no network
requests. This internal interface is not a public observation API. The optional
`CanonicalPair` input requires a canonical availability row, not a series-inspection
row: `rr.series` describes source identities and does not certify availability.
Install `rdflib` separately to run the RDF consumer portion below, for example
with `uv run --with rdflib python your_script.py`.

```python
from rivretrieve._internal.catalogues.evidence_graph import (
    FactSelection, resolve_evidence,
)

graph_document = resolve_evidence(
    evidence, FactSelection(names=(fact["name"].item(),))
)
# Optional consumer dependency, not imported by RivRetrieve:
import json
from rdflib import Graph
graph = Graph().parse(data=json.dumps(graph_document), format="json-ld")
```

The result's `about` selects exact fact nodes. Follow `isBasedOn` from those nodes
through binding nodes and their exact external inputs to acquired materials.
`hasPart` on each binding retains its ordered multi-output membership. Acquisition
`about` explicitly links the issuing source. `license`, `citation` and `usageInfo`
explicitly reference that source's statement nodes; each exact quotation appears
once. Recording nodes retain the declared public retrieval URLs, instants, digests and
source-local IDs. The acquisition description distinguishes retrieval context from
an exact request URL when private request filters are omitted.
Their `historical_repository_path` property preserves an acquisition-era path;
it is not an active relative `contentUrl`.

A source or native fact's `citation` links the adopted archived members that
support that fact. Each member node records its exact archive membership, digest,
size, role and usage, without a private member path or download URL. Only members
supporting the selected facts or their ancestors appear. A transformation's
`subjectOf` separates executable implementation and authored declaration references,
each with a revision-pinned code URL and symbol in its owning repository.
A private reference requires archive access to inspect; offline fact traversal
does not fetch it.

Corroborating material is separately labelled under `citation`, outside historical
`isBasedOn` ancestry. Deliberate withholding uses `rr:absence`. No other extension
predicate is introduced. Private locations are not promoted to download URLs.

Full metadata JSON serialization is explicit and proportional to relation size:
`model_dump(mode="python")` carries DataFrames, while `model_dump(mode="json")`
and `model_dump_json()` carry the header plus five column-oriented dictionaries.
The strict JSON parser accepts that normalized shape. A JSON value round-trip is
not a certificate of possession of the original digest-bound Parquet bytes.
Discovery, fetch and describe do not call full serialization or expand this graph.


### Unacquired station-product facts

An explicitly unknown candidate availability is not a claim of source silence.
A row-scoped `station_product:<station_id>:<product_id>.availability` fact can be
an `absence_marker` with `marker_value=unknown` and a withheld external input whose
reason is `no_acquisition_record_established`. The exact station/product must exist
in the emitted catalogue and its availability must be `unknown`. Row-locator
completeness still covers every candidate. Nonexistent pairs, misspelled roles,
other row-scoped fields and mismatched marker values are rejected.

The two nullable `station_product.published_record_start_date` and
`station_product.published_record_end_date` column facts also admit an explicit
`null` absence marker when their acquisition is unestablished. Probed windows and
station operating periods do not become published product record bounds.
Nested input validation, normalized evidence validation and final carrier-value
validation enforce the same narrow vocabulary. This extends supported absence
carriers without weakening source attribution or treating an unknown as unavailable.
