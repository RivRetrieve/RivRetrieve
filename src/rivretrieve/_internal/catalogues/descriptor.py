"""catalogue descriptor : CatalogueEvidence × OriginDeclarations × CatalogueFiles → JSONLD (pure); publication : JSONLD × DescriptorPath → File."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Literal, TypedDict, cast

import polars as pl

from rivretrieve._internal.catalogue_origins import (
    Authored,
    Documented,
    Field,
    NotPublished,
    OriginDeclarations,
    Withheld,
)
from rivretrieve._internal.catalogues._metadata_v3_shim import SOURCE_METADATA_SCHEMA, source_metadata_frame
from rivretrieve._internal.catalogues.artifact import REQUIRED_ARTIFACT_FILES
from rivretrieve._internal.catalogues.evidence import EVIDENCE_FILENAMES, EVIDENCE_SCHEMAS, CatalogueEvidence
from rivretrieve._internal.catalogues.schemas import PROVIDER_INFO_CATALOG_SCHEMA
from rivretrieve._internal.catalogues.terms import verified_catalogue_terms
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.station_metadata import (
    METADATA_FIELD_CATALOG_FILENAME,
    validate_v4_metadata_table,
)

ABSENCE_NAMESPACE = "https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/catalogue-absence.md#"


PROFILE_URI = "https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/catalogue-evidence.md#profile-3"


def _fact_locator(fact: str) -> dict[str, object]:
    return {
        "@type": "sc:CreativeWork",
        "identifier": fact,
        "url": "provenance_facts.parquet",
        "conformsTo": PROFILE_URI,
        "description": "Select the exact name key in provenance_facts.",
    }


def _evidence_record_sets() -> list[dict[str, object]]:
    keys = {
        "facts": ("fact_id",),
        "acquisitions": ("acquisition_key",),
        "bindings": ("binding_id",),
        "binding_facts": ("binding_id", "position"),
        "external_inputs": ("binding_id", "position"),
    }
    targets = {"fact_id": "facts", "binding_id": "bindings", "acquisition_key": "acquisitions"}
    records: list[dict[str, object]] = []
    for relation, schema in EVIDENCE_SCHEMAS.items():
        identity = f"provenance_{relation}"
        fields: list[dict[str, object]] = []
        for column, dtype in schema.items():
            array = isinstance(dtype, pl.List)
            field: dict[str, object] = {
                "@id": f"{identity}/{column}",
                "@type": "cr:Field",
                "dataType": _data_type(
                    pl.Schema({"item": dtype.inner})["item"] if isinstance(dtype, pl.List) else dtype
                ),
                "source": {"fileObject": _reference(EVIDENCE_FILENAMES[relation]), "extract": {"column": column}},
            }
            if array:
                field.update(isArray=True, arrayShape="-1")
            if column in targets and targets[column] != relation:
                # Croissant's standard physical-column reference avoids the reference
                # loader's cross-RecordSet generator join; the exact FK is unchanged.
                field["references"] = {
                    "fileObject": _reference(EVIDENCE_FILENAMES[targets[column]]),
                    "extract": {"column": column},
                }
            fields.append(field)
        records.append(
            {
                "@id": identity,
                "@type": "cr:RecordSet",
                "field": fields,
                "key": [_reference(f"{identity}/{column}") for column in keys[relation]],
            }
        )
    return records


class WithheldAbsence(TypedDict):
    kind: Literal["withheld"]
    reason: str


class NotPublishedAbsence(TypedDict):
    kind: Literal["not_published"]
    evidence: str | list[str]


def _context() -> dict[str, object]:
    return {
        "@vocab": "https://schema.org/",
        "@language": None,
        "sc": "https://schema.org/",
        "cr": "http://mlcommons.org/croissant/",
        "dct": "http://purl.org/dc/terms/",
        "rr": ABSENCE_NAMESPACE,
        "conformsTo": "dct:conformsTo",
        "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
        "rr:absence": {"@id": "rr:absence", "@type": "@json"},
        **{
            name: f"cr:{name}"
            for name in (
                "recordSet",
                "field",
                "source",
                "fileObject",
                "extract",
                "column",
                "jsonPath",
                "references",
                "key",
                "isArray",
                "arrayShape",
            )
        },
    }


def _organization(name: str) -> dict[str, str]:
    return {"@type": "sc:Organization", "name": name}


def _reference(identity: str) -> dict[str, object]:
    return {"@id": identity}


def _origin_description(origin: object) -> str:
    if isinstance(origin, Field):
        return f"Native column {origin.native_column}; conversion {origin.conversion.name}."
    if isinstance(origin, Documented):
        return f"Documented value {origin.value}; evidence {origin.evidence}."
    if isinstance(origin, Authored):
        return f"RivRetrieve-authored provider identity {origin.value}."
    if isinstance(origin, NotPublished):
        return f"Not published; evidence {origin.evidence}."
    if isinstance(origin, Withheld):
        return "Source fact withheld because acquisition is not established."
    raise FatalContractError(f"Unsupported catalogue origin: {origin!r}")


def _data_type(dtype: pl.DataType | type[pl.DataType]) -> str:
    resolved = dtype() if isinstance(dtype, type) and issubclass(dtype, pl.DataType) else dtype
    if resolved == pl.Boolean:
        return "sc:Boolean"
    if resolved.is_float():
        return "sc:Float"
    if resolved.is_integer():
        return "sc:Integer"
    if resolved == pl.Date:
        return "sc:Date"
    if isinstance(resolved, pl.Datetime):
        if resolved.time_zone is not None or resolved.time_unit != "us":
            raise FatalContractError(f"Croissant requires naive microsecond Datetime, got {resolved}")
        return "sc:DateTime"
    if resolved == pl.String or isinstance(resolved, pl.Enum):
        return "sc:Text"
    raise FatalContractError(f"No Croissant type for catalogue dtype {resolved}")


def _croissant_field_entry(
    field_id: str,
    column: str,
    dtype: pl.DataType | type[pl.DataType],
    file_object_id: str,
) -> dict[str, object]:
    resolved = dtype() if isinstance(dtype, type) and issubclass(dtype, pl.DataType) else dtype
    if isinstance(resolved, pl.List):
        inner = resolved.inner
        if isinstance(inner, pl.List):
            raise FatalContractError(f"Nested list dtype is unsupported in Croissant: {resolved}")
        return {
            "@id": field_id,
            "@type": "cr:Field",
            "dataType": _data_type(cast("pl.DataType | type[pl.DataType]", inner)),
            "isArray": True,
            "arrayShape": "-1",
            "source": {"fileObject": _reference(file_object_id), "extract": {"column": column}},
        }
    return {
        "@id": field_id,
        "@type": "cr:Field",
        "dataType": _data_type(resolved),
        "source": {"fileObject": _reference(file_object_id), "extract": {"column": column}},
    }


def build_catalogue_descriptor(
    evidence: CatalogueEvidence,
    origins: Sequence[OriginDeclarations],
    files: Mapping[str, bytes],
    *,
    station_metadata_notice: str | None = None,
) -> dict[str, object]:
    """Describe exact packaged bytes and their recorded historical inputs, without IO.

    An optional notice describes only the station-metadata record set. It leaves
    the source's top-level licence and citation quotations unchanged.
    """
    if station_metadata_notice is not None and (
        not isinstance(station_metadata_notice, str)
        or not station_metadata_notice.strip()
        or evidence.header.build_inputs is None
    ):
        raise FatalContractError("A station metadata notice requires nonblank text and a metadata product")
    expected_files = (*REQUIRED_ARTIFACT_FILES, "provenance.json", *EVIDENCE_FILENAMES.values())
    if "format.json" in files or "physical_facts.parquet" in files or "source_series.parquet" in files:
        expected_files += ("format.json", "physical_facts.parquet", "source_series.parquet", "series_claims.parquet")
    is_v4_metadata = evidence.header.build_inputs is not None and METADATA_FIELD_CATALOG_FILENAME in files
    if evidence.header.build_inputs is not None:
        expected_files += ("station_metadata.parquet",)
        if is_v4_metadata:
            expected_files += (METADATA_FIELD_CATALOG_FILENAME,)
    if "monitoring_locations.json" in files:
        expected_files += ("monitoring_locations.json",)
    if "station_codes.json" in files:
        expected_files += ("station_codes.json",)
    if set(files) != set(expected_files):
        raise FatalContractError(
            "Descriptor requires exactly the public catalogue, source-description and evidence files"
        )
    if evidence.header.native_table is not None and not origins:
        raise FatalContractError("Certified catalogue descriptor requires station origins")
    if evidence.header.native_table is not None and evidence.header.native_table.byte_size is None:
        raise FatalContractError("Native table byte size must be established before describing it")
    if json.loads(files["provenance.json"]) != evidence.header.model_dump(mode="json"):
        raise FatalContractError("Descriptor evidence header disagrees with supplied provenance.json")
    for filename, identity in evidence.header.files.items():
        content = files[filename]
        if sha256(content).hexdigest() != identity.sha256 or len(content) != identity.byte_count:
            raise FatalContractError(f"Descriptor evidence file identity disagrees: {filename}")
    provider = json.loads(files["provider.json"])
    if provider["provider_id"] != evidence.header.provider_id:
        raise FatalContractError("Descriptor provider identity disagrees with acquisition provenance")
    tables = {
        "provider": pl.DataFrame([provider], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema),
        **{
            name: pl.read_parquet(BytesIO(files[f"{name}.parquet"]))
            for name in ("products", "stations", "station_products")
        },
    }
    withheld = {fact: item.reason for item in evidence.header.withheld_facts for fact in item.facts}
    canonical_names = [
        f"{carrier}.{column}"
        for carrier, table in zip(("provider", "product", "station", "station_product"), tables.values(), strict=True)
        for column in table.columns
    ]
    canonical_facts = evidence.facts.filter(pl.col("name").is_in(canonical_names))
    bindings = {
        row["name"]: row
        for row in canonical_facts.join(evidence.binding_facts, on="fact_id")
        .join(evidence.bindings, on="binding_id")
        .iter_rows(named=True)
    }
    distributions = [
        {
            "@id": name,
            "@type": "cr:FileObject",
            "contentUrl": name,
            "encodingFormat": "application/json" if name.endswith(".json") else "application/x-parquet",
            "sha256": sha256(contents).hexdigest(),
            "contentSize": f"{len(contents)} B",
        }
        for name in expected_files
        for contents in (files[name],)
    ]
    record_sets: list[dict[str, object]] = []
    for table_name, table in tables.items():
        carrier = {
            "provider": "provider",
            "products": "product",
            "stations": "station",
            "station_products": "station_product",
        }[table_name]
        filename = "provider.json" if table_name == "provider" else f"{table_name}.parquet"
        fields: list[dict[str, object]] = []
        for column, dtype in table.schema.items():
            fact = f"{carrier}.{column}"
            field: dict[str, object] = {
                "@id": f"{table_name}/{column}",
                "@type": "cr:Field",
                "dataType": _data_type(dtype),
                "source": {
                    "fileObject": _reference(filename),
                    "extract": {"jsonPath": f"$.{column}"} if carrier == "provider" else {"column": column},
                },
            }
            if fact not in bindings and fact not in withheld:
                raise FatalContractError(f"Canonical column has no lineage or withheld fact: {fact}")
            field["subjectOf"] = _fact_locator(fact)
            if fact in withheld:
                field["rr:absence"] = WithheldAbsence(kind="withheld", reason=withheld[fact])
            if carrier == "station" and origins:
                if any(column not in declarations for declarations in origins):
                    raise FatalContractError(f"Station column has no origin: {column}")
                declared = [declarations[column] for declarations in origins]
                field["description"] = " ".join(dict.fromkeys(_origin_description(origin) for origin in declared))
                not_published = [origin for origin in declared if isinstance(origin, NotPublished)]
                if not_published:
                    if len(not_published) != len(declared):
                        raise FatalContractError(f"Station column mixes published and absent origins: {column}")
                    references = list(dict.fromkeys(str(origin.evidence) for origin in not_published))
                    field["rr:absence"] = NotPublishedAbsence(
                        kind="not_published", evidence=references[0] if len(references) == 1 else references
                    )
                if any(isinstance(origin, Withheld) for origin in declared):
                    if not all(isinstance(origin, Withheld) for origin in declared):
                        raise FatalContractError(f"Station column mixes established and withheld origins: {column}")
                    if fact in withheld:
                        fields.append(field)
                        continue
                    binding = bindings[fact]
                    if binding["transformation_id"] is None:
                        raise FatalContractError(f"Withheld origin has no recorded transformation: {fact}")
                    input_names = evidence.external_inputs.filter(pl.col("binding_id") == binding["binding_id"]).join(
                        evidence.facts.select("fact_id", "name"), on="fact_id"
                    )["name"]
                    reasons = {withheld[name] for name in input_names if name in withheld}
                    if len(reasons) != 1:
                        raise FatalContractError(f"Withheld origin has no unique recorded reason: {fact}")
                    field["rr:absence"] = WithheldAbsence(kind="withheld", reason=next(iter(reasons)))
            fields.append(field)
        record: dict[str, object] = {"@id": table_name, "@type": "cr:RecordSet", "field": fields}
        record["subjectOf"] = {
            "@type": "sc:CreativeWork",
            "identifier": carrier,
            "name": "Exact catalogue fact locator relation",
            "url": "provenance_facts.parquet",
            "conformsTo": PROFILE_URI,
        }
        row_locators = {
            locator
            for item in evidence.header.withheld_facts
            for locator in item.catalogue_rows
            if locator.carrier == carrier
        }
        if row_locators:
            record["rr:absence"] = {
                "kind": "withheld",
                "reason": next(
                    iter(
                        {
                            item.reason
                            for item in evidence.header.withheld_facts
                            if any(locator.carrier == carrier for locator in item.catalogue_rows)
                        }
                    )
                ),
                "rowCount": len(row_locators),
            }
        elif any(fact.startswith(f"{carrier}.") for fact in withheld):
            record["rr:absence"] = {
                "kind": "withheld",
                "reason": next(iter({reason for fact, reason in withheld.items() if fact.startswith(f"{carrier}.")})),
                "fields": [fact.partition(".")[2] for fact in withheld if fact.startswith(f"{carrier}.")],
            }
        record_sets.append(record)
    if evidence.header.build_inputs is not None:
        metadata = pl.read_parquet(BytesIO(files["station_metadata.parquet"]))
        keys = tables["stations"].select("provider_id", "station_id")
        bound_names = set(evidence.facts.join(evidence.binding_facts, on="fact_id")["name"].to_list())
        if is_v4_metadata:
            try:
                catalog_doc = json.loads(files[METADATA_FIELD_CATALOG_FILENAME].decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise FatalContractError("Packaged metadata_fields.json is invalid JSON") from exc
            if not isinstance(catalog_doc, list):
                raise FatalContractError("Packaged metadata_fields.json must contain a JSON array")
            validate_v4_metadata_table(
                evidence.header.provider_id,
                metadata,
                catalog_doc,
                expected_stations=keys,
                exact_stations=True,
            )
            by_column = {entry["column"]: entry for entry in catalog_doc}
            core_support: dict[str, list[str]] = {}
            for entry in catalog_doc:
                for fact_key in ("support_fact", "datum_support_fact"):
                    fact_name = entry[fact_key]
                    if fact_name is not None and fact_name not in bound_names:
                        raise FatalContractError("Station metadata support facts must resolve bound catalogue facts")
                if entry["core_column"] is not None and entry["support_fact"] is not None:
                    core_support.setdefault(entry["core_column"], []).append(entry["support_fact"])
                if entry["core_column"] == "elevation_m" and entry["datum_support_fact"] is not None:
                    core_support.setdefault("elevation_datum", []).append(entry["datum_support_fact"])
            fields = []
            for column, dtype in metadata.schema.items():
                field = _croissant_field_entry(f"station_metadata/{column}", column, dtype, "station_metadata.parquet")
                entry = by_column.get(column)
                if entry is not None and entry["in_extra"] and entry["support_fact"] is not None:
                    field["subjectOf"] = _fact_locator(entry["support_fact"])
                elif column in core_support:
                    unique_facts = list(dict.fromkeys(core_support[column]))
                    field["subjectOf"] = (
                        _fact_locator(unique_facts[0])
                        if len(unique_facts) == 1
                        else [_fact_locator(fact) for fact in unique_facts]
                    )
                fields.append(field)
        else:
            scoped = source_metadata_frame(keys, metadata)
            if scoped.height != metadata.height:
                raise FatalContractError("Station metadata contains identities outside the canonical catalogue")
            for support_column in ("support_fact", "datum_support_fact"):
                if not set(metadata[support_column].drop_nulls().to_list()) <= bound_names:
                    raise FatalContractError("Station metadata support facts must resolve bound catalogue facts")
            fields = []
            for column, dtype in SOURCE_METADATA_SCHEMA.items():
                field = {
                    "@id": f"station_metadata/{column}",
                    "@type": "cr:Field",
                    "dataType": _data_type(dtype),
                    "source": {"fileObject": _reference("station_metadata.parquet"), "extract": {"column": column}},
                }
                if column in ("support_fact", "datum_support_fact"):
                    field["references"] = {
                        "fileObject": _reference("provenance_facts.parquet"),
                        "extract": {"column": "name"},
                    }
                fields.append(field)
        metadata_record: dict[str, object] = {"@id": "station_metadata", "@type": "cr:RecordSet", "field": fields}
        if station_metadata_notice is not None:
            metadata_record["description"] = station_metadata_notice
        record_sets.append(metadata_record)
    record_sets.extend(_evidence_record_sets())
    descriptor: dict[str, object] = {
        "@context": _context(),
        "@type": "sc:Dataset",
        "name": f"rivretrieve-{evidence.header.provider_id}-catalogue",
        "description": f"Packaged provider, product, station and station-product catalogue for {evidence.header.provider_id}.",
        "conformsTo": "http://mlcommons.org/croissant/1.0",
        "schemaVersion": PROFILE_URI,
        "creator": [
            _organization(issuer)
            for issuer in dict.fromkeys(source.issuer for source in evidence.header.source_records)
        ],
        **verified_catalogue_terms(evidence),
        "distribution": distributions,
        "recordSet": record_sets,
        "subjectOf": {
            "@type": "sc:CreativeWork",
            "url": "provenance.json",
            "name": "Issuing sources, exact statements and evidence declarations",
            "conformsTo": PROFILE_URI,
        },
    }
    if evidence.header.build_inputs is not None:
        descriptor["subjectOf"] = {
            "@type": "sc:CreativeWork",
            "url": "provenance.json",
            "name": "Source acquisitions, adopted archived inputs and executable and authored code references",
            "description": (
                "build_inputs records exact adopted archive members, their supported fact names, "
                "and build and declaration revisions. transformations records executable and "
                "authored declaration references. Historical acquisition identities remain separate."
            ),
            "conformsTo": PROFILE_URI,
        }
    if provider["catalogue_version"] is not None:
        descriptor.update(version=provider["catalogue_version"], datePublished=provider["catalogue_version"])
    native = evidence.header.native_table
    if native is not None:
        if native.byte_size is None:
            raise FatalContractError("Native table byte size must be established before describing it")
        if native.location_kind == "retained":
            from rivretrieve._internal.catalogues.evidence_graph import _retained_input_node

            build = evidence.header.build_inputs
            adopted = (
                []
                if build is None
                else [
                    item
                    for item in build.inputs
                    if item.usage == "native_table"
                    and item.reference.sha256 == native.sha256
                    and item.reference.byte_size == native.byte_size
                ]
            )
            if len(adopted) != 1:
                raise FatalContractError("Retained native table requires one matching adopted archive input")
            material = _retained_input_node("native-table", adopted[0])
            # Execution revisions remain in build_inputs, not the retained byte identity.
            material["additionalProperty"] = [
                item
                for item in cast("list[dict[str, object]]", material["additionalProperty"])
                if item["name"] != "archive_revision"
            ]
            descriptor["isBasedOn"] = material
        else:
            descriptor["isBasedOn"] = {
                "@id": "native-table",
                "@type": "sc:MediaObject",
                "name": (
                    "Historical committed native catalogue build input"
                    if evidence.header.build_inputs is not None
                    else "Committed native catalogue build input"
                ),
                "contentUrl": f"https://github.com/RivRetrieve/RivRetrieve/blob/{native.revision}/{native.repository_path}",
                "sha256": native.sha256,
                "contentSize": f"{native.byte_size} B",
                "creator": _organization("RivRetrieve"),
                "description": "RivRetrieve materialization of the separately attributed source inputs.",
            }
    return descriptor


def write_catalogue_descriptor(
    destination: Path,
    evidence: CatalogueEvidence,
    origins: Sequence[OriginDeclarations],
    files: Mapping[str, bytes],
    *,
    station_metadata_notice: str | None = None,
) -> None:
    descriptor = build_catalogue_descriptor(evidence, origins, files, station_metadata_notice=station_metadata_notice)
    destination.write_text(json.dumps(descriptor, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
