"""Materialize source-series descriptions from a recorded catalogue snapshot."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import polars as pl
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from rivretrieve._internal.catalogues.schemas import (
    CATALOGUE_PHYSICAL_FACTS_SCHEMA,
    CATALOGUE_SOURCE_SERIES_SCHEMA,
    PHYSICAL_EVIDENCE_FIELDS,
    validate_catalogue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    _PLAIN_JSON_ASCII_FULLMATCH,
    CatalogueSeriesClaim,
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    InventoryCompleteness,
    InventorySnapshot,
    PhysicalFacts,
    RestrictionKind,
    ScopeState,
    SeriesScope,
    SourceIdentity,
    SourceSeries,
    SourceUnitCodeDefinition,
    stable_id,
)

if TYPE_CHECKING:
    from datetime import date, datetime

    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.source_series import PhysicalPredicate, SeriesWindow

PARQUET_ROW_GROUP_SIZE = 4096


class SourceDescription(BaseModel):
    """A source coordinate and its established facts, optionally station scoped."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    product_id: str
    station_id: str | None = None
    station_ids: tuple[str, ...] = ()
    series_id: str | None = None
    identity_key: tuple[str | None, ...] | None = None
    native_coordinate: str | None = None
    identity: SourceIdentity
    variant: str | None = None
    facts: tuple[PhysicalFacts, ...]

    @model_validator(mode="after")
    def _validate_description(self) -> SourceDescription:
        if not self.product_id or not self.facts:
            raise ValueError("Source description requires an access product and physical facts")
        if len({facts.facts_id for facts in self.facts}) != len(self.facts):
            raise ValueError("Source description requires unique physical-fact segments")
        if self.identity_key is not None and not self.identity_key:
            raise ValueError("Explicit source identity key cannot be empty")
        return self


class SourceDescriptions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    claims_file: Literal["series_claims.parquet"] = "series_claims.parquet"
    provider_id: str
    descriptions: tuple[SourceDescription, ...]


def physical_facts_to_frame(facts_items: Iterable[PhysicalFacts]) -> pl.DataFrame:
    """Convert unique PhysicalFacts instances to the canonical columnar frame."""
    facts_by_id: dict[str, PhysicalFacts] = {}
    for facts in facts_items:
        previous = facts_by_id.setdefault(facts.facts_id, facts)
        if previous != facts:
            raise FatalContractError(f"Conflicting physical facts for {facts.facts_id!r}")
    if not facts_by_id:
        return pl.DataFrame(schema=CATALOGUE_PHYSICAL_FACTS_SCHEMA.polars_schema)
    rows: list[dict[str, object]] = []
    for facts in facts_by_id.values():
        row: dict[str, object] = {"facts_id": facts.facts_id}
        for field_name in PHYSICAL_EVIDENCE_FIELDS:
            ef: EvidenceFact = getattr(facts, field_name)
            row[field_name] = ef.value
            row[f"{field_name}_state"] = ef.state.value
            row[f"{field_name}_evidence"] = list(ef.evidence)
        row["normalized_unit"] = facts.normalized_unit
        unit_def = facts.source_unit_definition
        if unit_def is None:
            row["source_unit_def_provider_id"] = None
            row["source_unit_def_namespace"] = None
            row["source_unit_def_code"] = None
            row["source_unit_def_unit"] = None
            row["source_unit_def_evidence"] = None
        else:
            row["source_unit_def_provider_id"] = unit_def.provider_id
            row["source_unit_def_namespace"] = unit_def.namespace
            row["source_unit_def_code"] = unit_def.code
            row["source_unit_def_unit"] = unit_def.unit
            row["source_unit_def_evidence"] = list(unit_def.evidence)
        row["clipping_axis"] = facts.clipping_axis.value
        row["label_time"] = facts.label_time
        rows.append(row)
    return pl.DataFrame(rows, schema=CATALOGUE_PHYSICAL_FACTS_SCHEMA.polars_schema)


def physical_facts_from_frame(frame: pl.DataFrame) -> dict[str, PhysicalFacts]:
    """Reconstruct and validate PhysicalFacts keyed by facts_id from a Parquet frame."""
    if frame.schema != CATALOGUE_PHYSICAL_FACTS_SCHEMA.polars_schema:
        raise FatalContractError("physical_facts.parquet has unexpected columns or schema")
    validate_catalogue(frame, CATALOGUE_PHYSICAL_FACTS_SCHEMA, on_issue="raise")
    facts_by_id: dict[str, PhysicalFacts] = {}
    for row in frame.iter_rows(named=True):
        kwargs: dict[str, object] = {"facts_id": row["facts_id"]}
        for field_name in PHYSICAL_EVIDENCE_FIELDS:
            kwargs[field_name] = EvidenceFact(
                value=row[field_name],
                state=EvidenceState(row[f"{field_name}_state"]),
                evidence=tuple(row[f"{field_name}_evidence"]),
            )
        kwargs["normalized_unit"] = row["normalized_unit"]
        def_pid = row["source_unit_def_provider_id"]
        def_ns = row["source_unit_def_namespace"]
        def_code = row["source_unit_def_code"]
        def_unit = row["source_unit_def_unit"]
        def_ev = row["source_unit_def_evidence"]
        if any(val is not None for val in (def_pid, def_ns, def_code, def_unit, def_ev)):
            if any(val is None for val in (def_pid, def_ns, def_code, def_unit, def_ev)):
                raise FatalContractError(f"Partial source_unit_definition columns for facts_id {row['facts_id']!r}")
            kwargs["source_unit_definition"] = SourceUnitCodeDefinition(
                provider_id=def_pid,
                namespace=def_ns,
                code=def_code,
                unit=def_unit,
                evidence=tuple(def_ev),
            )
        kwargs["clipping_axis"] = ClippingAxis(row["clipping_axis"])
        kwargs["label_time"] = row["label_time"]
        try:
            facts = PhysicalFacts.model_validate(kwargs)
        except ValidationError as exc:
            raise FatalContractError(f"Invalid physical facts row {row['facts_id']!r}: {exc}") from exc
        facts_by_id[facts.facts_id] = facts
    return facts_by_id


def source_descriptions_to_frames(value: SourceDescriptions) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Encode SourceDescriptions into normalized (physical_facts, source_series) Parquet DataFrames."""
    all_facts: list[PhysicalFacts] = []
    columns: dict[str, list[object]] = {col.name: [] for col in CATALOGUE_SOURCE_SERIES_SCHEMA.columns}
    pid = value.provider_id
    for item in value.descriptions:
        for facts in item.facts:
            all_facts.append(facts)
        columns["provider_id"].append(pid)
        columns["product_id"].append(item.product_id)
        columns["station_id"].append(item.station_id)
        columns["station_ids"].append(list(item.station_ids))
        columns["series_id"].append(item.series_id)
        columns["identity_key"].append(None if item.identity_key is None else list(item.identity_key))
        columns["native_coordinate"].append(item.native_coordinate)
        columns["identity_namespace"].append(item.identity.namespace)
        columns["identity_published_id"].append(item.identity.published_id)
        columns["identity_description"].append(item.identity.description)
        columns["identity_origin"].append(item.identity.origin)
        columns["identity_evidence"].append(list(item.identity.evidence))
        columns["variant"].append(item.variant)
        columns["facts_ids"].append([facts.facts_id for facts in item.facts])
    facts_frame = physical_facts_to_frame(all_facts)
    series_frame = pl.DataFrame(columns, schema=CATALOGUE_SOURCE_SERIES_SCHEMA.polars_schema)
    return facts_frame, series_frame


def encode_source_descriptions_parquet(value: SourceDescriptions) -> tuple[bytes, bytes]:
    """Encode SourceDescriptions into (physical_facts.parquet, source_series.parquet) bytes."""
    facts_frame, series_frame = source_descriptions_to_frames(value)
    facts_buf = BytesIO()
    facts_frame.write_parquet(facts_buf, compression="zstd", statistics=True, row_group_size=PARQUET_ROW_GROUP_SIZE)
    series_buf = BytesIO()
    series_frame.write_parquet(series_buf, compression="zstd", statistics=True, row_group_size=PARQUET_ROW_GROUP_SIZE)
    return facts_buf.getvalue(), series_buf.getvalue()


def _read_parquet_input(source: bytes | Path | pl.DataFrame) -> pl.DataFrame:
    if isinstance(source, pl.DataFrame):
        return source
    if isinstance(source, bytes):
        return pl.read_parquet(BytesIO(source), low_memory=True)
    return pl.read_parquet(source, low_memory=True)


def validate_source_series_tables(
    physical_facts: bytes | Path | pl.DataFrame,
    source_series: bytes | Path | pl.DataFrame,
    *,
    provider_id: str,
) -> tuple[pl.DataFrame, dict[str, PhysicalFacts], pl.DataFrame]:
    """Read and validate v3 physical_facts and source_series tables without instantiating SourceDescription."""
    try:
        facts_df = _read_parquet_input(physical_facts)
        series_df = _read_parquet_input(source_series)
        facts_by_id = physical_facts_from_frame(facts_df)
        if series_df.schema != CATALOGUE_SOURCE_SERIES_SCHEMA.polars_schema:
            raise FatalContractError("source_series.parquet has unexpected columns or schema")
        validate_catalogue(series_df, CATALOGUE_SOURCE_SERIES_SCHEMA, on_issue="raise")
        if series_df.is_empty():
            if facts_by_id:
                raise FatalContractError("Unreferenced physical facts")
            return facts_df, facts_by_id, series_df

        found_providers = set(series_df["provider_id"].unique().to_list())
        if found_providers != {provider_id}:
            raise FatalContractError(
                f"source_series.parquet provider_id {sorted(found_providers)!r} does not match {provider_id!r}"
            )

        (
            empty_product,
            empty_facts_list,
            empty_identity_key,
            bad_identity_req,
            bad_origin,
            has_station_ids,
            max_facts_len,
        ) = series_df.select(
            (pl.col("product_id") == "").any().alias("_empty_prod"),
            (pl.col("facts_ids").list.len() == 0).any().alias("_empty_fids"),
            (pl.col("identity_key").is_not_null() & (pl.col("identity_key").list.len() == 0))
            .any()
            .alias("_empty_ikey"),
            ((pl.col("identity_namespace") == "") | (pl.col("identity_evidence").list.len() == 0))
            .any()
            .alias("_bad_id_req"),
            (~pl.col("identity_origin").is_in(["catalogue", "response", "mapping"])).any().alias("_bad_orig"),
            (pl.col("station_ids").list.len() > 0).any().alias("_has_sids"),
            pl.col("facts_ids").list.len().max().alias("_max_fids"),
        ).row(0)

        if empty_product:
            raise FatalContractError("Source description requires an access product and physical facts")
        if empty_identity_key:
            raise FatalContractError("Explicit source identity key cannot be empty")
        if bad_identity_req:
            raise FatalContractError("Source identity requires a namespace and evidence")
        if bad_origin:
            raise FatalContractError("Invalid source identity origin")
        if empty_facts_list:
            raise FatalContractError("Source description requires nonempty physical-fact references")

        if has_station_ids and (
            series_df.filter(pl.col("station_ids").list.len() > 0)
            .select(pl.col("station_ids").explode().is_null().any())
            .item()
        ):
            raise FatalContractError("station_ids cannot contain null")
        if series_df["identity_evidence"].explode().null_count() > 0:
            raise FatalContractError("identity_evidence cannot contain null")

        if max_facts_len == 1:
            single_refs = series_df.select(pl.col("facts_ids").list.first().alias("fid"))["fid"]
            if single_refs.null_count() > 0 or (single_refs == "").any():
                raise FatalContractError("Source description requires nonempty physical-fact references")
            used = set(single_refs.unique().to_list())
        else:
            exploded = series_df.select(pl.int_range(pl.len(), dtype=pl.UInt32).alias("_r"), "facts_ids").explode(
                "facts_ids"
            )
            fids = exploded["facts_ids"]
            if fids.null_count() > 0 or (fids == "").any():
                raise FatalContractError("Source description requires nonempty physical-fact references")
            if exploded.select(pl.struct("_r", "facts_ids").is_duplicated().any()).item():
                raise FatalContractError("Duplicate physical-fact references")
            used = set(fids.unique().to_list())

        if used - facts_by_id.keys():
            raise FatalContractError("Missing referenced physical facts")
        if used != facts_by_id.keys():
            raise FatalContractError("Unreferenced physical facts")
        return facts_df, facts_by_id, series_df
    except FatalContractError:
        raise
    except (ValueError, TypeError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Invalid source-series descriptions: {exc}") from exc


def materialize_source_descriptions(
    facts_df: pl.DataFrame,
    series_df: pl.DataFrame,
    *,
    provider_id: str,
    facts_by_id: Mapping[str, PhysicalFacts] | None = None,
) -> SourceDescriptions:
    """Materialize validated columnar physical_facts and source_series tables into SourceDescriptions."""
    resolved_facts = physical_facts_from_frame(facts_df) if facts_by_id is None else facts_by_id
    construct_ident = (
        _fast_ident
        if SourceIdentity is _ORIG_SOURCE_IDENTITY
        else getattr(SourceIdentity, "model_construct", SourceIdentity)
    )
    construct_desc = _fast_desc if SourceDescription is _ORIG_SOURCE_DESCRIPTION else SourceDescription
    identity_cache: dict[tuple[object, ...], SourceIdentity] = {}
    descriptions: list[SourceDescription] = []
    if series_df.height:
        for (
            product_id,
            station_id,
            station_ids,
            series_id,
            identity_key,
            native_coordinate,
            ns,
            pub_id,
            desc_text,
            origin,
            ev,
            variant,
            facts_ids,
        ) in zip(
            series_df["product_id"].to_list(),
            series_df["station_id"].to_list(),
            series_df["station_ids"].to_list(),
            series_df["series_id"].to_list(),
            series_df["identity_key"].to_list(),
            series_df["native_coordinate"].to_list(),
            series_df["identity_namespace"].to_list(),
            series_df["identity_published_id"].to_list(),
            series_df["identity_description"].to_list(),
            series_df["identity_origin"].to_list(),
            series_df["identity_evidence"].to_list(),
            series_df["variant"].to_list(),
            series_df["facts_ids"].to_list(),
            strict=True,
        ):
            ev_tuple = tuple(ev)
            ident_key = (ns, pub_id, desc_text, origin, ev_tuple)
            identity = identity_cache.get(ident_key)
            if identity is None:
                identity = construct_ident(
                    namespace=ns,
                    published_id=pub_id,
                    description=desc_text,
                    origin=cast(Literal["catalogue", "response", "mapping"], origin),
                    evidence=ev_tuple,
                )
                identity_cache[ident_key] = identity
            descriptions.append(
                construct_desc(
                    product_id=product_id,
                    station_id=station_id,
                    station_ids=tuple(station_ids),
                    series_id=series_id,
                    identity_key=None if identity_key is None else tuple(identity_key),
                    native_coordinate=native_coordinate,
                    identity=identity,
                    variant=variant,
                    facts=tuple(resolved_facts[ref] for ref in facts_ids),
                )
            )
    if SourceDescriptions is _ORIG_SOURCE_DESCRIPTIONS:
        return SourceDescriptions.model_construct(
            schema_version=1,
            claims_file="series_claims.parquet",
            provider_id=provider_id,
            descriptions=tuple(descriptions),
        )
    return SourceDescriptions(provider_id=provider_id, descriptions=tuple(descriptions))


def decode_source_descriptions_parquet(
    physical_facts: bytes | pl.DataFrame,
    source_series: bytes | pl.DataFrame,
    *,
    provider_id: str,
) -> SourceDescriptions:
    """Decode and validate v3 columnar Parquet tables back into SourceDescriptions."""
    facts_df, facts_by_id, series_df = validate_source_series_tables(
        physical_facts,
        source_series,
        provider_id=provider_id,
    )
    return materialize_source_descriptions(
        facts_df,
        series_df,
        provider_id=provider_id,
        facts_by_id=facts_by_id,
    )


def catalogue_series(
    artifact: PackagedCatalogArtifact,
    *,
    scope: SeriesScope | None = None,
) -> tuple[tuple[SourceSeries, ...], tuple[InventorySnapshot, ...]]:
    """Expand routing coordinates only; physical/identity filters cannot rewrite inventory."""
    return materialize_series(artifact, scope=scope)


_ORIG_SOURCE_DESCRIPTION = SourceDescription
_ORIG_SOURCE_DESCRIPTIONS = SourceDescriptions
_ORIG_SOURCE_IDENTITY = SourceIdentity
_ORIG_CATALOGUE_CLAIM = CatalogueSeriesClaim
_ORIG_SOURCE_SERIES = SourceSeries
_ORIG_SERIES_SCOPE = SeriesScope
_ORIG_INVENTORY_SNAPSHOT = InventorySnapshot

_DESC_FIELDS_SET = set(SourceDescription.model_fields)
_IDENT_FIELDS_SET = set(SourceIdentity.model_fields)
_CLAIM_FIELDS_SET = set(CatalogueSeriesClaim.model_fields)
_SERIES_FIELDS_SET = set(SourceSeries.model_fields)
_SCOPE_FIELDS_SET = set(SeriesScope.model_fields)
_INV_FIELDS_SET = set(InventorySnapshot.model_fields)


def _fast_desc(
    *,
    product_id: str,
    station_id: str | None,
    station_ids: tuple[str, ...],
    series_id: str | None,
    identity_key: tuple[str | None, ...] | None,
    native_coordinate: str | None,
    identity: SourceIdentity,
    variant: str | None,
    facts: tuple[PhysicalFacts, ...],
) -> SourceDescription:
    inst = object.__new__(_ORIG_SOURCE_DESCRIPTION)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "product_id": product_id,
            "station_id": station_id,
            "station_ids": station_ids,
            "series_id": series_id,
            "identity_key": identity_key,
            "native_coordinate": native_coordinate,
            "identity": identity,
            "variant": variant,
            "facts": facts,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _DESC_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


def _fast_ident(
    *,
    namespace: str,
    published_id: str | None,
    description: str | None,
    origin: Literal["catalogue", "response", "mapping"],
    evidence: tuple[str, ...],
) -> SourceIdentity:
    inst = object.__new__(_ORIG_SOURCE_IDENTITY)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "namespace": namespace,
            "published_id": published_id,
            "description": description,
            "origin": origin,
            "evidence": evidence,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _IDENT_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


def _fast_claim(
    *,
    provider_id: str,
    station_id: str,
    product_id: str,
    identity: SourceIdentity,
    native_coordinates: tuple[tuple[str, str | None], ...],
) -> CatalogueSeriesClaim:
    inst = object.__new__(_ORIG_CATALOGUE_CLAIM)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "provider_id": provider_id,
            "station_id": station_id,
            "product_id": product_id,
            "identity": identity,
            "native_coordinates": native_coordinates,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _CLAIM_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


def _fast_series(
    *,
    series_id: str,
    provider_id: str,
    station_id: str,
    product_id: str,
    identity: SourceIdentity,
    variant: str | None,
    facts: tuple[PhysicalFacts, ...],
) -> SourceSeries:
    inst = object.__new__(_ORIG_SOURCE_SERIES)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "series_id": series_id,
            "provider_id": provider_id,
            "station_id": station_id,
            "product_id": product_id,
            "identity": identity,
            "variant": variant,
            "facts": facts,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _SERIES_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


def _fast_scope(
    *,
    state: ScopeState,
    provider_ids: tuple[str, ...],
    station_ids: tuple[str, ...],
    product_ids: tuple[str, ...],
    predicates: tuple[PhysicalPredicate, ...],
    restriction: RestrictionKind,
    variants: tuple[str, ...],
    series_ids: tuple[str, ...],
) -> SeriesScope:
    inst = object.__new__(_ORIG_SERIES_SCOPE)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "state": state,
            "provider_ids": provider_ids,
            "station_ids": station_ids,
            "product_ids": product_ids,
            "predicates": predicates,
            "restriction": restriction,
            "variants": variants,
            "series_ids": series_ids,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _SCOPE_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


def _fast_inv(
    *,
    snapshot_id: str,
    scope: SeriesScope,
    members: tuple[str, ...],
    member_facts: tuple[tuple[str, tuple[str, ...]], ...],
    completeness: InventoryCompleteness,
    access: str,
    origin: Literal["catalogue", "response", "compiled"],
    acquired_at: datetime | None,
    catalogue_check_date: date | None,
    catalogue_claims: tuple[CatalogueSeriesClaim, ...],
    window: SeriesWindow | None,
    evidence: tuple[str, ...],
    reason: str | None,
) -> InventorySnapshot:
    inst = object.__new__(_ORIG_INVENTORY_SNAPSHOT)
    object.__setattr__(
        inst,
        "__dict__",
        {
            "snapshot_id": snapshot_id,
            "scope": scope,
            "members": members,
            "member_facts": member_facts,
            "completeness": completeness,
            "access": access,
            "origin": origin,
            "acquired_at": acquired_at,
            "catalogue_check_date": catalogue_check_date,
            "catalogue_claims": catalogue_claims,
            "window": window,
            "evidence": evidence,
            "reason": reason,
        },
    )
    object.__setattr__(inst, "__pydantic_fields_set__", _INV_FIELDS_SET.copy())
    object.__setattr__(inst, "__pydantic_extra__", None)
    object.__setattr__(inst, "__pydantic_private__", None)
    return inst


type _PreparedDescriptionEntry = tuple[
    str | None,
    tuple[str | None, ...] | None,
    SourceIdentity,
    str | None,
    tuple[PhysicalFacts, ...],
    bool,
    str | None,
]


def _prepare_description_entry(
    *,
    provider_id: str,
    prov_is_plain: bool,
    series_id: str | None,
    identity_key: tuple[str | None, ...] | None,
    identity: SourceIdentity,
    variant: str | None,
    item_facts: tuple[PhysicalFacts, ...],
) -> _PreparedDescriptionEntry:
    if not item_facts or (len(item_facts) > 1 and len({f.facts_id for f in item_facts}) != len(item_facts)):
        raise ValueError("Source series requires unique physical-fact segments")
    item_ns = identity.namespace
    for fact in item_facts:
        unit_def = fact.source_unit_definition
        if unit_def is not None and (unit_def.provider_id != provider_id or unit_def.namespace != item_ns):
            raise ValueError("Source-unit code definition does not apply to this provider and source namespace")
    if series_id:
        fixed_sid_plain = _PLAIN_JSON_ASCII_FULLMATCH(series_id) is not None
        suffix_json: str | None = None
    else:
        fixed_sid_plain = True
        suffix_parts = identity_key if identity_key is not None else (identity.namespace, identity.published_id)
        if prov_is_plain and all(
            part is None or (type(part) is str and _PLAIN_JSON_ASCII_FULLMATCH(part) is not None)
            for part in suffix_parts
        ):
            suffix_json = ",".join("null" if part is None else f'"{part}"' for part in suffix_parts)
        else:
            suffix_json = None
    return (series_id, identity_key, identity, variant, item_facts, fixed_sid_plain, suffix_json)


def _check_source_unit_defs_columnar(
    series_df: pl.DataFrame,
    facts_by_id: Mapping[str, PhysicalFacts],
    provider_id: str,
    product_filter: set[str] | None,
) -> None:
    unit_defs = {
        fid: (f.source_unit_definition.provider_id, f.source_unit_definition.namespace)
        for fid, f in facts_by_id.items()
        if f.source_unit_definition is not None
    }
    if not unit_defs or series_df.is_empty():
        return
    sub = series_df if product_filter is None else series_df.filter(pl.col("product_id").is_in(list(product_filter)))
    if sub.is_empty():
        return
    def_rows = pl.DataFrame(
        [(fid, def_pid, def_ns) for fid, (def_pid, def_ns) in unit_defs.items()],
        schema={"_fid": pl.String, "_def_pid": pl.String, "_def_ns": pl.String},
        orient="row",
    )
    joined = (
        sub.select("identity_namespace", "facts_ids")
        .explode("facts_ids")
        .join(def_rows, left_on="facts_ids", right_on="_fid", how="inner")
    )
    if joined.filter((pl.col("_def_pid") != provider_id) | (pl.col("_def_ns") != pl.col("identity_namespace"))).height:
        raise ValueError("Source-unit code definition does not apply to this provider and source namespace")


def materialize_series(
    artifact: PackagedCatalogArtifact,
    *,
    scope: SeriesScope | None = None,
) -> tuple[tuple[SourceSeries, ...], tuple[InventorySnapshot, ...]]:
    import polars as pl

    provider_id = str(artifact.provider_info["provider_id"])
    inst_dict = object.__getattribute__(artifact, "__dict__")
    tables = inst_dict.get("_source_series_tables")
    has_eager_descs = inst_dict.get("source_descriptions") is not None
    if tables is None and artifact.source_descriptions is None:
        return (), ()
    if scope is not None and scope.provider_ids and provider_id not in scope.provider_ids:
        return (), ()
    station_filter = set(scope.station_ids) if scope is not None and scope.station_ids else None
    product_filter = set(scope.product_ids) if scope is not None and scope.product_ids else None
    if not provider_id:
        raise ValueError("Source series requires nonempty identifiers")
    prov_is_plain = _PLAIN_JSON_ASCII_FULLMATCH(provider_id) is not None
    prov_json = f'"{provider_id}"'

    pairs = artifact.station_products
    if scope is not None:
        if scope.station_ids:
            pairs = pairs.filter(pl.col("station_id").is_in(scope.station_ids))
        if scope.product_ids:
            pairs = pairs.filter(pl.col("product_id").is_in(scope.product_ids))
    available_pairs = pairs.filter(pl.col("availability") != "unavailable")

    by_product: dict[str, list[_PreparedDescriptionEntry]] = {}
    by_pair: dict[tuple[str, str], list[_PreparedDescriptionEntry]] = {}

    if tables is not None and not has_eager_descs:
        facts_df, series_df, facts_by_id = tables
        _check_source_unit_defs_columnar(series_df, facts_by_id, provider_id, product_filter)
        if available_pairs.is_empty():
            return (), ()
        if series_df.height:
            avail_pair_keys = available_pairs.select("station_id", "product_id").unique()
            avail_products = avail_pair_keys["product_id"].unique().to_list()
            indexed = series_df.filter(pl.col("product_id").is_in(avail_products)).with_row_index("_idx")
            if indexed.height:
                pw_idx = indexed.filter(
                    pl.col("station_id").is_null() & (pl.col("station_ids").list.len() == 0)
                ).select("_idx")
                st_idx = (
                    indexed.filter(pl.col("station_id").is_not_null())
                    .join(avail_pair_keys, on=["station_id", "product_id"], how="semi")
                    .select("_idx")
                )
                parts = [pw_idx, st_idx]
                if indexed.select((pl.col("station_ids").list.len() > 0).any()).item():
                    multi_idx = (
                        indexed.filter(pl.col("station_ids").list.len() > 0)
                        .select("_idx", "product_id", "station_ids")
                        .explode("station_ids")
                        .rename({"station_ids": "station_id"})
                        .join(avail_pair_keys, on=["station_id", "product_id"], how="semi")
                        .select("_idx")
                        .unique()
                    )
                    parts.append(multi_idx)
                kept_idx = pl.concat(parts).unique().sort("_idx")
                matched_df = indexed.join(kept_idx, on="_idx", how="semi")
                if matched_df.height:
                    construct_ident = (
                        _fast_ident
                        if SourceIdentity is _ORIG_SOURCE_IDENTITY
                        else getattr(SourceIdentity, "model_construct", SourceIdentity)
                    )
                    ident_cache_ss: dict[tuple[object, ...], SourceIdentity] = {}
                    for (
                        prod_id,
                        stat_id,
                        stat_ids,
                        ser_id,
                        id_key,
                        ns,
                        pub_id,
                        desc_text,
                        origin,
                        ev,
                        var,
                        fids,
                    ) in zip(
                        matched_df["product_id"].to_list(),
                        matched_df["station_id"].to_list(),
                        matched_df["station_ids"].to_list(),
                        matched_df["series_id"].to_list(),
                        matched_df["identity_key"].to_list(),
                        matched_df["identity_namespace"].to_list(),
                        matched_df["identity_published_id"].to_list(),
                        matched_df["identity_description"].to_list(),
                        matched_df["identity_origin"].to_list(),
                        matched_df["identity_evidence"].to_list(),
                        matched_df["variant"].to_list(),
                        matched_df["facts_ids"].to_list(),
                        strict=True,
                    ):
                        ev_tuple = tuple(ev)
                        ident_k = (ns, pub_id, desc_text, origin, ev_tuple)
                        ident_obj = ident_cache_ss.get(ident_k)
                        if ident_obj is None:
                            ident_obj = construct_ident(
                                namespace=ns,
                                published_id=pub_id,
                                description=desc_text,
                                origin=cast(Literal["catalogue", "response", "mapping"], origin),
                                evidence=ev_tuple,
                            )
                            ident_cache_ss[ident_k] = ident_obj
                        id_key_tuple = None if id_key is None else tuple(id_key)
                        item_facts = tuple(facts_by_id[fid] for fid in fids)
                        prepared_item = _prepare_description_entry(
                            provider_id=provider_id,
                            prov_is_plain=prov_is_plain,
                            series_id=ser_id,
                            identity_key=id_key_tuple,
                            identity=ident_obj,
                            variant=var,
                            item_facts=item_facts,
                        )
                        if stat_ids:
                            for station in stat_ids:
                                if station_filter is None or station in station_filter:
                                    by_pair.setdefault((station, prod_id), []).append(prepared_item)
                        elif stat_id is None:
                            by_product.setdefault(prod_id, []).append(prepared_item)
                        elif station_filter is None or stat_id in station_filter:
                            by_pair.setdefault((stat_id, prod_id), []).append(prepared_item)
    else:
        descriptions = artifact.source_descriptions
        assert descriptions is not None
        for item in descriptions.descriptions:
            if product_filter is not None and item.product_id not in product_filter:
                continue
            prepared_item = _prepare_description_entry(
                provider_id=provider_id,
                prov_is_plain=prov_is_plain,
                series_id=item.series_id,
                identity_key=item.identity_key,
                identity=item.identity,
                variant=item.variant,
                item_facts=item.facts,
            )
            if item.station_ids:
                for station in item.station_ids:
                    if station_filter is None or station in station_filter:
                        by_pair.setdefault((station, item.product_id), []).append(prepared_item)
            elif item.station_id is None:
                by_product.setdefault(item.product_id, []).append(prepared_item)
            elif station_filter is None or item.station_id in station_filter:
                by_pair.setdefault((item.station_id, item.product_id), []).append(prepared_item)
        if available_pairs.is_empty():
            return (), ()

    series: list[SourceSeries] = []
    inventories: list[InventorySnapshot] = []
    claims_by_pair: dict[tuple[str, str], list[CatalogueSeriesClaim]] = {}
    if artifact.catalogue_claims is not None and not artifact.catalogue_claims.is_empty():
        claim_rows = artifact.catalogue_claims.join(
            available_pairs.select("station_id", "product_id"), on=["station_id", "product_id"], how="semi"
        )
        if claim_rows.height:
            c_cols = claim_rows.to_dict(as_series=False)
            ident_cache: dict[tuple[str, str | None, str | None, tuple[str, ...]], SourceIdentity] = {}
            construct_ident = (
                _fast_ident
                if SourceIdentity is _ORIG_SOURCE_IDENTITY
                else getattr(SourceIdentity, "model_construct", SourceIdentity)
            )
            construct_claim = (
                _fast_claim
                if CatalogueSeriesClaim is _ORIG_CATALOGUE_CLAIM
                else getattr(CatalogueSeriesClaim, "model_construct", CatalogueSeriesClaim)
            )
            for c_prov, c_stat, c_prod, c_ns, c_pub, c_desc, c_ev, c_coords in zip(
                c_cols["provider_id"],
                c_cols["station_id"],
                c_cols["product_id"],
                c_cols["namespace"],
                c_cols["published_id"],
                c_cols["description"],
                c_cols["evidence"],
                c_cols["native_coordinates"],
                strict=True,
            ):
                ev_tuple = tuple(c_ev)
                if not c_ns or not ev_tuple:
                    raise ValueError("Source identity requires a namespace and evidence")
                ident_key = (c_ns, c_pub, c_desc, ev_tuple)
                claim_ident = ident_cache.get(ident_key)
                if claim_ident is None:
                    claim_ident = construct_ident(
                        namespace=c_ns,
                        published_id=c_pub,
                        description=c_desc,
                        origin="catalogue",
                        evidence=ev_tuple,
                    )
                    ident_cache[ident_key] = claim_ident
                value = construct_claim(
                    provider_id=c_prov,
                    station_id=c_stat,
                    product_id=c_prod,
                    identity=claim_ident,
                    native_coordinates=tuple((coord["name"], coord["value"]) for coord in c_coords),
                )
                claims_by_pair.setdefault((c_stat, c_prod), []).append(value)
    pair_stations = available_pairs["station_id"].to_list()
    pair_products = available_pairs["product_id"].to_list()
    pair_dates = available_pairs["last_catalogue_check"].to_list()
    provider_tuple = (provider_id,)
    evidence_tuple = (f"catalogue:{provider_id}:station_product.last_catalogue_check",)
    date_cache: dict[object, tuple[str, str, bool]] = {}
    prod_plain_cache: dict[str, bool] = {}
    empty_descriptions: list[_PreparedDescriptionEntry] = []
    has_claims = bool(claims_by_pair)
    construct_series = (
        _fast_series if SourceSeries is _ORIG_SOURCE_SERIES else getattr(SourceSeries, "model_construct", SourceSeries)
    )
    construct_scope = (
        _fast_scope if SeriesScope is _ORIG_SERIES_SCOPE else getattr(SeriesScope, "model_construct", SeriesScope)
    )
    construct_inv = (
        _fast_inv
        if InventorySnapshot is _ORIG_INVENTORY_SNAPSHOT
        else getattr(InventorySnapshot, "model_construct", InventorySnapshot)
    )
    sha256 = hashlib.sha256
    for station, product, check_date in zip(pair_stations, pair_products, pair_dates, strict=True):
        if not (station and product):
            raise ValueError("Source series requires nonempty identifiers")
        stat_plain = prov_is_plain and _PLAIN_JSON_ASCII_FULLMATCH(station) is not None
        members: list[str] = []
        all_members_plain = True
        matched_items = by_pair.get((station, product))
        if matched_items is None:
            matched_items = by_product.get(product, empty_descriptions)
        for (
            item_series_id,
            item_identity_key,
            item_identity,
            item_variant,
            item_facts,
            fixed_sid_plain,
            suffix_json,
        ) in matched_items:
            if item_series_id:
                identity = item_series_id
                if not fixed_sid_plain:
                    all_members_plain = False
            elif stat_plain and suffix_json is not None:
                identity = sha256(f'[{prov_json},"{station}",{suffix_json}]'.encode("ascii")).hexdigest()
            else:
                identity = stable_id(
                    provider_id,
                    station,
                    *(
                        item_identity_key
                        if item_identity_key is not None
                        else (item_identity.namespace, item_identity.published_id)
                    ),
                )
            members.append(identity)
            series.append(
                construct_series(
                    series_id=identity,
                    provider_id=provider_id,
                    station_id=station,
                    product_id=product,
                    identity=item_identity,
                    variant=item_variant,
                    facts=item_facts,
                )
            )
        claims = tuple(claims_by_pair.get((station, product), ())) if has_claims else ()
        if claims:
            # Native catalogue identities are claims, not established response identities.
            members = []
        date_info = date_cache.get(check_date)
        if date_info is None:
            vintage = check_date.isoformat()
            reason = (
                f"Catalogue check date {vintage}; exact inventory acquisition instant is not represented by this date. "
                "Static snapshot does not establish exhaustive current or historical source inventory."
            )
            vint_plain = _PLAIN_JSON_ASCII_FULLMATCH(vintage) is not None
            date_info = (vintage, reason, vint_plain)
            date_cache[check_date] = date_info
        else:
            vintage, reason, vint_plain = date_info
        members_tuple = tuple(members)
        prod_plain = prod_plain_cache.get(product)
        if prod_plain is None:
            prod_plain = _PLAIN_JSON_ASCII_FULLMATCH(product) is not None
            prod_plain_cache[product] = prod_plain
        if claims:
            snap_id = stable_id(
                provider_id,
                station,
                product,
                vintage,
                *members_tuple,
                *(
                    json.dumps(
                        {
                            "provider_id": claim.provider_id,
                            "station_id": claim.station_id,
                            "product_id": claim.product_id,
                            "identity": {
                                "namespace": claim.identity.namespace,
                                "published_id": claim.identity.published_id,
                                "description": claim.identity.description,
                                "origin": claim.identity.origin,
                                "evidence": list(claim.identity.evidence),
                            },
                            "native_coordinates": [[k, v] for k, v in claim.native_coordinates],
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    for claim in claims
                ),
            )
        elif stat_plain and prod_plain and vint_plain and all_members_plain:
            n_members = len(members_tuple)
            if n_members == 1:
                snap_payload = f'[{prov_json},"{station}","{product}","{vintage}","{members_tuple[0]}"]'
            elif n_members == 0:
                snap_payload = f'[{prov_json},"{station}","{product}","{vintage}"]'
            else:
                members_str = ",".join(f'"{m}"' for m in members_tuple)
                snap_payload = f'[{prov_json},"{station}","{product}","{vintage}",{members_str}]'
            snap_id = sha256(snap_payload.encode("ascii")).hexdigest()
        else:
            snap_id = stable_id(provider_id, station, product, vintage, *members_tuple)
        snap_scope = construct_scope(
            state=ScopeState.ACTIVE,
            provider_ids=provider_tuple,
            station_ids=(station,),
            product_ids=(product,),
            predicates=(),
            restriction=RestrictionKind.ALL,
            variants=(),
            series_ids=(),
        )
        if len(members_tuple) <= 1 or len(set(members_tuple)) == len(members_tuple):
            inventories.append(
                construct_inv(
                    snapshot_id=snap_id,
                    scope=snap_scope,
                    members=members_tuple,
                    member_facts=(),
                    completeness=InventoryCompleteness.INCOMPLETE,
                    access="catalogue",
                    origin="catalogue",
                    acquired_at=None,
                    catalogue_check_date=check_date,
                    catalogue_claims=claims,
                    window=None,
                    evidence=evidence_tuple,
                    reason=reason,
                )
            )
        else:
            inventories.append(
                InventorySnapshot(
                    snapshot_id=snap_id,
                    scope=snap_scope,
                    members=members_tuple,
                    completeness=InventoryCompleteness.INCOMPLETE,
                    access="catalogue",
                    origin="catalogue",
                    catalogue_check_date=check_date,
                    catalogue_claims=claims,
                    evidence=evidence_tuple,
                    reason=reason,
                )
            )
    return tuple(series), tuple(inventories)
