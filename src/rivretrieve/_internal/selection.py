"""Offline source-series discovery and immutable physical/identity selection."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from operator import attrgetter
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

if TYPE_CHECKING:
    from polars._typing import PolarsDataType

    from rivretrieve._internal.source_annotations import AnnotationSelection

import polars as pl
import pyarrow as pa

from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.schemas import (
    CATALOGUE_PHYSICAL_FACTS_SCHEMA,
    STATION_CATALOG_SCHEMA,
    StationCatalog,
)
from rivretrieve._internal.catalogues.source_series import (
    physical_facts_to_frame,
)
from rivretrieve._internal.catalogues.store import CatalogueStore, MemoryCatalogueStore
from rivretrieve._internal.frequency import canonicalize_frequency
from rivretrieve._internal.issues import FatalContractError, Issue, apply_on_issue
from rivretrieve._internal.primitives import OnIssue, ProviderId
from rivretrieve._internal.registry import UnknownProviderError
from rivretrieve._internal.source_series import (
    _PLAIN_JSON_ASCII_FULLMATCH,
    CatalogueSeriesClaim,
    InventoryCompleteness,
    InventorySnapshot,
    PhysicalFacts,
    PhysicalPredicate,
    RestrictionKind,
    RetrievalOutcome,
    ScopeState,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    admission,
    stable_id,
)


class _CatalogueRecord(Protocol):
    @property
    def provider_id(self) -> ProviderId: ...


class UnknownProductError(FatalContractError):
    def __init__(self, product_id: str) -> None:
        self.product_id = product_id
        super().__init__(f"Product route is not registered: {product_id!r}")


class UnknownStationError(FatalContractError):
    def __init__(self, station_id: str, provider_ids: tuple[str, ...]) -> None:
        self.station_id = station_id
        self.provider_ids = provider_ids
        super().__init__(f"Station is not registered for providers {provider_ids!r}: {station_id!r}")


@dataclass(frozen=True, slots=True)
class _EmptyReason:
    code: Literal["no_match", "unresolved_inventory", "not_in_selection"]
    provider_ids: tuple[str, ...]
    station_ids: tuple[str, ...]
    product_ids: tuple[str, ...]
    published_products: tuple[str, ...] = ()
    physical_filters: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StationLocation:
    provider_id: str
    station_id: str
    latitude: float | None
    longitude: float | None
    crs: str


_SELECTION_SERIES_SCHEMA = pl.Schema(
    {
        "series_id": pl.String,
        "provider_id": pl.String,
        "station_id": pl.String,
        "product_id": pl.String,
        "identity_namespace": pl.String,
        "identity_published_id": pl.String,
        "identity_description": pl.String,
        "identity_origin": pl.String,
        "identity_evidence": pl.List(pl.String),
        "variant": pl.String,
        "facts_ids": pl.List(pl.String),
    }
)

_SELECTION_INVENTORY_SCHEMA = pl.Schema(
    {
        "snapshot_id": pl.String,
        "scope_state": pl.String,
        "scope_provider_ids": pl.List(pl.String),
        "scope_station_ids": pl.List(pl.String),
        "scope_product_ids": pl.List(pl.String),
        "scope_predicates_json": pl.String,
        "scope_restriction": pl.String,
        "scope_variants": pl.List(pl.String),
        "scope_series_ids": pl.List(pl.String),
        "members": pl.List(pl.String),
        "member_facts_json": pl.String,
        "completeness": pl.String,
        "access": pl.String,
        "origin": pl.String,
        "acquired_at": pl.String,
        "catalogue_check_date": pl.Date,
        "catalogue_claims_json": pl.String,
        "window_json": pl.String,
        "evidence": pl.List(pl.String),
        "reason": pl.String,
    }
)

_PHYSICAL_FIELDS = (
    "quantity",
    "frequency",
    "statistic",
    "temporal_support",
    "day_definition",
    "timestamp_anchor",
    "time_zone",
    "vertical_reference",
    "vertical_datum",
)

_SERIES_FRAME_SCHEMA = {
    "provider_id": pl.String,
    "station_id": pl.String,
    "product_id": pl.String,
    "series_id": pl.String,
    "facts_id": pl.String,
    "identity_namespace": pl.String,
    "published_id": pl.String,
    "description": pl.String,
    "identity_origin": pl.String,
    "variant": pl.String,
    "requested_variants": pl.List(pl.String),
    "requested_series_ids": pl.List(pl.String),
    "requested_selector_kind": pl.String,
    "requested_selector_value": pl.String,
    "physical_match": pl.String,
    "admission": pl.String,
    "admission_reason": pl.String,
    "source_unit": pl.String,
    "source_unit_state": pl.String,
    "source_unit_evidence": pl.List(pl.String),
    "normalized_unit": pl.String,
    "identity_evidence": pl.List(pl.String),
    "unit": pl.String,
    **dict.fromkeys(_PHYSICAL_FIELDS, pl.String),
    **{f"{field}_state": pl.String for field in _PHYSICAL_FIELDS},
    **{f"{field}_evidence": pl.List(pl.String) for field in _PHYSICAL_FIELDS},
    "inventory_ids": pl.List(pl.String),
    "inventory_scope": pl.List(pl.String),
    "inventory_windows": pl.List(pl.String),
    "outcome_windows": pl.List(pl.String),
    "inventory_vintage": pl.List(pl.String),
    "inventory_status": pl.List(pl.String),
    "outcomes": pl.List(pl.String),
    "outcome_reasons": pl.List(pl.String),
}


def _empty_series_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_SELECTION_SERIES_SCHEMA)


def _empty_inventories_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_SELECTION_INVENTORY_SCHEMA)


def _empty_locations_df() -> pl.DataFrame:
    return pl.DataFrame(schema=STATION_CATALOG_SCHEMA.polars_schema)


def _empty_facts_df() -> pl.DataFrame:
    return pl.DataFrame(schema=CATALOGUE_PHYSICAL_FACTS_SCHEMA.polars_schema)


def _collect_streaming(lf: pl.LazyFrame) -> pl.DataFrame:
    return lf.collect(engine="streaming")


def _repeat_shared(
    value: Any,
    n: int,
    dtype: PolarsDataType,
    name: str = "",
    *,
    chunk_size: int = 512,
) -> pl.Series:
    """Repeat a scalar/list value across ``n`` rows using shared zero-copy chunks."""
    if isinstance(value, pl.Series):
        value = value.to_list()
    if n <= 0:
        return pl.Series(name, [], dtype=dtype)
    if n <= chunk_size:
        return pl.repeat(value, n, dtype=dtype, eager=True).alias(name)
    chunk = pl.repeat(value, chunk_size, dtype=dtype, eager=True)
    full, rem = divmod(n, chunk_size)
    parts = [chunk] * full
    if rem:
        parts.append(chunk.slice(0, rem))
    return pl.concat(parts, rechunk=False).alias(name)


_COMPACT_SERIES_SCHEMA: dict[str, PolarsDataType] = {
    "provider_id": pl.String,
    "station_id": pl.String,
    "product_id": pl.String,
    "last_catalogue_check": pl.Date,
    "series_id": pl.String,
    "_tidx": pl.UInt32,
}

_TEMPLATES_SCHEMA: dict[str, PolarsDataType] = {
    "_tidx": pl.UInt32,
    "variant": pl.String,
    "identity_namespace": pl.String,
    "identity_published_id": pl.String,
    "identity_description": pl.String,
    "identity_origin": pl.String,
    "identity_evidence": pl.List(pl.String),
    "facts_ids": pl.List(pl.String),
}


@dataclass(frozen=True, slots=True)
class _ProviderSeriesChunk:
    """Compact normalized catalogue selection for one provider."""

    provider_id: str
    store: CatalogueStore
    compact_df: pl.DataFrame
    templates_df: pl.DataFrame
    unmatched_pairs_df: pl.DataFrame | None
    unfiltered_locations: bool
    location_station_ids: tuple[str, ...] | None
    facts_df: pl.DataFrame
    facts_by_id: Mapping[str, PhysicalFacts]


@dataclass(slots=True)
class _SelectionFrames:
    _series_df: pl.DataFrame | None
    _inventories_df: pl.DataFrame | None
    _locations_df: pl.DataFrame | None
    _facts_df: pl.DataFrame | None
    facts_by_id: Mapping[str, PhysicalFacts]
    _provider_chunks: tuple[_ProviderSeriesChunk, ...] | None
    _location_only_stores: tuple[tuple[str, CatalogueStore, tuple[str, ...] | None], ...]

    def __init__(
        self,
        series_df: pl.DataFrame | None = None,
        inventories_df: pl.DataFrame | None = None,
        locations_df: pl.DataFrame | None = None,
        facts_df: pl.DataFrame | None = None,
        facts_by_id: Mapping[str, PhysicalFacts] = MappingProxyType({}),
        *,
        provider_chunks: tuple[_ProviderSeriesChunk, ...] | None = None,
        location_only_stores: tuple[tuple[str, CatalogueStore, tuple[str, ...] | None], ...] = (),
    ) -> None:
        self._series_df = series_df
        self._inventories_df = inventories_df
        self._locations_df = locations_df
        self._facts_df = facts_df
        self.facts_by_id = facts_by_id
        self._provider_chunks = provider_chunks
        self._location_only_stores = location_only_stores

    @property
    def has_materialized_series(self) -> bool:
        return self._series_df is not None

    @property
    def has_materialized_inventories(self) -> bool:
        return self._inventories_df is not None

    @property
    def has_materialized_locations(self) -> bool:
        return self._locations_df is not None

    @property
    def series_count(self) -> int:
        if self._series_df is not None:
            return self._series_df.height
        return sum(chunk.compact_df.height for chunk in (self._provider_chunks or ()))

    @property
    def series_df(self) -> pl.DataFrame:
        cached = self._series_df
        if cached is not None:
            return cached
        chunks = self._provider_chunks
        if not chunks:
            self._series_df = _empty_series_df()
            return self._series_df
        parts: list[pl.DataFrame] = []
        for chunk in chunks:
            cdf = chunk.compact_df
            if cdf.is_empty():
                continue
            tmpl = chunk.templates_df
            tidx = cdf["_tidx"]
            n = cdf.height

            def _col(
                src: str,
                out: str,
                dtype: PolarsDataType,
                *,
                _tmpl: pl.DataFrame = tmpl,
                _n: int = n,
                _tidx: pl.Series = tidx,
            ) -> pl.Series:
                s_src = _tmpl[src]
                if s_src.n_unique() == 1:
                    return _repeat_shared(s_src[0], _n, dtype, out)
                return s_src.gather(_tidx).alias(out)

            part = pl.DataFrame(
                {
                    "series_id": cdf["series_id"],
                    "provider_id": cdf["provider_id"],
                    "station_id": cdf["station_id"],
                    "product_id": cdf["product_id"],
                    "identity_namespace": _col("identity_namespace", "identity_namespace", pl.String),
                    "identity_published_id": _col("identity_published_id", "identity_published_id", pl.String),
                    "identity_description": _col("identity_description", "identity_description", pl.String),
                    "identity_origin": _col("identity_origin", "identity_origin", pl.String),
                    "identity_evidence": _col("identity_evidence", "identity_evidence", pl.List(pl.String)),
                    "variant": _col("variant", "variant", pl.String),
                    "facts_ids": _col("facts_ids", "facts_ids", pl.List(pl.String)),
                },
                schema=_SELECTION_SERIES_SCHEMA,
            )
            parts.append(part)
        self._series_df = pl.concat(parts, rechunk=False) if parts else _empty_series_df()
        return self._series_df

    @property
    def inventories_df(self) -> pl.DataFrame:
        cached = self._inventories_df
        if cached is not None:
            return cached
        chunks = self._provider_chunks
        if not chunks:
            self._inventories_df = _empty_inventories_df()
            return self._inventories_df
        parts: list[pl.DataFrame] = []
        for chunk in chunks:
            cdf = chunk.compact_df
            has_unmatched = chunk.unmatched_pairs_df is not None and not chunk.unmatched_pairs_df.is_empty()
            if cdf.is_empty() and not has_unmatched:
                continue
            inv_df = _build_provider_inventories(
                chunk.provider_id,
                chunk.store,
                cdf.select("station_id", "product_id", "last_catalogue_check", "series_id"),
                SeriesScope(),
                extra_pairs=chunk.unmatched_pairs_df,
            )
            if not inv_df.is_empty():
                parts.append(inv_df)
        self._inventories_df = pl.concat(parts, rechunk=False) if parts else _empty_inventories_df()
        return self._inventories_df

    @property
    def locations_df(self) -> pl.DataFrame:
        cached = self._locations_df
        if cached is not None:
            return cached
        parts: list[pl.DataFrame] = []
        for chunk in self._provider_chunks or ():
            st_lf = chunk.store.scan_stations()
            if chunk.unfiltered_locations:
                if chunk.location_station_ids is not None:
                    st_lf = st_lf.filter(pl.col("station_id").is_in(list(chunk.location_station_ids)))
            else:
                stations_set: set[str] = (
                    set(chunk.compact_df["station_id"].unique().to_list()) if not chunk.compact_df.is_empty() else set()
                )
                if chunk.unmatched_pairs_df is not None and not chunk.unmatched_pairs_df.is_empty():
                    stations_set.update(chunk.unmatched_pairs_df["station_id"].unique().to_list())
                if not stations_set:
                    continue
                st_lf = st_lf.filter(pl.col("station_id").is_in(sorted(stations_set)))
            st_df = _collect_streaming(st_lf)
            if not st_df.is_empty():
                parts.append(st_df)
        for _pid, store, loc_stations in self._location_only_stores:
            st_lf = store.scan_stations()
            if loc_stations is not None:
                st_lf = st_lf.filter(pl.col("station_id").is_in(list(loc_stations)))
            st_df = _collect_streaming(st_lf)
            if not st_df.is_empty():
                parts.append(st_df)
        self._locations_df = pl.concat(parts, rechunk=False) if parts else _empty_locations_df()
        return self._locations_df

    @property
    def facts_df(self) -> pl.DataFrame:
        cached = self._facts_df
        if cached is not None:
            return cached
        if not self.facts_by_id:
            self._facts_df = _empty_facts_df()
            return self._facts_df
        self._facts_df = physical_facts_to_frame(list(self.facts_by_id.values()))
        return self._facts_df


def _series_df_to_tuple(
    series_df: pl.DataFrame,
    facts_by_id: Mapping[str, PhysicalFacts],
) -> tuple[SourceSeries, ...]:
    if series_df.is_empty():
        return ()
    cols = series_df.to_dict(as_series=False)
    ident_cache: dict[tuple[str, str | None, str | None, str, tuple[str, ...]], SourceIdentity] = {}
    construct_ident = SourceIdentity.model_construct
    construct_series = SourceSeries.model_construct
    out: list[SourceSeries] = []
    for sid, prov, stat, prod, ns, pub, desc, orig, ev, var, fids in zip(
        cols["series_id"],
        cols["provider_id"],
        cols["station_id"],
        cols["product_id"],
        cols["identity_namespace"],
        cols["identity_published_id"],
        cols["identity_description"],
        cols["identity_origin"],
        cols["identity_evidence"],
        cols["variant"],
        cols["facts_ids"],
        strict=True,
    ):
        ev_tuple = tuple(ev)
        ikey = (ns, pub, desc, orig, ev_tuple)
        ident = ident_cache.get(ikey)
        if ident is None:
            ident = construct_ident(
                namespace=ns,
                published_id=pub,
                description=desc,
                origin=orig,
                evidence=ev_tuple,
            )
            ident_cache[ikey] = ident
        out.append(
            construct_series(
                series_id=sid,
                provider_id=prov,
                station_id=stat,
                product_id=prod,
                identity=ident,
                variant=var,
                facts=tuple(facts_by_id[fid] for fid in fids),
            )
        )
    return tuple(out)


def _series_tuple_to_df(
    definitions: tuple[SourceSeries, ...],
) -> tuple[pl.DataFrame, pl.DataFrame, dict[str, PhysicalFacts]]:
    if not definitions:
        return _empty_series_df(), _empty_facts_df(), {}
    facts_by_id: dict[str, PhysicalFacts] = {}
    for item in definitions:
        for facts in item.facts:
            previous = facts_by_id.get(facts.facts_id)
            if previous is None:
                facts_by_id[facts.facts_id] = facts
            elif previous != facts:
                raise ValueError("Selection redefines physical facts under one facts_id")
    series_df = pl.DataFrame(
        {
            "series_id": [item.series_id for item in definitions],
            "provider_id": [item.provider_id for item in definitions],
            "station_id": [item.station_id for item in definitions],
            "product_id": [item.product_id for item in definitions],
            "identity_namespace": [item.identity.namespace for item in definitions],
            "identity_published_id": [item.identity.published_id for item in definitions],
            "identity_description": [item.identity.description for item in definitions],
            "identity_origin": [str(item.identity.origin) for item in definitions],
            "identity_evidence": [list(item.identity.evidence) for item in definitions],
            "variant": [item.variant for item in definitions],
            "facts_ids": [[f.facts_id for f in item.facts] for item in definitions],
        },
        schema=_SELECTION_SERIES_SCHEMA,
    )
    facts_df = physical_facts_to_frame(list(facts_by_id.values())) if facts_by_id else _empty_facts_df()
    return series_df, facts_df, facts_by_id


def _claim_to_json_obj(claim: CatalogueSeriesClaim) -> dict[str, object]:
    return {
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
    }


def _inventories_df_to_tuple(inventories_df: pl.DataFrame) -> tuple[InventorySnapshot, ...]:
    if inventories_df.is_empty():
        return ()
    cols = inventories_df.to_dict(as_series=False)
    construct_scope = SeriesScope.model_construct
    construct_inv = InventorySnapshot.model_construct
    construct_ident = SourceIdentity.model_construct
    construct_claim = CatalogueSeriesClaim.model_construct
    completeness_map = {item.value: item for item in InventoryCompleteness}
    out: list[InventorySnapshot] = []
    for (
        snap_id,
        s_state,
        s_provs,
        s_stats,
        s_prods,
        s_preds_json,
        s_restr,
        s_vars,
        s_sids,
        members,
        mf_json,
        comp,
        access,
        orig,
        acq_at,
        chk_date,
        claims_json,
        win_json,
        ev,
        reason,
    ) in zip(
        cols["snapshot_id"],
        cols["scope_state"],
        cols["scope_provider_ids"],
        cols["scope_station_ids"],
        cols["scope_product_ids"],
        cols["scope_predicates_json"],
        cols["scope_restriction"],
        cols["scope_variants"],
        cols["scope_series_ids"],
        cols["members"],
        cols["member_facts_json"],
        cols["completeness"],
        cols["access"],
        cols["origin"],
        cols["acquired_at"],
        cols["catalogue_check_date"],
        cols["catalogue_claims_json"],
        cols["window_json"],
        cols["evidence"],
        cols["reason"],
        strict=True,
    ):
        preds = (
            ()
            if s_preds_json == "[]"
            else tuple(PhysicalPredicate.model_validate(item) for item in json.loads(s_preds_json))
        )
        scope_obj = construct_scope(
            state=ScopeState(s_state),
            provider_ids=tuple(s_provs),
            station_ids=tuple(s_stats),
            product_ids=tuple(s_prods),
            predicates=preds,
            restriction=RestrictionKind(s_restr),
            variants=tuple(s_vars),
            series_ids=tuple(s_sids),
        )
        member_facts = (
            ()
            if mf_json == "[]"
            else tuple((str(pair[0]), tuple(str(f) for f in pair[1])) for pair in json.loads(mf_json))
        )
        claims = (
            ()
            if claims_json == "[]"
            else tuple(
                construct_claim(
                    provider_id=item["provider_id"],
                    station_id=item["station_id"],
                    product_id=item["product_id"],
                    identity=construct_ident(
                        namespace=item["identity"]["namespace"],
                        published_id=item["identity"]["published_id"],
                        description=item["identity"]["description"],
                        origin=item["identity"]["origin"],
                        evidence=tuple(item["identity"]["evidence"]),
                    ),
                    native_coordinates=tuple((str(k), str(v)) for k, v in item["native_coordinates"]),
                )
                for item in json.loads(claims_json)
            )
        )
        out.append(
            construct_inv(
                snapshot_id=snap_id,
                scope=scope_obj,
                members=tuple(members),
                member_facts=member_facts,
                completeness=completeness_map[comp],
                access=access,
                origin=orig,
                acquired_at=datetime.fromisoformat(acq_at) if acq_at is not None else None,
                catalogue_check_date=chk_date,
                catalogue_claims=claims,
                window=SeriesWindow.model_validate_json(win_json) if win_json is not None else None,
                evidence=tuple(ev),
                reason=reason,
            )
        )
    return tuple(out)


def _inventories_tuple_to_df(inventories: tuple[InventorySnapshot, ...]) -> pl.DataFrame:
    if not inventories:
        return _empty_inventories_df()
    return pl.DataFrame(
        {
            "snapshot_id": [item.snapshot_id for item in inventories],
            "scope_state": [item.scope.state.value for item in inventories],
            "scope_provider_ids": [list(item.scope.provider_ids) for item in inventories],
            "scope_station_ids": [list(item.scope.station_ids) for item in inventories],
            "scope_product_ids": [list(item.scope.product_ids) for item in inventories],
            "scope_predicates_json": [
                "[]"
                if not item.scope.predicates
                else json.dumps(
                    [p.model_dump(mode="json") for p in item.scope.predicates],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                for item in inventories
            ],
            "scope_restriction": [item.scope.restriction.value for item in inventories],
            "scope_variants": [list(item.scope.variants) for item in inventories],
            "scope_series_ids": [list(item.scope.series_ids) for item in inventories],
            "members": [list(item.members) for item in inventories],
            "member_facts_json": [
                "[]"
                if not item.member_facts
                else json.dumps(
                    [[member, list(fids)] for member, fids in item.member_facts],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                for item in inventories
            ],
            "completeness": [item.completeness.value for item in inventories],
            "access": [item.access for item in inventories],
            "origin": [item.origin for item in inventories],
            "acquired_at": [
                item.acquired_at.isoformat() if item.acquired_at is not None else None for item in inventories
            ],
            "catalogue_check_date": [item.catalogue_check_date for item in inventories],
            "catalogue_claims_json": [
                "[]"
                if not item.catalogue_claims
                else json.dumps(
                    [_claim_to_json_obj(c) for c in item.catalogue_claims],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                for item in inventories
            ],
            "window_json": [item.window.model_dump_json() if item.window is not None else None for item in inventories],
            "evidence": [list(item.evidence) for item in inventories],
            "reason": [item.reason for item in inventories],
        },
        schema=_SELECTION_INVENTORY_SCHEMA,
    )


def _locations_df_to_tuple(locations_df: pl.DataFrame) -> tuple[StationLocation, ...]:
    if locations_df.is_empty():
        return ()
    cols = locations_df.to_dict(as_series=False)
    return tuple(
        StationLocation(prov, sid, lat, lon, crs)
        for prov, sid, lat, lon, crs in zip(
            cols["provider_id"],
            cols["station_id"],
            cols["latitude"],
            cols["longitude"],
            cols["crs"],
            strict=True,
        )
    )


def _locations_tuple_to_df(locations: tuple[StationLocation, ...]) -> pl.DataFrame:
    if not locations:
        return _empty_locations_df()
    return pl.DataFrame(
        {
            "provider_id": [item.provider_id for item in locations],
            "station_id": [item.station_id for item in locations],
            "latitude": [item.latitude for item in locations],
            "longitude": [item.longitude for item in locations],
            "crs": [item.crs for item in locations],
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    )


_LAZY: Any = object()


def _is_lazy_field(selection: _Selection, name: str) -> bool:
    return object.__getattribute__(selection, name) is _LAZY


@dataclass(frozen=True, slots=True)
class _Selection:
    """A search to retrieve later: requested filters plus the matching catalogue rows retained offline.

    A selection is returned by ``find``, ``pick`` and ``from_bundle`` and cannot
    be changed in place. Pass it to the public functions rather than building
    one directly. Full Profile 3 catalogue provenance is loaded on demand with
    ``provenance(provider)`` rather than attached to the selection. ``series(selection)``
    shows the retained series as a frame.

    Attributes
    ----------
    scope : SeriesScope
        Requested filters and source restrictions. ``fetch`` retrieves by this
        intent, not only by the known members below.
    known_series : tuple[SourceSeries, ...]
        Source-series definitions retained from packaged catalogues for the
        selected stations, filters and access routes. When physical filters
        such as ``quantity`` or ``frequency`` are given, predicate pushdown
        during Parquet scanning retains only matching series; station- or
        provider-only queries retain all known series for those stations.
    inventories : tuple[InventorySnapshot, ...]
        Packaged inventory snapshots for the selected coordinates.
    issues : tuple[Issue, ...]
        Findings recorded during selection, such as ``selection.no_match`` or
        ``selection.unresolved_inventory``. ``fetch`` copies them into its
        result. An unresolved restriction that retrieval settles becomes an
        ``info`` issue with code ``selection.inventory_resolved``.
    locations : tuple[StationLocation, ...]
        Catalogue coordinates and CRS statements used by ``map``.
    catalogue_provenance_sha256 : Mapping[str, str | None]
        SHA-256 hex digest of each referenced provider's packaged
        ``provenance.json`` header metadata, keyed by provider identifier.
    empty_reason : empty-selection reason or None
        None when at least one known admitted series matches. Otherwise
        ``empty_reason.code`` is ``no_match`` or ``unresolved_inventory``.
    series : tuple[SourceSeries, ...]
        Property returning the known series that match ``scope`` and have at
        least one matching fact segment with supported admission.
    """

    scope: SeriesScope
    known_series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    issues: tuple[Issue, ...] = ()
    locations: tuple[StationLocation, ...] = ()
    catalogue_provenance_sha256: Mapping[str, str | None] = field(default_factory=lambda: MappingProxyType({}))
    empty_reason: _EmptyReason | None = None
    series_annotations: object | None = None
    _frames: _SelectionFrames | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        known = object.__getattribute__(self, "known_series")
        if known is not _LAZY:
            known_tuple = tuple(known)
            seen: set[str] = set()
            seen_add = seen.add
            has_non_series = False
            for item in known_tuple:
                if not has_non_series and type(item) is not SourceSeries and not isinstance(item, SourceSeries):
                    has_non_series = True
                else:
                    sid = item.series_id
                    if sid in seen:
                        raise FatalContractError("Selection contains duplicate source-series definitions")
                    seen_add(sid)
            if has_non_series:
                raise TypeError("Selection requires validated source-series definitions")
            object.__setattr__(self, "known_series", known_tuple)

        inv = object.__getattribute__(self, "inventories")
        if inv is not _LAZY:
            object.__setattr__(self, "inventories", tuple(inv))

        locs = object.__getattribute__(self, "locations")
        if locs is not _LAZY:
            object.__setattr__(self, "locations", tuple(locs))

        object.__setattr__(self, "issues", tuple(self.issues))
        prov_hashes = object.__getattribute__(self, "catalogue_provenance_sha256")
        if not isinstance(prov_hashes, MappingProxyType):
            object.__setattr__(self, "catalogue_provenance_sha256", MappingProxyType(dict(prov_hashes)))

    def __getattribute__(self, name: str) -> Any:
        val = object.__getattribute__(self, name)
        if val is _LAZY:
            frames = object.__getattribute__(self, "_frames")
            assert frames is not None
            if name == "known_series":
                val = _series_df_to_tuple(frames.series_df, frames.facts_by_id)
            elif name == "inventories":
                val = _inventories_df_to_tuple(frames.inventories_df)
            elif name == "locations":
                val = _locations_df_to_tuple(frames.locations_df)
            object.__setattr__(self, name, val)
        return val

    def _shallow_replace(self, **changes: Any) -> _Selection:
        return _Selection(
            scope=changes.get("scope", self.scope),
            known_series=changes.get("known_series", object.__getattribute__(self, "known_series")),
            inventories=changes.get("inventories", object.__getattribute__(self, "inventories")),
            issues=changes.get("issues", self.issues),
            locations=changes.get("locations", object.__getattribute__(self, "locations")),
            catalogue_provenance_sha256=changes.get("catalogue_provenance_sha256", self.catalogue_provenance_sha256),
            empty_reason=changes.get("empty_reason", self.empty_reason),
            series_annotations=changes.get("series_annotations", self.series_annotations),
            _frames=changes.get("_frames", object.__getattribute__(self, "_frames")),
        )

    def __repr__(self) -> str:
        frames = object.__getattribute__(self, "_frames")
        if frames is not None:
            inv_count = frames._inventories_df.height if frames._inventories_df is not None else "lazy"
            loc_count = frames._locations_df.height if frames._locations_df is not None else "lazy"
            summary = f"frames(series={frames.series_count}, inventories={inv_count}, locations={loc_count})"
        else:
            summary = f"known={len(self.known_series)}"
        return f"_Selection(scope={self.scope!r}, {summary}, issues={len(self.issues)}, empty_reason={self.empty_reason!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _Selection):
            return NotImplemented
        if (
            self.scope != other.scope
            or self.issues != other.issues
            or self.empty_reason != other.empty_reason
            or self.series_annotations != other.series_annotations
            or dict(self.catalogue_provenance_sha256) != dict(other.catalogue_provenance_sha256)
        ):
            return False
        s_frames = object.__getattribute__(self, "_frames")
        o_frames = object.__getattribute__(other, "_frames")
        if (
            s_frames is not None
            and o_frames is not None
            and _is_lazy_field(self, "known_series")
            and _is_lazy_field(other, "known_series")
            and _is_lazy_field(self, "inventories")
            and _is_lazy_field(other, "inventories")
            and _is_lazy_field(self, "locations")
            and _is_lazy_field(other, "locations")
        ):
            return (
                s_frames.facts_by_id == o_frames.facts_by_id
                and s_frames.series_df.equals(o_frames.series_df)
                and s_frames.inventories_df.equals(o_frames.inventories_df)
                and s_frames.locations_df.equals(o_frames.locations_df)
            )
        return (
            self.known_series == other.known_series
            and self.inventories == other.inventories
            and self.locations == other.locations
        )

    @property
    def series(self) -> tuple[SourceSeries, ...]:
        frames = object.__getattribute__(self, "_frames")
        if frames is not None and _is_lazy_field(self, "known_series"):
            matched_df = _filter_admitted_series_df(frames.series_df, self.scope, frames.facts_by_id)
            return _series_df_to_tuple(matched_df, frames.facts_by_id)
        return tuple(
            item
            for item in self.known_series
            if self.scope.matches(item)
            and any(self.scope.matches_facts(facts) and admission(facts).status == "supported" for facts in item.facts)
        )


# Supported query meanings, separate from open-ended publisher evidence.
QUERY_VOCABULARIES = {
    "quantity": ("discharge", "stage", "temperature"),
    "statistic": ("mean", "min", "max", "instantaneous"),
}


def _normalize(value: str | Sequence[str] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    values = (value,) if isinstance(value, str) else tuple(value)
    if any(not isinstance(item, str) or not item for item in values):
        raise ValueError("Filters require nonempty string identifiers")
    return tuple(dict.fromkeys(values))


def _predicates(values: dict[str, str | None]) -> tuple[PhysicalPredicate, ...]:
    validated: list[PhysicalPredicate] = []
    for field_name, value in values.items():
        if value is None:
            continue
        if field_name == "frequency":
            try:
                value = canonicalize_frequency(value)
            except ValueError as exc:
                raise ValueError(
                    f"Unsupported frequency filter {value!r}. Use a positive ISO 8601 duration in one family, "
                    "such as 'PT15M', 'PT1H', 'P1D', 'P1W', 'P1M', or 'P1Y'."
                ) from exc
        validated.append(PhysicalPredicate.model_validate({"field": field_name, "value": value}))
    predicates = tuple(validated)
    for predicate in predicates:
        supported = QUERY_VOCABULARIES.get(predicate.field)
        if supported is not None and predicate.value not in supported:
            raise ValueError(
                f"Unsupported {predicate.field} filter {predicate.value!r}. Supported values: "
                + ", ".join(repr(value) for value in supported)
            )
    return predicates


def _intersect_scope(scope: SeriesScope, requested: SeriesScope) -> SeriesScope:
    """Intersect constraints without turning an empty intersection into unrestricted intent."""
    empty = scope.state is ScopeState.EMPTY or requested.state is ScopeState.EMPTY
    coordinates: dict[str, tuple[str, ...]] = {}
    for name in ("provider_ids", "station_ids", "product_ids", "variants", "series_ids"):
        left, right = getattr(scope, name), getattr(requested, name)
        values = tuple(value for value in left if value in right) if left and right else left or right
        if left and right and not values:
            empty = True
        coordinates[name] = values
    predicates = tuple(dict.fromkeys((*scope.predicates, *requested.predicates)))
    for field_name in _PHYSICAL_FIELDS:
        if len({predicate.value for predicate in predicates if predicate.field == field_name}) > 1:
            empty = True
    return SeriesScope(
        **coordinates,
        predicates=predicates,
        restriction=RestrictionKind.EXPLICIT
        if RestrictionKind.EXPLICIT in (scope.restriction, requested.restriction)
        else RestrictionKind.ALL,
        state=ScopeState.EMPTY if empty else ScopeState.ACTIVE,
    )


def _selection_scope(
    *,
    provider=None,
    station=None,
    product=None,
    variant=None,
    series_id=None,
    **physical,
) -> SeriesScope:
    no_identity = (variant is not None and not _normalize(variant)) or (
        series_id is not None and not _normalize(series_id)
    )
    return SeriesScope(
        state=ScopeState.EMPTY if no_identity else ScopeState.ACTIVE,
        provider_ids=_normalize(provider),
        station_ids=_normalize(station),
        product_ids=_normalize(product),
        predicates=_predicates(physical),
        restriction=RestrictionKind.EXPLICIT if variant is not None or series_id is not None else RestrictionKind.ALL,
        variants=_normalize(variant),
        series_ids=_normalize(series_id),
    )


def _record_store(record: object) -> CatalogueStore:
    store = getattr(record, "catalogue_store", None)
    if store is not None:
        return cast("CatalogueStore", store)
    return MemoryCatalogueStore(cast("PackagedCatalogArtifact", cast("Any", record).artifact))


def _matching_fact_ids_from_df(facts_df: pl.DataFrame, scope: SeriesScope) -> set[str]:
    if facts_df.is_empty():
        return set()
    if not scope.predicates:
        return set(facts_df["facts_id"].to_list())
    expr = pl.all_horizontal([pl.col(pred.field) == pred.value for pred in scope.predicates])
    return set(facts_df.filter(expr)["facts_id"].to_list())


def _matching_fact_ids_from_map(facts_by_id: Mapping[str, PhysicalFacts], scope: SeriesScope) -> set[str]:
    if not scope.predicates:
        return set(facts_by_id)
    return {fid for fid, facts in facts_by_id.items() if scope.matches_facts(facts)}


def _admitted_fact_ids_from_map(facts_by_id: Mapping[str, PhysicalFacts], scope: SeriesScope) -> set[str]:
    return {
        fid
        for fid, facts in facts_by_id.items()
        if scope.matches_facts(facts) and admission(facts).status == "supported"
    }


def _facts_ids_match_mask(facts_col: pl.Series, matching_ids: Sequence[str] | set[str]) -> pl.Series:
    if facts_col.is_empty():
        return pl.Series([], dtype=pl.Boolean)
    id_list = list(matching_ids)
    if not id_list:
        return pl.repeat(False, facts_col.len(), dtype=pl.Boolean, eager=True)
    if (facts_col.list.len() == 1).all():
        return facts_col.list.first().is_in(id_list)
    return facts_col.list.eval(pl.element().is_in(id_list)).list.any()


def _series_match_expr(
    scope: SeriesScope,
    matching_fact_ids: Sequence[str] | set[str],
    *,
    include_predicates: bool = True,
) -> pl.Expr:
    if scope.state is ScopeState.EMPTY:
        return pl.lit(False)
    clauses: list[pl.Expr] = [pl.col("facts_ids").list.len() > 0]
    if scope.provider_ids:
        clauses.append(pl.col("provider_id").is_in(list(scope.provider_ids)))
    if scope.station_ids:
        clauses.append(pl.col("station_id").is_in(list(scope.station_ids)))
    if scope.product_ids:
        clauses.append(pl.col("product_id").is_in(list(scope.product_ids)))
    if scope.restriction is RestrictionKind.EXPLICIT:
        if scope.series_ids:
            clauses.append(pl.col("series_id").is_in(list(scope.series_ids)))
        if scope.variants:
            variants = list(scope.variants)
            clauses.append(pl.col("variant").is_in(variants) | pl.col("identity_published_id").is_in(variants))
    if include_predicates and scope.predicates:
        clauses.append(pl.col("facts_ids").list.eval(pl.element().is_in(list(matching_fact_ids))).list.any())
    return pl.all_horizontal(clauses)


def _filter_admitted_series_df(
    series_df: pl.DataFrame,
    scope: SeriesScope,
    facts_by_id: Mapping[str, PhysicalFacts],
) -> pl.DataFrame:
    if series_df.is_empty() or scope.state is ScopeState.EMPTY:
        return series_df.head(0)
    admitted_ids = _admitted_fact_ids_from_map(facts_by_id, scope)
    if not admitted_ids:
        return series_df.head(0)
    expr = _series_match_expr(scope, admitted_ids, include_predicates=False) & (
        pl.col("facts_ids").list.eval(pl.element().is_in(list(admitted_ids))).list.any()
    )
    return series_df.filter(expr)


def _validate_vocabulary(
    records: Sequence[_CatalogueRecord],
    scope: SeriesScope,
) -> tuple[tuple[_CatalogueRecord, ...], set[str] | None]:
    if not scope.provider_ids and not scope.product_ids and not scope.station_ids:
        return tuple(records), None
    providers = {str(record.provider_id) for record in records}
    for provider in scope.provider_ids:
        if provider not in providers:
            raise UnknownProviderError(provider)
    provider_set = set(scope.provider_ids)
    relevant = tuple(record for record in records if not provider_set or record.provider_id in provider_set)
    if scope.product_ids:
        products = {value for record in relevant for value in _record_store(record).read_product_ids()}
        for product in scope.product_ids:
            if product not in products:
                raise UnknownProductError(product)
    providers_with_stations: set[str] | None = None
    if scope.station_ids:
        wanted_stations = list(scope.station_ids)
        found_stations: set[str] = set()
        providers_with_stations = set()
        for record in relevant:
            hits = _collect_streaming(
                _record_store(record)
                .scan_stations()
                .filter(pl.col("station_id").is_in(wanted_stations))
                .select("station_id")
            )["station_id"].to_list()
            if hits:
                found_stations.update(hits)
                providers_with_stations.add(str(record.provider_id))
        for station in scope.station_ids:
            if station not in found_stations:
                raise UnknownStationError(station, scope.provider_ids)
    return relevant, providers_with_stations


def _empty_compact_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_COMPACT_SERIES_SCHEMA)


def _empty_templates_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_TEMPLATES_SCHEMA)


def _template_sid_resolver(
    provider_id: str,
    templates_df: pl.DataFrame,
) -> dict[int, tuple[tuple[str | None, ...], str | None]]:
    prov_is_plain = _PLAIN_JSON_ASCII_FULLMATCH(provider_id) is not None
    lookup: dict[int, tuple[tuple[str | None, ...], str | None]] = {}
    for tidx, ikey, ins, ipub in templates_df.select(
        "_tidx", "identity_key", "identity_namespace", "identity_published_id"
    ).iter_rows():
        parts: tuple[str | None, ...] = tuple(ikey) if ikey is not None else (ins, ipub)
        if prov_is_plain and all(
            part is None or (type(part) is str and _PLAIN_JSON_ASCII_FULLMATCH(part) is not None) for part in parts
        ):
            suffix_json: str | None = ",".join("null" if part is None else f'"{part}"' for part in parts)
        else:
            suffix_json = None
        lookup[int(tidx)] = (parts, suffix_json)
    return lookup


def _derive_sid(
    provider_id: str,
    prov_json: str,
    prov_is_plain: bool,
    station: str,
    tidx: int,
    t_lookup: Mapping[int, tuple[tuple[str | None, ...], str | None]],
    station_plain_cache: dict[str, bool],
) -> str:
    stat_plain = station_plain_cache.get(station)
    if stat_plain is None:
        stat_plain = prov_is_plain and _PLAIN_JSON_ASCII_FULLMATCH(station) is not None
        station_plain_cache[station] = stat_plain
    parts, suffix_json = t_lookup[tidx]
    if stat_plain and suffix_json is not None:
        return hashlib.sha256(f'[{prov_json},"{station}",{suffix_json}]'.encode("ascii")).hexdigest()
    return stable_id(provider_id, station, *parts)


def _validate_template_unit_defs(
    provider_id: str,
    templates_df: pl.DataFrame,
    used_tidx: set[int],
    facts_by_id: Mapping[str, PhysicalFacts],
) -> None:
    checked_pairs: set[tuple[str, tuple[str, ...]]] = set()
    for tidx, ns, fids in templates_df.select("_tidx", "identity_namespace", "facts_ids").iter_rows():
        if int(tidx) not in used_tidx:
            continue
        key = (ns, tuple(fids))
        if key in checked_pairs:
            continue
        checked_pairs.add(key)
        for fid in fids:
            unit_def = facts_by_id[fid].source_unit_definition
            if unit_def is not None and (unit_def.provider_id != provider_id or unit_def.namespace != ns):
                raise ValueError("Source-unit code definition does not apply to this provider and source namespace")


def _sort_lists_if_needed(
    out_st: list[str],
    out_pr: list[str],
    out_ck: list[date],
    out_ti: list[int],
    out_sid: list[str],
) -> tuple[list[str], list[str], list[date], list[int], list[str]]:
    n = len(out_st)
    if n <= 1:
        return out_st, out_pr, out_ck, out_ti, out_sid
    if all((out_st[i], out_pr[i], out_sid[i]) <= (out_st[i + 1], out_pr[i + 1], out_sid[i + 1]) for i in range(n - 1)):
        return out_st, out_pr, out_ck, out_ti, out_sid
    order = sorted(range(n), key=lambda i: (out_st[i], out_pr[i], out_sid[i]))
    return (
        [out_st[i] for i in order],
        [out_pr[i] for i in order],
        [out_ck[i] for i in order],
        [out_ti[i] for i in order],
        [out_sid[i] for i in order],
    )


def _filter_compact_by_scope(
    compact_df: pl.DataFrame,
    templates_df: pl.DataFrame,
    scope: SeriesScope,
    matching_fact_ids: set[str],
    *,
    include_predicates: bool = True,
) -> pl.DataFrame:
    if scope.state is ScopeState.EMPTY or compact_df.is_empty():
        return compact_df.head(0)
    df = compact_df
    if scope.provider_ids:
        df = df.filter(pl.col("provider_id").is_in(list(scope.provider_ids)))
    if scope.station_ids:
        df = df.filter(pl.col("station_id").is_in(list(scope.station_ids)))
    if scope.product_ids:
        df = df.filter(pl.col("product_id").is_in(list(scope.product_ids)))
    if scope.restriction is RestrictionKind.EXPLICIT and scope.series_ids:
        df = df.filter(pl.col("series_id").is_in(list(scope.series_ids)))
    if df.is_empty():
        return df

    tmpl = templates_df
    filtered_tmpl = False
    if scope.restriction is RestrictionKind.EXPLICIT and scope.variants:
        variants = list(scope.variants)
        tmpl = tmpl.filter(pl.col("variant").is_in(variants) | pl.col("identity_published_id").is_in(variants))
        filtered_tmpl = True
    if include_predicates and scope.predicates:
        tmpl = tmpl.filter(_facts_ids_match_mask(tmpl["facts_ids"], matching_fact_ids))
        filtered_tmpl = True
    if filtered_tmpl:
        if tmpl.is_empty():
            return df.head(0)
        if tmpl.height < templates_df.height:
            df = df.filter(pl.col("_tidx").is_in(tmpl["_tidx"].to_list()))
    return df


def _expand_provider_series(
    provider_id: str,
    store: CatalogueStore,
    facts_by_id: Mapping[str, PhysicalFacts],
    matching_fact_ids: set[str],
    scope: SeriesScope,
    target_series_ids: set[str] | None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame | None] | None:
    """Scan source_series and station_products once with scalar pushdown and no wide joins."""
    pred_expr = (
        pl.col("facts_ids").list.eval(pl.element().is_in(list(matching_fact_ids))).list.any()
        if scope.predicates
        else None
    )
    ss_df = _empty_templates_df()
    if matching_fact_ids:
        ss_lf = store.scan_source_series()
        if scope.product_ids:
            ss_lf = ss_lf.filter(pl.col("product_id").is_in(list(scope.product_ids)))
        if scope.station_ids:
            stat_list = list(scope.station_ids)
            # Push pure scalar station_id predicate into Parquet BEFORE list.eval operations.
            ss_lf = ss_lf.filter(pl.col("station_id").is_in(stat_list) | pl.col("station_id").is_null())
            ss_raw = _collect_streaming(ss_lf.drop("provider_id"))
            if not ss_raw.is_empty():
                ss_raw = ss_raw.filter(
                    pl.col("station_id").is_not_null()
                    | pl.col("station_ids").list.eval(pl.element().is_in(stat_list)).list.any()
                    | (pl.col("station_ids").list.len() == 0)
                )
            if pred_expr is not None and not ss_raw.is_empty():
                ss_raw = ss_raw.filter(pred_expr.any().over("product_id"))
        else:
            if pred_expr is not None:
                m_prods = _collect_streaming(
                    ss_lf.select("product_id", "facts_ids").filter(pred_expr).select("product_id").unique()
                )["product_id"].to_list()
                if not m_prods:
                    return None
                ss_lf = ss_lf.filter(pl.col("product_id").is_in(m_prods))
            elif target_series_ids is not None and not scope.variants and not scope.provider_ids:
                sid_expr = (
                    pl.col("series_id").is_null()
                    | (pl.col("series_id") == "")
                    | pl.col("series_id").is_in(list(target_series_ids))
                )
                ss_lf = ss_lf.filter(sid_expr.any().over("product_id"))
            ss_raw = _collect_streaming(ss_lf.drop("provider_id"))
    else:
        ss_raw = pl.DataFrame()

    if ss_raw.is_empty():
        if scope.predicates:
            return None
        unmatched = _unmatched_station_products(store, scope, None)
        if unmatched.is_empty():
            return None
        return _empty_compact_df(), ss_df, unmatched

    sp_lf = store.scan_station_products().filter(pl.col("availability") != "unavailable")
    if scope.station_ids:
        sp_lf = sp_lf.filter(pl.col("station_id").is_in(list(scope.station_ids)))
    if scope.predicates:
        sp_lf = sp_lf.filter(pl.col("product_id").is_in(ss_raw["product_id"].unique().to_list()))
    elif scope.product_ids:
        sp_lf = sp_lf.filter(pl.col("product_id").is_in(list(scope.product_ids)))
    sp_df = _collect_streaming(sp_lf.select("station_id", "product_id", "last_catalogue_check"))
    if sp_df.is_empty():
        return None

    ss_indexed = ss_raw.with_row_index("_tidx")
    templates_df = ss_indexed.select(list(_TEMPLATES_SCHEMA))

    need_derive = ss_indexed["series_id"].null_count() > 0 or bool((ss_indexed["series_id"] == "").any())
    all_station_scoped = ss_raw["station_id"].null_count() == 0
    t_lookup = _template_sid_resolver(provider_id, ss_indexed) if need_derive else {}
    prov_is_plain = _PLAIN_JSON_ASCII_FULLMATCH(provider_id) is not None
    prov_json = f'"{provider_id}"'
    station_plain_cache: dict[str, bool] = {}

    unmatched_df: pl.DataFrame | None = None
    if all_station_scoped and sp_df.height > 500:
        matched = _collect_streaming(
            sp_df.lazy().join(
                ss_indexed.select("_tidx", "station_id", "product_id", "series_id").lazy(),
                on=["station_id", "product_id"],
                how="inner",
            )
        )
        if not scope.predicates:
            um = _collect_streaming(
                sp_df.lazy().join(
                    ss_indexed.select("station_id", "product_id").unique().lazy(),
                    on=["station_id", "product_id"],
                    how="anti",
                )
            )
            if not um.is_empty():
                unmatched_df = um
        del ss_raw, ss_indexed, sp_df
        if matched.is_empty():
            return (_empty_compact_df(), _empty_templates_df(), unmatched_df) if unmatched_df is not None else None
        if need_derive and (matched["series_id"].null_count() > 0 or bool((matched["series_id"] == "").any())):
            sids = [
                sid or _derive_sid(provider_id, prov_json, prov_is_plain, st, int(ti), t_lookup, station_plain_cache)
                for st, ti, sid in zip(
                    matched["station_id"].to_list(),
                    matched["_tidx"].to_list(),
                    matched["series_id"].to_list(),
                    strict=True,
                )
            ]
            matched = matched.with_columns(pl.Series("series_id", sids, dtype=pl.String))
        cdf = matched.select(
            _repeat_shared(provider_id, matched.height, pl.String, "provider_id"),
            "station_id",
            "product_id",
            "last_catalogue_check",
            "series_id",
            "_tidx",
        )
        del matched
        if cdf.height > 1:
            cdf = cdf.sort(["station_id", "product_id", "series_id"])
    else:
        pair_map: dict[tuple[str, str], list[tuple[int, str | None]]] = {}
        prod_map: dict[str, list[tuple[int, str | None]]] = {}
        allowed_stations = set(scope.station_ids) if scope.station_ids else None
        sls_iter: list[list[str] | None] = (
            [None] * ss_indexed.height if all_station_scoped else ss_indexed["station_ids"].to_list()
        )
        for st, sls, pr, ti, sid in zip(
            ss_indexed["station_id"].to_list(),
            sls_iter,
            ss_indexed["product_id"].to_list(),
            ss_indexed["_tidx"].to_list(),
            ss_indexed["series_id"].to_list(),
            strict=True,
        ):
            t_i = int(ti)
            if st is not None:
                pair_map.setdefault((st, pr), []).append((t_i, sid))
            elif sls:
                for s_one in sls:
                    if allowed_stations is None or s_one in allowed_stations:
                        pair_map.setdefault((s_one, pr), []).append((t_i, sid))
            else:
                prod_map.setdefault(pr, []).append((t_i, sid))
        del ss_raw, ss_indexed

        if not pair_map and prod_map and all(len(v) == 1 for v in prod_map.values()):
            prod_to_ti = {pr: v[0][0] for pr, v in prod_map.items()}
            prod_to_sid = {pr: v[0][1] for pr, v in prod_map.items()}
            sp_prods = set(sp_df["product_id"].unique().to_list())
            matched_prods = list(prod_to_ti)
            if sp_prods.issubset(prod_to_ti):
                sp_matched = sp_df
            else:
                matched_mask = pl.col("product_id").is_in(matched_prods)
                sp_matched = sp_df.filter(matched_mask)
                if not scope.predicates:
                    um = sp_df.filter(~matched_mask)
                    if not um.is_empty():
                        unmatched_df = um
            del sp_df, pair_map, prod_map
            if sp_matched.is_empty():
                return (_empty_compact_df(), _empty_templates_df(), unmatched_df) if unmatched_df is not None else None
            sp_st = sp_matched["station_id"].to_list()
            sp_pr = sp_matched["product_id"].to_list()
            if all(prod_to_sid[pr] for pr in prod_to_sid if pr in sp_prods):
                sids = [prod_to_sid[pr] or "" for pr in sp_pr]
            else:
                sids = [
                    prod_to_sid[pr]
                    or _derive_sid(
                        provider_id,
                        prov_json,
                        prov_is_plain,
                        st,
                        prod_to_ti[pr],
                        t_lookup,
                        station_plain_cache,
                    )
                    for st, pr in zip(sp_st, sp_pr, strict=True)
                ]
            ti_series = sp_matched["product_id"].replace_strict(prod_to_ti, return_dtype=pl.UInt32)
            cdf = pl.DataFrame(
                {
                    "provider_id": _repeat_shared(provider_id, sp_matched.height, pl.String, "provider_id"),
                    "station_id": sp_matched["station_id"],
                    "product_id": sp_matched["product_id"],
                    "last_catalogue_check": sp_matched["last_catalogue_check"],
                    "series_id": pl.Series("series_id", sids, dtype=pl.String),
                    "_tidx": ti_series.alias("_tidx"),
                },
                schema=_COMPACT_SERIES_SCHEMA,
            )
            if (
                cdf.height > 1
                and not cdf.select(pl.struct(["station_id", "product_id", "series_id"]).alias("_k"))["_k"].is_sorted()
            ):
                cdf = cdf.sort(["station_id", "product_id", "series_id"])
        else:
            out_st: list[str] = []
            out_pr: list[str] = []
            out_ck: list[date] = []
            out_ti: list[int] = []
            out_sid: list[str] = []
            um_st: list[str] = []
            um_pr: list[str] = []
            um_ck: list[date] = []
            collect_um = not scope.predicates
            for st, pr, ck in zip(
                sp_df["station_id"].to_list(),
                sp_df["product_id"].to_list(),
                sp_df["last_catalogue_check"].to_list(),
                strict=True,
            ):
                entries = pair_map.get((st, pr))
                if entries is None:
                    entries = prod_map.get(pr)
                if not entries:
                    if collect_um:
                        um_st.append(st)
                        um_pr.append(pr)
                        um_ck.append(ck)
                    continue
                for ti, sid in entries:
                    if not sid:
                        sid = _derive_sid(
                            provider_id,
                            prov_json,
                            prov_is_plain,
                            st,
                            ti,
                            t_lookup,
                            station_plain_cache,
                        )
                    out_st.append(st)
                    out_pr.append(pr)
                    out_ck.append(ck)
                    out_ti.append(ti)
                    out_sid.append(sid)
            del sp_df, pair_map, prod_map
            if um_st:
                unmatched_df = pl.DataFrame(
                    {
                        "station_id": pl.Series(um_st, dtype=pl.String),
                        "product_id": pl.Series(um_pr, dtype=pl.String),
                        "last_catalogue_check": pl.Series(um_ck, dtype=pl.Date),
                    }
                )
            if not out_st:
                return (_empty_compact_df(), _empty_templates_df(), unmatched_df) if unmatched_df is not None else None
            out_st, out_pr, out_ck, out_ti, out_sid = _sort_lists_if_needed(out_st, out_pr, out_ck, out_ti, out_sid)
            cdf = pl.DataFrame(
                {
                    "provider_id": _repeat_shared(provider_id, len(out_st), pl.String, "provider_id"),
                    "station_id": pl.Series(out_st, dtype=pl.String),
                    "product_id": pl.Series(out_pr, dtype=pl.String),
                    "last_catalogue_check": pl.Series(out_ck, dtype=pl.Date),
                    "series_id": pl.Series(out_sid, dtype=pl.String),
                    "_tidx": pl.Series(out_ti, dtype=pl.UInt32),
                },
                schema=_COMPACT_SERIES_SCHEMA,
            )

    if cdf.is_empty():
        return (_empty_compact_df(), _empty_templates_df(), unmatched_df) if unmatched_df is not None else None

    used_tidx = {int(v) for v in cdf["_tidx"].unique().to_list()}
    _validate_template_unit_defs(provider_id, templates_df, used_tidx, facts_by_id)

    if cdf["series_id"].n_unique() != cdf.height:
        raise FatalContractError(f"Catalogue for provider {provider_id} contains duplicate source-series identities")

    if pred_expr is not None:
        matching_tidx = {
            int(v)
            for v in templates_df.filter(_facts_ids_match_mask(templates_df["facts_ids"], matching_fact_ids))[
                "_tidx"
            ].to_list()
        }
        if not used_tidx & matching_tidx:
            return None
        if not used_tidx.issubset(matching_tidx):
            matched_rows = cdf.filter(pl.col("_tidx").is_in(sorted(matching_tidx)))
            matched_pairs = matched_rows.select("station_id", "product_id").unique()
            cdf = cdf.join(matched_pairs, on=["station_id", "product_id"], how="semi")
            if cdf.is_empty():
                return None

    return cdf, templates_df, unmatched_df


def _unmatched_station_products(
    store: CatalogueStore,
    scope: SeriesScope,
    existing_df: pl.DataFrame | None = None,
) -> pl.DataFrame:
    sp_lf = store.scan_station_products().filter(pl.col("availability") != "unavailable")
    if scope.station_ids:
        sp_lf = sp_lf.filter(pl.col("station_id").is_in(list(scope.station_ids)))
    if scope.product_ids:
        sp_lf = sp_lf.filter(pl.col("product_id").is_in(list(scope.product_ids)))
    sp_df = _collect_streaming(sp_lf.select("station_id", "product_id", "last_catalogue_check"))
    if sp_df.is_empty() or existing_df is None or existing_df.is_empty():
        return sp_df
    return sp_df.join(
        existing_df.select("station_id", "product_id").unique(), on=["station_id", "product_id"], how="anti"
    )


def _build_provider_inventories(
    provider_id: str,
    store: CatalogueStore,
    series_with_check: pl.DataFrame,
    scope: SeriesScope,
    extra_pairs: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Build compact _SELECTION_INVENTORY_SCHEMA frame for retained (station_id, product_id) cohorts."""
    has_extra = extra_pairs is not None and not extra_pairs.is_empty()
    if series_with_check.is_empty() and not has_extra:
        return _empty_inventories_df()

    if series_with_check.is_empty():
        assert extra_pairs is not None
        unique_extra = extra_pairs.select("station_id", "product_id", "last_catalogue_check").unique(
            subset=["station_id", "product_id"], keep="first", maintain_order=True
        )
        grouped = unique_extra.with_columns(
            pl.Series("members", [[] for _ in range(unique_extra.height)], dtype=pl.List(pl.String))
        ).sort(["station_id", "product_id"])
    else:
        grouped = series_with_check.group_by(
            ["station_id", "product_id", "last_catalogue_check"], maintain_order=True
        ).agg(pl.col("series_id").alias("members"))
        if has_extra:
            assert extra_pairs is not None
            missing = extra_pairs.select("station_id", "product_id", "last_catalogue_check").join(
                grouped.select("station_id", "product_id"), on=["station_id", "product_id"], how="anti"
            )
            if not missing.is_empty():
                missing = missing.unique(
                    subset=["station_id", "product_id"], keep="first", maintain_order=True
                ).with_columns(pl.Series("members", [[] for _ in range(missing.height)], dtype=pl.List(pl.String)))
                grouped = pl.concat([grouped, missing], how="vertical")
        grouped = grouped.sort(["station_id", "product_id"])

    pairs_df = grouped.select("station_id", "product_id", "last_catalogue_check")
    claims_lf = store.scan_series_claims()
    if scope.station_ids:
        claims_lf = claims_lf.filter(pl.col("station_id").is_in(list(scope.station_ids)))
    else:
        stat_prods = pairs_df["station_id"].unique()
        if stat_prods.len() <= 1024:
            claims_lf = claims_lf.filter(pl.col("station_id").is_in(stat_prods.to_list()))
    claims_lf = claims_lf.filter(pl.col("product_id").is_in(pairs_df["product_id"].unique().to_list()))
    claim_rows = _collect_streaming(
        claims_lf.join(pairs_df.select("station_id", "product_id").lazy(), on=["station_id", "product_id"], how="semi")
    )

    claims_by_pair: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {}
    if not claim_rows.is_empty():
        grouped_claims: dict[tuple[str, str], list[dict[str, object]]] = {}
        c_cols = claim_rows.to_dict(as_series=False)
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
            grouped_claims.setdefault((c_stat, c_prod), []).append(
                {
                    "provider_id": c_prov,
                    "station_id": c_stat,
                    "product_id": c_prod,
                    "identity": {
                        "namespace": c_ns,
                        "published_id": c_pub,
                        "description": c_desc,
                        "origin": "catalogue",
                        "evidence": list(c_ev),
                    },
                    "native_coordinates": [[coord["name"], coord["value"]] for coord in c_coords],
                }
            )
        for pair_key, pair_claims in grouped_claims.items():
            encoded_items = tuple(json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in pair_claims)
            claims_by_pair[pair_key] = (
                json.dumps(pair_claims, ensure_ascii=False, separators=(",", ":")),
                encoded_items,
            )

    g_cols = grouped.to_dict(as_series=False)
    n_inv = grouped.height
    prov_is_plain = _PLAIN_JSON_ASCII_FULLMATCH(provider_id) is not None
    prov_json = f'"{provider_id}"'
    sha256 = hashlib.sha256
    date_cache: dict[object, tuple[str, str, bool]] = {}
    prod_plain_cache: dict[str, bool] = {}

    snap_ids: list[str] = []
    members_col: list[list[str]] = []
    claims_json_col: list[str] = []
    reasons_col: list[str] = []

    for station, product, check_date, raw_members in zip(
        g_cols["station_id"],
        g_cols["product_id"],
        g_cols["last_catalogue_check"],
        g_cols["members"],
        strict=True,
    ):
        d_info = date_cache.get(check_date)
        if d_info is None:
            vintage = check_date.isoformat()
            reason = (
                f"Catalogue check date {vintage}; exact inventory acquisition instant is not represented by this date. "
                "Static snapshot does not establish exhaustive current or historical source inventory."
            )
            vint_plain = _PLAIN_JSON_ASCII_FULLMATCH(vintage) is not None
            d_info = (vintage, reason, vint_plain)
            date_cache[check_date] = d_info
        else:
            vintage, reason, vint_plain = d_info

        claim_entry = claims_by_pair.get((station, product))
        if claim_entry is not None:
            claims_json, claim_hash_items = claim_entry
            members_list: list[str] = []
            snap_id = stable_id(provider_id, station, product, vintage, *claim_hash_items)
        else:
            claims_json = "[]"
            members_list = raw_members
            prod_plain = prod_plain_cache.get(product)
            if prod_plain is None:
                prod_plain = _PLAIN_JSON_ASCII_FULLMATCH(product) is not None
                prod_plain_cache[product] = prod_plain
            stat_plain = prov_is_plain and _PLAIN_JSON_ASCII_FULLMATCH(station) is not None
            if (
                stat_plain
                and prod_plain
                and vint_plain
                and all(_PLAIN_JSON_ASCII_FULLMATCH(m) is not None for m in members_list)
            ):
                if len(members_list) == 1:
                    payload = f'[{prov_json},"{station}","{product}","{vintage}","{members_list[0]}"]'
                elif not members_list:
                    payload = f'[{prov_json},"{station}","{product}","{vintage}"]'
                else:
                    m_str = ",".join(f'"{m}"' for m in members_list)
                    payload = f'[{prov_json},"{station}","{product}","{vintage}",{m_str}]'
                snap_id = sha256(payload.encode("ascii")).hexdigest()
            else:
                snap_id = stable_id(provider_id, station, product, vintage, *members_list)

        snap_ids.append(snap_id)
        members_col.append(members_list)
        claims_json_col.append(claims_json)
        reasons_col.append(reason)

    ev_list = [f"catalogue:{provider_id}:station_product.last_catalogue_check"]
    return pl.DataFrame(
        {
            "snapshot_id": pl.Series(snap_ids, dtype=pl.String),
            "scope_state": _repeat_shared("active", n_inv, pl.String, "scope_state"),
            "scope_provider_ids": _repeat_shared([provider_id], n_inv, pl.List(pl.String), "scope_provider_ids"),
            "scope_station_ids": grouped.select(pl.concat_list("station_id").alias("s"))["s"],
            "scope_product_ids": grouped.select(pl.concat_list("product_id").alias("p"))["p"],
            "scope_predicates_json": _repeat_shared("[]", n_inv, pl.String, "scope_predicates_json"),
            "scope_restriction": _repeat_shared("all", n_inv, pl.String, "scope_restriction"),
            "scope_variants": _repeat_shared([], n_inv, pl.List(pl.String), "scope_variants"),
            "scope_series_ids": _repeat_shared([], n_inv, pl.List(pl.String), "scope_series_ids"),
            "members": pl.Series("members", members_col, dtype=pl.List(pl.String)),
            "member_facts_json": _repeat_shared("[]", n_inv, pl.String, "member_facts_json"),
            "completeness": _repeat_shared("incomplete", n_inv, pl.String, "completeness"),
            "access": _repeat_shared("catalogue", n_inv, pl.String, "access"),
            "origin": _repeat_shared("catalogue", n_inv, pl.String, "origin"),
            "acquired_at": _repeat_shared(None, n_inv, pl.String, "acquired_at"),
            "catalogue_check_date": grouped["last_catalogue_check"],
            "catalogue_claims_json": pl.Series("catalogue_claims_json", claims_json_col, dtype=pl.String),
            "window_json": _repeat_shared(None, n_inv, pl.String, "window_json"),
            "evidence": _repeat_shared(ev_list, n_inv, pl.List(pl.String), "evidence"),
            "reason": pl.Series("reason", reasons_col, dtype=pl.String),
        },
        schema=_SELECTION_INVENTORY_SCHEMA,
    )


def _find(records: Sequence[_CatalogueRecord], *, on_issue: OnIssue = "warn", **filters) -> _Selection:
    scope = _selection_scope(**filters)
    relevant, providers_with_stations = _validate_vocabulary(records, scope)
    if scope.state is ScopeState.EMPTY:
        return _with_selection_diagnostics(
            _Selection(
                scope=scope,
                known_series=_LAZY,
                inventories=_LAZY,
                locations=_LAZY,
                _frames=_SelectionFrames(
                    series_df=_empty_series_df(),
                    inventories_df=_empty_inventories_df(),
                    locations_df=_empty_locations_df(),
                    facts_df=_empty_facts_df(),
                ),
            ),
            on_issue,
        )

    candidates = (
        tuple(r for r in relevant if str(r.provider_id) in providers_with_stations)
        if providers_with_stations is not None
        else relevant
    )
    target_sids = (
        set(scope.series_ids) if (scope.restriction is RestrictionKind.EXPLICIT and scope.series_ids) else None
    )
    target_vars = set(scope.variants) if (scope.restriction is RestrictionKind.EXPLICIT and scope.variants) else None
    is_explicit = scope.restriction is RestrictionKind.EXPLICIT and (target_sids is not None or target_vars is not None)
    unfiltered_locations = not scope.predicates and scope.restriction is RestrictionKind.ALL and not scope.product_ids
    loc_station_filter = tuple(scope.station_ids) if (unfiltered_locations and scope.station_ids) else None

    per_provider_raw: list[
        tuple[
            str,
            CatalogueStore,
            pl.DataFrame,
            dict[str, PhysicalFacts],
            pl.DataFrame,
            pl.DataFrame,
            pl.DataFrame | None,
        ]
    ] = []
    found_sids: set[str] = set()
    found_vars: set[str] = set()
    provenance_sha256: dict[str, str | None] = {}
    location_only_stores: list[tuple[str, CatalogueStore, tuple[str, ...] | None]] = []

    for record in candidates:
        pid = str(record.provider_id)
        store = _record_store(record)
        facts_df, facts_by_id = store.read_physical_facts()
        matching_fact_ids = _matching_fact_ids_from_df(facts_df, scope)
        if not matching_fact_ids and scope.predicates:
            continue

        result = _expand_provider_series(
            pid,
            store,
            facts_by_id,
            matching_fact_ids,
            scope,
            target_sids,
        )
        if is_explicit:
            cdf = result[0] if result is not None else _empty_compact_df()
            tdf = result[1] if result is not None else _empty_templates_df()
            unmatched_sp = result[2] if result is not None else None
            has_unmatched = unmatched_sp is not None and not unmatched_sp.is_empty()
            explicit_hits = _empty_compact_df()
            if not cdf.is_empty():
                explicit_hits = cdf
                if target_sids is not None:
                    explicit_hits = explicit_hits.filter(pl.col("series_id").is_in(list(target_sids)))
                if target_vars is not None and not explicit_hits.is_empty():
                    v_list = list(target_vars)
                    v_tmpl = tdf.filter(pl.col("variant").is_in(v_list) | pl.col("identity_published_id").is_in(v_list))
                    if v_tmpl.is_empty():
                        explicit_hits = explicit_hits.head(0)
                    else:
                        explicit_hits = explicit_hits.filter(pl.col("_tidx").is_in(v_tmpl["_tidx"].to_list()))
                if not explicit_hits.is_empty():
                    if target_sids is not None:
                        found_sids.update(explicit_hits["series_id"].to_list())
                    if target_vars is not None:
                        hit_tidx = set(explicit_hits["_tidx"].unique().to_list())
                        for tidx, v_val, pub_val in tdf.select("_tidx", "variant", "identity_published_id").iter_rows():
                            if int(tidx) in hit_tidx:
                                if v_val in target_vars:
                                    found_vars.add(v_val)
                                if pub_val in target_vars:
                                    found_vars.add(pub_val)
            keep_for_unresolved = bool(scope.provider_ids or scope.station_ids or scope.predicates)
            if (not cdf.is_empty() or has_unmatched) and (keep_for_unresolved or not explicit_hits.is_empty()):
                per_provider_raw.append((pid, store, facts_df, facts_by_id, cdf, tdf, unmatched_sp))
            continue

        if result is None:
            if unfiltered_locations:
                st_lf = store.scan_stations()
                if loc_station_filter is not None:
                    st_lf = st_lf.filter(pl.col("station_id").is_in(list(loc_station_filter)))
                if _collect_streaming(st_lf.limit(1)).height > 0:
                    location_only_stores.append((pid, store, loc_station_filter))
                    provenance_sha256[pid] = store.provenance_sha256()
            continue

        cdf, tdf, unmatched_sp = result
        per_provider_raw.append((pid, store, facts_df, facts_by_id, cdf, tdf, unmatched_sp))

    all_explicit_resolved = (
        is_explicit
        and (target_sids is None or target_sids.issubset(found_sids))
        and (target_vars is None or target_vars.issubset(found_vars))
    )

    chunks: list[_ProviderSeriesChunk] = []
    combined_facts_by_id: dict[str, PhysicalFacts] = {}

    for pid, store, facts_df, facts_by_id, cdf, tdf, unmatched_sp in per_provider_raw:
        has_series = not cdf.is_empty()
        has_unmatched = unmatched_sp is not None and not unmatched_sp.is_empty()
        if not has_series and not has_unmatched:
            continue
        cohort_df = cdf
        effective_unmatched = unmatched_sp
        if all_explicit_resolved:
            if not has_series:
                continue
            matched_rows = cohort_df
            if target_sids is not None:
                matched_rows = matched_rows.filter(pl.col("series_id").is_in(list(target_sids)))
            if target_vars is not None and not matched_rows.is_empty():
                v_list = list(target_vars)
                v_tmpl = tdf.filter(pl.col("variant").is_in(v_list) | pl.col("identity_published_id").is_in(v_list))
                matched_rows = (
                    matched_rows.filter(pl.col("_tidx").is_in(v_tmpl["_tidx"].to_list()))
                    if not v_tmpl.is_empty()
                    else matched_rows.head(0)
                )
            if matched_rows.is_empty():
                continue
            cohort_pairs = matched_rows.select("station_id", "product_id").unique()
            cohort_df = cohort_df.join(cohort_pairs, on=["station_id", "product_id"], how="semi")
            effective_unmatched = None

        provenance_sha256[pid] = store.provenance_sha256()
        used_facts_map: dict[str, PhysicalFacts] = {}
        if not cohort_df.is_empty():
            used_tidx = set(cohort_df["_tidx"].unique().to_list())
            used_fids = {
                str(fid)
                for tidx, fids in tdf.select("_tidx", "facts_ids").iter_rows()
                if int(tidx) in used_tidx
                for fid in fids
            }
            used_facts_map = {fid: facts_by_id[fid] for fid in used_fids}
            for fid, fact_obj in used_facts_map.items():
                prev = combined_facts_by_id.get(fid)
                if prev is None:
                    combined_facts_by_id[fid] = fact_obj
                elif prev != fact_obj:
                    raise FatalContractError(f"Duplicate facts_id with conflicting facts: {fid!r}")

        chunks.append(
            _ProviderSeriesChunk(
                provider_id=pid,
                store=store,
                compact_df=cohort_df,
                templates_df=tdf,
                unmatched_pairs_df=effective_unmatched,
                unfiltered_locations=unfiltered_locations,
                location_station_ids=loc_station_filter,
                facts_df=facts_df,
                facts_by_id=MappingProxyType(used_facts_map),
            )
        )
    per_provider_raw.clear()

    if scope.provider_ids:
        candidate_map = {str(r.provider_id): r for r in candidates}
        for pid in scope.provider_ids:
            if pid not in provenance_sha256 and pid in candidate_map:
                provenance_sha256[pid] = _record_store(candidate_map[pid]).provenance_sha256()

    selected = _Selection(
        scope=scope,
        known_series=_LAZY,
        inventories=_LAZY,
        issues=(),
        locations=_LAZY,
        catalogue_provenance_sha256=provenance_sha256,
        _frames=_SelectionFrames(
            facts_by_id=MappingProxyType(combined_facts_by_id),
            provider_chunks=tuple(chunks),
            location_only_stores=tuple(location_only_stores),
        ),
    )
    return _with_selection_diagnostics(selected, on_issue)


def _pick(
    records: Sequence[_CatalogueRecord], selection: _Selection, *, on_issue: OnIssue = "warn", **filters
) -> _Selection:
    _require_selection(selection)
    requested = _selection_scope(**filters)
    frames = selection._frames
    use_chunks = (
        frames is not None
        and _is_lazy_field(selection, "known_series")
        and not frames.has_materialized_series
        and frames._provider_chunks is not None
    )
    if requested.provider_ids:
        if use_chunks and frames is not None and frames._provider_chunks is not None:
            sel_providers = {chunk.provider_id for chunk in frames._provider_chunks if not chunk.compact_df.is_empty()}
        elif frames is not None and _is_lazy_field(selection, "known_series"):
            sel_providers = set(frames.series_df["provider_id"].unique().to_list())
        else:
            sel_providers = {item.provider_id for item in selection.known_series}
        providers = {str(record.provider_id) for record in records} | sel_providers
        for provider in requested.provider_ids:
            if provider not in providers:
                raise UnknownProviderError(provider)
    if requested.product_ids:
        if use_chunks and frames is not None and frames._provider_chunks is not None:
            sel_products = {
                p
                for chunk in frames._provider_chunks
                if not chunk.compact_df.is_empty()
                for p in chunk.compact_df["product_id"].unique().to_list()
            }
        elif frames is not None and _is_lazy_field(selection, "known_series"):
            sel_products = set(frames.series_df["product_id"].unique().to_list())
        else:
            sel_products = {item.product_id for item in selection.known_series}
        products = sel_products | {value for record in records for value in _record_store(record).read_product_ids()}
        for product in requested.product_ids:
            if product not in products:
                raise UnknownProductError(product)
    if requested.station_ids:
        station_providers = requested.provider_ids or selection.scope.provider_ids
        station_provider_set = set(station_providers)
        wanted = list(requested.station_ids)
        if use_chunks and frames is not None and frames._provider_chunks is not None:
            stations: set[str] = set()
            for chunk in frames._provider_chunks:
                if station_provider_set and chunk.provider_id not in station_provider_set:
                    continue
                if chunk.compact_df.is_empty():
                    continue
                hits = chunk.compact_df.filter(pl.col("station_id").is_in(wanted))["station_id"].unique().to_list()
                stations.update(hits)
        elif frames is not None and _is_lazy_field(selection, "known_series"):
            s_lf = frames.series_df.lazy().filter(pl.col("station_id").is_in(wanted))
            if station_provider_set:
                s_lf = s_lf.filter(pl.col("provider_id").is_in(list(station_provider_set)))
            stations = set(_collect_streaming(s_lf.select("station_id"))["station_id"].to_list())
        else:
            stations = {
                item.station_id
                for item in selection.known_series
                if not station_provider_set or item.provider_id in station_provider_set
            }
        missing_in_sel = [s for s in requested.station_ids if s not in stations]
        if missing_in_sel:
            for record in records:
                if station_provider_set and str(record.provider_id) not in station_provider_set:
                    continue
                hits = _collect_streaming(
                    _record_store(record)
                    .scan_stations()
                    .filter(pl.col("station_id").is_in(missing_in_sel))
                    .select("station_id")
                )["station_id"].to_list()
                stations.update(hits)
        for station in requested.station_ids:
            if station not in stations:
                raise UnknownStationError(station, station_providers)
    narrowed = _coordinate_selection(selection, _intersect_scope(selection.scope, requested))
    return _with_selection_diagnostics(narrowed, on_issue)


def _coordinate_selection(selection: _Selection, scope: SeriesScope) -> _Selection:
    """Retain coordinate-relevant prefetch evidence without rewriting acquired snapshots."""
    is_empty = scope.state is ScopeState.EMPTY
    prov_set = set(scope.provider_ids)
    stat_set = set(scope.station_ids)
    prod_set = set(scope.product_ids)

    frames = selection._frames
    if (
        frames is not None
        and _is_lazy_field(selection, "known_series")
        and _is_lazy_field(selection, "locations")
        and _is_lazy_field(selection, "inventories")
        and not frames.has_materialized_series
        and not frames.has_materialized_inventories
        and not frames.has_materialized_locations
        and frames._provider_chunks is not None
    ):
        stat_list = list(stat_set)
        prod_list = list(prod_set)
        narrowed_chunks: list[_ProviderSeriesChunk] = []
        kept_facts_by_id: dict[str, PhysicalFacts] = {}
        kept_provs = set(prov_set)
        for chunk in frames._provider_chunks:
            if is_empty or (prov_set and chunk.provider_id not in prov_set):
                continue
            cdf = chunk.compact_df
            um = chunk.unmatched_pairs_df
            if stat_set:
                if not cdf.is_empty():
                    cdf = cdf.filter(pl.col("station_id").is_in(stat_list))
                if um is not None and not um.is_empty():
                    um = um.filter(pl.col("station_id").is_in(stat_list))
            if prod_set:
                if not cdf.is_empty():
                    cdf = cdf.filter(pl.col("product_id").is_in(prod_list))
                if um is not None and not um.is_empty():
                    um = um.filter(pl.col("product_id").is_in(prod_list))
            if um is not None and um.is_empty():
                um = None

            new_unfiltered_locs = False
            new_loc_stations: tuple[str, ...] | None = None
            if chunk.unfiltered_locations and not prod_set:
                if not stat_set:
                    new_unfiltered_locs = True
                    new_loc_stations = chunk.location_station_ids
                elif chunk.location_station_ids is None:
                    new_unfiltered_locs = True
                    new_loc_stations = tuple(sorted(stat_set))
                else:
                    inter = tuple(s for s in chunk.location_station_ids if s in stat_set)
                    if inter:
                        new_unfiltered_locs = True
                        new_loc_stations = inter

            if cdf.is_empty() and um is None and not new_unfiltered_locs:
                continue

            if not cdf.is_empty():
                kept_provs.add(chunk.provider_id)
                used_tidx = set(cdf["_tidx"].unique().to_list())
                used_fids = {
                    str(fid)
                    for tidx, fids in chunk.templates_df.select("_tidx", "facts_ids").iter_rows()
                    if int(tidx) in used_tidx
                    for fid in fids
                }
                chunk_fmap = {fid: chunk.facts_by_id[fid] for fid in used_fids if fid in chunk.facts_by_id}
                kept_facts_by_id.update(chunk_fmap)
            else:
                chunk_fmap = {}
            if um is not None:
                kept_provs.add(chunk.provider_id)
            if new_unfiltered_locs:
                kept_provs.add(chunk.provider_id)

            narrowed_chunks.append(
                _ProviderSeriesChunk(
                    provider_id=chunk.provider_id,
                    store=chunk.store,
                    compact_df=cdf,
                    templates_df=chunk.templates_df,
                    unmatched_pairs_df=um,
                    unfiltered_locations=new_unfiltered_locs,
                    location_station_ids=new_loc_stations,
                    facts_df=chunk.facts_df,
                    facts_by_id=MappingProxyType(chunk_fmap),
                )
            )

        narrowed_loc_only: list[tuple[str, CatalogueStore, tuple[str, ...] | None]] = []
        if not is_empty and not prod_set:
            for pid, store, loc_stations in frames._location_only_stores:
                if prov_set and pid not in prov_set:
                    continue
                if stat_set:
                    inter = (
                        tuple(sorted(stat_set))
                        if loc_stations is None
                        else tuple(s for s in loc_stations if s in stat_set)
                    )
                    if not inter:
                        continue
                    narrowed_loc_only.append((pid, store, inter))
                else:
                    narrowed_loc_only.append((pid, store, loc_stations))
                kept_provs.add(pid)

        kept_hashes = {k: v for k, v in selection.catalogue_provenance_sha256.items() if k in kept_provs}
        return _Selection(
            scope=scope,
            known_series=_LAZY,
            inventories=_LAZY,
            issues=selection.issues,
            locations=_LAZY,
            catalogue_provenance_sha256=kept_hashes,
            series_annotations=selection.series_annotations,
            _frames=_SelectionFrames(
                facts_by_id=MappingProxyType(kept_facts_by_id),
                provider_chunks=tuple(narrowed_chunks),
                location_only_stores=tuple(narrowed_loc_only),
            ),
        )

    if frames is not None and _is_lazy_field(selection, "known_series") and _is_lazy_field(selection, "locations"):
        if _is_lazy_field(selection, "inventories"):
            if is_empty:
                inv_df = _empty_inventories_df()
            else:
                inv_clauses: list[pl.Expr] = []
                if prov_set:
                    p_list = list(prov_set)
                    inv_clauses.append(
                        (pl.col("scope_provider_ids").list.len() == 0)
                        | pl.col("scope_provider_ids").list.eval(pl.element().is_in(p_list)).list.any()
                    )
                if stat_set:
                    s_list = list(stat_set)
                    inv_clauses.append(
                        (pl.col("scope_station_ids").list.len() == 0)
                        | pl.col("scope_station_ids").list.eval(pl.element().is_in(s_list)).list.any()
                    )
                if prod_set:
                    pr_list = list(prod_set)
                    inv_clauses.append(
                        (pl.col("scope_product_ids").list.len() == 0)
                        | pl.col("scope_product_ids").list.eval(pl.element().is_in(pr_list)).list.any()
                    )
                inv_df = (
                    frames.inventories_df.filter(pl.all_horizontal(inv_clauses))
                    if inv_clauses
                    else frames.inventories_df
                )
            referenced_ids = set(inv_df["members"].explode().drop_nulls().to_list()) if not inv_df.is_empty() else set()
            inv_prov_set = (
                set(inv_df["scope_provider_ids"].explode().drop_nulls().to_list()) if not inv_df.is_empty() else set()
            )
            inv_override = None
        else:

            def _overlaps(snapshot: InventorySnapshot) -> bool:
                if is_empty:
                    return False
                snap_scope = snapshot.scope
                return (
                    (not prov_set or not snap_scope.provider_ids or not prov_set.isdisjoint(snap_scope.provider_ids))
                    and (not stat_set or not snap_scope.station_ids or not stat_set.isdisjoint(snap_scope.station_ids))
                    and (not prod_set or not snap_scope.product_ids or not prod_set.isdisjoint(snap_scope.product_ids))
                )

            inv_override = tuple(item for item in selection.inventories if _overlaps(item))
            inv_df = _empty_inventories_df()
            referenced_ids = {member for inventory in inv_override for member in inventory.members}
            inv_prov_set = {p for inventory in inv_override for p in inventory.scope.provider_ids}

        coord_scope = scope.model_copy(
            update={"predicates": (), "restriction": RestrictionKind.ALL, "variants": (), "series_ids": ()}
        )
        coord_expr = _series_match_expr(coord_scope, (), include_predicates=False)
        series_expr = coord_expr | pl.col("series_id").is_in(list(referenced_ids)) if referenced_ids else coord_expr
        series_df = frames.series_df.filter(series_expr)

        loc_clauses: list[pl.Expr] = []
        if not is_empty:
            c_clauses: list[pl.Expr] = []
            if prov_set:
                c_clauses.append(pl.col("provider_id").is_in(list(prov_set)))
            if stat_set:
                c_clauses.append(pl.col("station_id").is_in(list(stat_set)))
            coord_loc = pl.all_horizontal(c_clauses) if c_clauses else pl.lit(True)
            if not series_df.is_empty():
                ref_stations = series_df.select("provider_id", "station_id").unique()
                ref_loc_df = frames.locations_df.join(ref_stations, on=["provider_id", "station_id"], how="semi")
                coord_loc_df = frames.locations_df.filter(coord_loc)
                locations_df = pl.concat([coord_loc_df, ref_loc_df]).unique(
                    subset=["provider_id", "station_id"], keep="first", maintain_order=True
                )
            else:
                locations_df = frames.locations_df.filter(coord_loc)
        else:
            ref_stations = series_df.select("provider_id", "station_id").unique()
            locations_df = (
                frames.locations_df.join(ref_stations, on=["provider_id", "station_id"], how="semi")
                if not ref_stations.is_empty()
                else _empty_locations_df()
            )
            _ = loc_clauses

        kept_provs = set(series_df["provider_id"].unique().to_list()) | prov_set | inv_prov_set
        kept_hashes = {k: v for k, v in selection.catalogue_provenance_sha256.items() if k in kept_provs}
        used_fids = set(series_df["facts_ids"].explode().drop_nulls().to_list()) if not series_df.is_empty() else set()
        kept_facts_by_id = {k: v for k, v in frames.facts_by_id.items() if k in used_fids}
        kept_facts_df = (
            frames.facts_df.filter(pl.col("facts_id").is_in(list(used_fids))) if used_fids else _empty_facts_df()
        )

        return _Selection(
            scope=scope,
            known_series=_LAZY,
            inventories=_LAZY if inv_override is None else inv_override,
            issues=selection.issues,
            locations=_LAZY,
            catalogue_provenance_sha256=kept_hashes,
            series_annotations=selection.series_annotations,
            _frames=_SelectionFrames(
                series_df=series_df,
                inventories_df=inv_df,
                locations_df=locations_df,
                facts_df=kept_facts_df,
                facts_by_id=MappingProxyType(kept_facts_by_id),
            ),
        )

    def overlaps(snapshot: InventorySnapshot) -> bool:
        if is_empty:
            return False
        snap_scope = snapshot.scope
        return (
            (not prov_set or not snap_scope.provider_ids or not prov_set.isdisjoint(snap_scope.provider_ids))
            and (not stat_set or not snap_scope.station_ids or not stat_set.isdisjoint(snap_scope.station_ids))
            and (not prod_set or not snap_scope.product_ids or not prod_set.isdisjoint(snap_scope.product_ids))
        )

    inventories = tuple(item for item in selection.inventories if overlaps(item))
    referenced_ids = {member for inventory in inventories for member in inventory.members}
    coordinate_scope = scope.model_copy(
        update={"predicates": (), "restriction": RestrictionKind.ALL, "variants": (), "series_ids": ()}
    )
    definitions = tuple(
        item for item in selection.known_series if item.series_id in referenced_ids or coordinate_scope.matches(item)
    )
    referenced_stations = {(item.provider_id, item.station_id) for item in definitions}
    locations = tuple(
        item
        for item in selection.locations
        if (item.provider_id, item.station_id) in referenced_stations
        or (
            not is_empty
            and (not prov_set or item.provider_id in prov_set)
            and (not stat_set or item.station_id in stat_set)
        )
    )
    providers = {item.provider_id for item in definitions} | prov_set
    providers.update(provider for inventory in inventories for provider in inventory.scope.provider_ids)
    kept_hashes = {k: v for k, v in selection.catalogue_provenance_sha256.items() if k in providers}
    return _Selection(
        scope=scope,
        known_series=definitions,
        inventories=inventories,
        issues=selection.issues,
        locations=locations,
        catalogue_provenance_sha256=kept_hashes,
        series_annotations=selection.series_annotations,
    )


def _has_admitted_series(selection: _Selection) -> bool:
    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "known_series"):
        if not frames.has_materialized_series and frames._provider_chunks is not None:
            admitted_ids = _admitted_fact_ids_from_map(frames.facts_by_id, selection.scope)
            if not admitted_ids:
                return False
            coord_scope = selection.scope.model_copy(update={"predicates": ()})
            for chunk in frames._provider_chunks:
                matched = _filter_compact_by_scope(
                    chunk.compact_df, chunk.templates_df, coord_scope, admitted_ids, include_predicates=False
                )
                if matched.is_empty():
                    continue
                tmpl = chunk.templates_df.filter(_facts_ids_match_mask(chunk.templates_df["facts_ids"], admitted_ids))
                if tmpl.is_empty():
                    continue
                if not matched.filter(pl.col("_tidx").is_in(tmpl["_tidx"].to_list())).is_empty():
                    return True
            return False
        return not _filter_admitted_series_df(frames.series_df, selection.scope, frames.facts_by_id).is_empty()
    scope = selection.scope
    for item in selection.known_series:
        if scope.matches(item):
            for facts in item.facts:
                if scope.matches_facts(facts) and admission(facts).status == "supported":
                    return True
    return False


def _with_selection_diagnostics(selection: _Selection, on_issue: OnIssue) -> _Selection:
    # These findings describe the current view, not an earlier, broader selection.
    issues = [
        item for item in selection.issues if item.code not in ("selection.no_match", "selection.unresolved_inventory")
    ]
    reason = None
    if not _has_admitted_series(selection):
        complete = selection.scope.state is ScopeState.EMPTY or _complete_inventory(selection)
        reason = _EmptyReason(
            "no_match" if complete else "unresolved_inventory",
            selection.scope.provider_ids,
            selection.scope.station_ids,
            selection.scope.product_ids,
            physical_filters=tuple(f"{item.field}={item.value!r}" for item in selection.scope.predicates),
        )
    if selection.scope.restriction is RestrictionKind.EXPLICIT:
        members: list[tuple[str | None, str | None, SeriesScope]] = [
            (kind, value, selection.scope.model_copy(update={field_name: (value,)}))
            for kind, field_name in (("variant", "variants"), ("series_id", "series_ids"))
            for value in getattr(selection.scope, field_name)
        ]
        if selection.scope.state is ScopeState.EMPTY:
            members = [(None, None, selection.scope)]
        frames = selection._frames
        use_frames = frames is not None and _is_lazy_field(selection, "known_series")
        use_chunks = (
            use_frames
            and frames is not None
            and not frames.has_materialized_series
            and frames._provider_chunks is not None
        )
        matching_fids = (
            _matching_fact_ids_from_map(frames.facts_by_id, selection.scope)
            if use_frames and frames is not None
            else set()
        )
        for kind, value, member_scope in members:
            if use_chunks and frames is not None and frames._provider_chunks is not None:
                has_match = any(
                    not _filter_compact_by_scope(
                        chunk.compact_df, chunk.templates_df, member_scope, matching_fids
                    ).is_empty()
                    for chunk in frames._provider_chunks
                )
            elif use_frames and frames is not None:
                has_match = not frames.series_df.filter(_series_match_expr(member_scope, matching_fids)).is_empty()
            else:
                has_match = any(member_scope.matches(item) for item in selection.known_series)
            if has_match:
                continue
            complete = member_scope.state is ScopeState.EMPTY or _complete_inventory(
                selection._shallow_replace(scope=member_scope)
            )
            details: dict[str, object] = {"scope": member_scope.model_dump(mode="json")}
            if kind is not None:
                details["requested_selector"] = {"kind": kind, "value": value}
            issues.append(
                Issue(
                    severity="warning",
                    code="selection.no_match" if complete else "selection.unresolved_inventory",
                    message=(
                        f"No source series matches the explicit restriction {value!r}."
                        if complete
                        else f"The acquired inventory cannot settle the explicit source restriction {value!r}."
                    ),
                    details=details,
                )
            )
    result = selection._shallow_replace(issues=tuple(issues), empty_reason=reason)
    if result.series_annotations is not None:
        from rivretrieve._internal.source_annotations import AnnotationBundle

        bundle = result.series_annotations
        if isinstance(bundle, AnnotationBundle) and bundle.series_tables:
            frames = result._frames
            if frames is not None and _is_lazy_field(result, "known_series"):
                m_fids = _matching_fact_ids_from_map(frames.facts_by_id, result.scope)
                if not frames.has_materialized_series and frames._provider_chunks is not None:
                    allowed_series_ids: set[str] = set()
                    for chunk in frames._provider_chunks:
                        matched = _filter_compact_by_scope(chunk.compact_df, chunk.templates_df, result.scope, m_fids)
                        if not matched.is_empty():
                            allowed_series_ids.update(matched["series_id"].to_list())
                else:
                    allowed_series_ids = set(
                        frames.series_df.filter(_series_match_expr(result.scope, m_fids))["series_id"].to_list()
                    )
            else:
                allowed_series_ids = {item.series_id for item in result.known_series if result.scope.matches(item)}
            narrowed = bundle.narrow(old_to_new={}, allowed_series_facts=set(), allowed_series_ids=allowed_series_ids)
            result = result._shallow_replace(series_annotations=None if narrowed.is_empty else narrowed)
    apply_on_issue(result.issues, on_issue)
    return result


def _complete_inventory(selection: _Selection) -> bool:
    """A complete acquired scope can settle its own scope or an explicit narrower predicate."""
    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "inventories"):
        if not frames.has_materialized_inventories and frames._provider_chunks is not None:
            return False
        complete_df = frames.inventories_df.filter(
            (pl.col("completeness") == "complete") & (pl.col("scope_restriction") == "all")
        )
        if complete_df.is_empty():
            return False
        inventories = _inventories_df_to_tuple(complete_df)
    else:
        inventories = selection.inventories
    requested = selection.scope
    for inventory in inventories:
        if inventory.completeness is not InventoryCompleteness.COMPLETE:
            continue
        acquired = inventory.scope
        if acquired.restriction is not RestrictionKind.ALL:
            continue
        covers_coordinates = all(
            not getattr(acquired, name)
            or (bool(getattr(requested, name)) and set(getattr(requested, name)).issubset(getattr(acquired, name)))
            for name in ("provider_ids", "station_ids", "product_ids")
        )
        if covers_coordinates and set(acquired.predicates).issubset(requested.predicates):
            return True
    return False


def _inventory_vintage(inventory: InventorySnapshot) -> str | None:
    if inventory.acquired_at is not None:
        return inventory.acquired_at.isoformat()
    if inventory.catalogue_check_date is not None:
        return inventory.catalogue_check_date.isoformat()
    return None


def _inventory_contains_facts(inventory: InventorySnapshot, series_id: str, facts_id: str) -> bool:
    if series_id not in inventory.members:
        return False
    if not inventory.member_facts:
        return True
    for member, f_ids in inventory.member_facts:
        if member == series_id:
            return facts_id in f_ids
    return True


_SCOPE_PROBE = SeriesScope(
    provider_ids=("__PROV__",),
    station_ids=("__STAT__",),
    product_ids=("__PROD__",),
).model_dump_json()
_SCOPE_P0, _SCOPE_R1 = _SCOPE_PROBE.split("__PROV__")
_SCOPE_P1, _SCOPE_R2 = _SCOPE_R1.split("__STAT__")
_SCOPE_P2, _SCOPE_P3 = _SCOPE_R2.split("__PROD__")
del _SCOPE_PROBE, _SCOPE_R1, _SCOPE_R2


_SERIES_SORT_KEY = attrgetter("provider_id", "station_id", "product_id", "series_id")
_FACTS_SORT_KEY = attrgetter("facts_id")


def _is_plain_json_ascii(value: str) -> bool:
    return _PLAIN_JSON_ASCII_FULLMATCH(value) is not None


def _fast_scope_json(scope_obj: SeriesScope) -> str:
    if (
        scope_obj.state is ScopeState.ACTIVE
        and scope_obj.restriction is RestrictionKind.ALL
        and not scope_obj.predicates
        and not scope_obj.variants
        and not scope_obj.series_ids
        and len(scope_obj.provider_ids) == 1
        and len(scope_obj.station_ids) == 1
        and len(scope_obj.product_ids) == 1
    ):
        prov = scope_obj.provider_ids[0]
        stat = scope_obj.station_ids[0]
        prod = scope_obj.product_ids[0]
        if _is_plain_json_ascii(prov) and _is_plain_json_ascii(stat) and _is_plain_json_ascii(prod):
            return f"{_SCOPE_P0}{prov}{_SCOPE_P1}{stat}{_SCOPE_P2}{prod}{_SCOPE_P3}"
    return scope_obj.model_dump_json()


def _facts_summary_frame(unique_facts: Sequence[PhysicalFacts]) -> pl.DataFrame:
    """Build compact K-row Polars table of derived physical attributes and admission."""

    def _list_col(name: str, values: list[list[str]]) -> pl.Series:
        return pl.Series(name, values, dtype=pl.List(pl.String))

    decisions = [admission(f) for f in unique_facts]
    cols: list[pl.Series] = [
        pl.Series("facts_id", [f.facts_id for f in unique_facts], dtype=pl.String),
        pl.Series("admission", [d.status for d in decisions], dtype=pl.String),
        pl.Series("admission_reason", [d.reason for d in decisions], dtype=pl.String),
        pl.Series("source_unit", [f.source_unit.value for f in unique_facts], dtype=pl.String),
        pl.Series("source_unit_state", [f.source_unit.state.value for f in unique_facts], dtype=pl.String),
        _list_col("source_unit_evidence", [list(f.source_unit.evidence) for f in unique_facts]),
        pl.Series("normalized_unit", [f.normalized_unit for f in unique_facts], dtype=pl.String),
        pl.Series("unit", [d.target_unit for d in decisions], dtype=pl.String),
    ]
    for field_name in _PHYSICAL_FIELDS:
        objs = [getattr(f, field_name) for f in unique_facts]
        cols.append(pl.Series(field_name, [o.value for o in objs], dtype=pl.String))
        cols.append(pl.Series(f"{field_name}_state", [o.state.value for o in objs], dtype=pl.String))
        cols.append(_list_col(f"{field_name}_evidence", [list(o.evidence) for o in objs]))
    return pl.DataFrame(cols)


def _chunked_series_frame(frames: _SelectionFrames, scope: SeriesScope) -> pl.DataFrame:
    """Build _SERIES_FRAME_SCHEMA from _provider_chunks using shared zero-copy chunks."""
    chunks = frames._provider_chunks
    if scope.state is ScopeState.EMPTY or not chunks:
        return pl.DataFrame(schema=_SERIES_FRAME_SCHEMA)

    matching_fids = _matching_fact_ids_from_map(frames.facts_by_id, scope)
    prov_filter = set(scope.provider_ids)
    out_chunks: list[pl.DataFrame] = []
    sha256 = hashlib.sha256
    req_variants = list(scope.variants)
    req_series_ids = list(scope.series_ids)

    for chunk in chunks:
        if prov_filter and chunk.provider_id not in prov_filter:
            continue
        if chunk.compact_df.is_empty():
            continue
        matched_cdf = _filter_compact_by_scope(chunk.compact_df, chunk.templates_df, scope, matching_fids)
        if matched_cdf.is_empty():
            continue

        t_idx = matched_cdf["_tidx"]
        f_col = chunk.templates_df["facts_ids"].gather(t_idx)
        if (f_col.list.len() == 1).all():
            base_df = matched_cdf
            row_fids = f_col.list.first()
        else:
            base_df = matched_cdf.with_columns(f_col.alias("facts_id")).explode("facts_id")
            row_fids = base_df["facts_id"]
        if scope.predicates:
            fmask = row_fids.is_in(list(matching_fids))
            if not fmask.all():
                base_df = base_df.filter(fmask)
                row_fids = row_fids.filter(fmask)
        if base_df.is_empty():
            continue
        if base_df.height > 1 and base_df.height != matched_cdf.height:
            order = pl.struct(
                [
                    base_df["station_id"],
                    base_df["product_id"],
                    base_df["series_id"],
                    row_fids.alias("facts_id"),
                ]
            ).arg_sort()
            base_df = base_df.select(pl.all().gather(order))
            row_fids = row_fids.gather(order)

        pid = chunk.provider_id
        # Determine unclaimed (station_id, product_id) pairs via claims anti-join.
        retained_prods = matched_cdf["product_id"].unique().to_list()
        claims_lf = chunk.store.scan_series_claims().filter(pl.col("product_id").is_in(retained_prods))
        retained_stats = matched_cdf["station_id"].unique()
        if retained_stats.len() <= 1024:
            claims_lf = claims_lf.filter(pl.col("station_id").is_in(retained_stats.to_list()))
        claims_lf = claims_lf.select("station_id", "product_id")
        has_claims = _collect_streaming(claims_lf.limit(1)).height > 0
        if has_claims:
            unclaimed_df = _collect_streaming(
                matched_cdf.select("station_id", "product_id")
                .unique()
                .lazy()
                .join(claims_lf, on=["station_id", "product_id"], how="anti")
            )
            all_claimed = unclaimed_df.is_empty()
            unclaimed_set: set[tuple[str, str]] | None = (
                None
                if all_claimed
                else set(
                    zip(
                        unclaimed_df["station_id"].to_list(),
                        unclaimed_df["product_id"].to_list(),
                        strict=True,
                    )
                )
            )
            del unclaimed_df
        else:
            all_claimed = False
            unclaimed_set = None

        # Compute full-cohort snapshot_ids BEFORE any explicit/predicate explosion.
        direct_run = (matched_cdf.height == chunk.compact_df.height) and (base_df is matched_cdf)
        snap_by_pair: dict[tuple[str, str], str] = {}
        flat_ids: list[str | None] = []
        if not all_claimed:
            cohort_src = (
                chunk.compact_df
                if matched_cdf.height == chunk.compact_df.height
                else chunk.compact_df.join(
                    matched_cdf.select("station_id", "product_id").unique(),
                    on=["station_id", "product_id"],
                    how="semi",
                )
            )
            prov_is_plain = _PLAIN_JSON_ASCII_FULLMATCH(pid) is not None
            prov_json = f'"{pid}"'
            st_c = cohort_src["station_id"].to_list()
            single_pr = cohort_src["product_id"].n_unique() == 1
            single_prod: str = cohort_src["product_id"][0] if single_pr else ""
            pr_c: list[str] | None = None if single_pr else cohort_src["product_id"].to_list()
            single_ck = cohort_src["last_catalogue_check"].n_unique() == 1
            single_vint: str | None = cohort_src["last_catalogue_check"][0].isoformat() if single_ck else None
            ck_c: list[date] | None = None if single_ck else cohort_src["last_catalogue_check"].to_list()
            sid_c = cohort_src["series_id"].to_list()
            c_len = cohort_src.height
            if direct_run:
                flat_ids = [None] * c_len
            date_iso_cache: dict[object, str] = {}
            idx_c = 0
            while idx_c < c_len:
                st_val = st_c[idx_c]
                pr_val = single_prod if pr_c is None else pr_c[idx_c]
                j_c = idx_c + 1
                while j_c < c_len and st_c[j_c] == st_val and (pr_c is None or pr_c[j_c] == pr_val):
                    j_c += 1
                if unclaimed_set is None or (st_val, pr_val) in unclaimed_set:
                    if single_vint is not None:
                        vint = single_vint
                    else:
                        assert ck_c is not None
                        ck_val = ck_c[idx_c]
                        vint_cached = date_iso_cache.get(ck_val)
                        if vint_cached is None:
                            vint_cached = ck_val.isoformat()
                            date_iso_cache[ck_val] = vint_cached
                        vint = vint_cached
                    mems: list[str] = []
                    for k_c in range(idx_c, j_c):
                        if not mems or mems[-1] != sid_c[k_c]:
                            mems.append(sid_c[k_c])
                    if (
                        prov_is_plain
                        and _PLAIN_JSON_ASCII_FULLMATCH(st_val) is not None
                        and _PLAIN_JSON_ASCII_FULLMATCH(pr_val) is not None
                        and _PLAIN_JSON_ASCII_FULLMATCH(vint) is not None
                        and all(_PLAIN_JSON_ASCII_FULLMATCH(m) is not None for m in mems)
                    ):
                        if len(mems) == 1:
                            payload = f'[{prov_json},"{st_val}","{pr_val}","{vint}","{mems[0]}"]'
                        else:
                            m_str = ",".join(f'"{m}"' for m in mems)
                            payload = f'[{prov_json},"{st_val}","{pr_val}","{vint}",{m_str}]'
                        snap_hash = sha256(payload.encode("ascii")).hexdigest()
                    else:
                        snap_hash = stable_id(pid, st_val, pr_val, vint, *mems)
                    if direct_run:
                        for k_c in range(idx_c, j_c):
                            flat_ids[k_c] = snap_hash
                    else:
                        snap_by_pair[(st_val, pr_val)] = snap_hash
                idx_c = j_c
            del st_c, pr_c, ck_c, sid_c, cohort_src

        t_idx = base_df["_tidx"]
        n = base_df.height
        tmpl_df = chunk.templates_df

        def _tcol(
            src_col: str,
            dtype: PolarsDataType,
            out_name: str,
            _n: int = n,
            _tmpl: pl.DataFrame = tmpl_df,
            _tidx: pl.Series = t_idx,
        ) -> pl.Series:
            s_src = _tmpl[src_col]
            if s_src.n_unique() == 1:
                return _repeat_shared(s_src[0], _n, dtype, out_name)
            return s_src.gather(_tidx).alias(out_name)

        used_fids = row_fids.unique(maintain_order=True).to_list()
        uf = [chunk.facts_by_id[fid] for fid in used_fids]
        decisions = [admission(f) for f in uf]
        single_fid = len(used_fids) == 1
        f_idx = (
            None
            if single_fid
            else row_fids.replace_strict({fid: i for i, fid in enumerate(used_fids)}, return_dtype=pl.UInt32)
        )

        def _fcol(
            vals: list[Any],
            dtype: PolarsDataType,
            out_name: str,
            _n: int = n,
            _single: bool = single_fid,
            _fidx: pl.Series | None = f_idx,
        ) -> pl.Series:
            if _single or all(v == vals[0] for v in vals):
                return _repeat_shared(vals[0], _n, dtype, out_name)
            assert _fidx is not None
            return pl.Series(out_name, vals, dtype=dtype).gather(_fidx)

        if all_claimed:
            inv_ids_s = _repeat_shared([], n, pl.List(pl.String), "inventory_ids")
            inv_scope_s = _repeat_shared([], n, pl.List(pl.String), "inventory_scope")
            inv_vint_s = _repeat_shared([], n, pl.List(pl.String), "inventory_vintage")
            inv_stat_s = _repeat_shared([], n, pl.List(pl.String), "inventory_status")
        else:
            if not direct_run:
                flat_ids = [
                    snap_by_pair.get((st, pr))
                    for st, pr in zip(base_df["station_id"].to_list(), base_df["product_id"].to_list(), strict=True)
                ]
            del snap_by_pair
            n_unclaimed = n if unclaimed_set is None else sum(1 for x in flat_ids if x is not None)
            if n_unclaimed == 0:
                del flat_ids
                inv_ids_s = _repeat_shared([], n, pl.List(pl.String), "inventory_ids")
                inv_scope_s = _repeat_shared([], n, pl.List(pl.String), "inventory_scope")
                inv_vint_s = _repeat_shared([], n, pl.List(pl.String), "inventory_vintage")
                inv_stat_s = _repeat_shared([], n, pl.List(pl.String), "inventory_status")
            elif n_unclaimed < n and n_unclaimed <= n // 2:
                empty_item: list[str] = []
                incomp_item: list[str] = ["incomplete"]
                ids_lists: list[list[str]] = [empty_item] * n
                scope_lists: list[list[str]] = [empty_item] * n
                vint_lists: list[list[str]] = [empty_item] * n
                stat_lists: list[list[str]] = [empty_item] * n
                uc_idx = [i for i, fid in enumerate(flat_ids) if fid is not None]
                uc_df = base_df[uc_idx]
                p0_p = f"{_SCOPE_P0}{pid}{_SCOPE_P1}"
                prov_plain = _PLAIN_JSON_ASCII_FULLMATCH(pid) is not None
                uc_date_cache: dict[object, str] = {}
                for pos, st, pr, ck in zip(
                    uc_idx,
                    uc_df["station_id"].to_list(),
                    uc_df["product_id"].to_list(),
                    uc_df["last_catalogue_check"].to_list(),
                    strict=True,
                ):
                    fid = flat_ids[pos]
                    assert fid is not None
                    ids_lists[pos] = [fid]
                    if (
                        prov_plain
                        and _PLAIN_JSON_ASCII_FULLMATCH(st) is not None
                        and _PLAIN_JSON_ASCII_FULLMATCH(pr) is not None
                    ):
                        sc_str = f"{p0_p}{st}{_SCOPE_P2}{pr}{_SCOPE_P3}"
                    else:
                        sc_str = _fast_scope_json(
                            SeriesScope(provider_ids=(pid,), station_ids=(st,), product_ids=(pr,))
                        )
                    scope_lists[pos] = [sc_str]
                    v_str = uc_date_cache.get(ck)
                    if v_str is None:
                        v_str = ck.isoformat()
                        uc_date_cache[ck] = v_str
                    vint_lists[pos] = [v_str]
                    stat_lists[pos] = incomp_item
                inv_ids_s = pl.Series("inventory_ids", ids_lists, dtype=pl.List(pl.String))
                inv_scope_s = pl.Series("inventory_scope", scope_lists, dtype=pl.List(pl.String))
                inv_vint_s = pl.Series("inventory_vintage", vint_lists, dtype=pl.List(pl.String))
                inv_stat_s = pl.Series("inventory_status", stat_lists, dtype=pl.List(pl.String))
                del ids_lists, scope_lists, vint_lists, stat_lists, uc_idx, uc_df, flat_ids
            elif n_unclaimed == n:
                inv_ids_s = (
                    pl.Series("inventory_ids", flat_ids, dtype=pl.String).reshape((-1, 1)).cast(pl.List(pl.String))
                )
                del flat_ids
                plain_regex = r"^[A-Za-z0-9._:/-]+$"
                if _PLAIN_JSON_ASCII_FULLMATCH(pid) is not None and bool(
                    base_df.select(
                        (
                            pl.col("station_id").str.contains(plain_regex)
                            & pl.col("product_id").str.contains(plain_regex)
                        ).all()
                    ).item()
                ):
                    p0_p = f"{_SCOPE_P0}{pid}{_SCOPE_P1}"
                    inv_scope_s = (
                        base_df.select(
                            pl.concat_str(
                                [
                                    pl.lit(p0_p),
                                    pl.col("station_id"),
                                    pl.lit(_SCOPE_P2),
                                    pl.col("product_id"),
                                    pl.lit(_SCOPE_P3),
                                ]
                            ).alias("inventory_scope")
                        )["inventory_scope"]
                        .reshape((-1, 1))
                        .cast(pl.List(pl.String))
                    )
                else:
                    inv_scope_s = (
                        pl.Series(
                            "inventory_scope",
                            [
                                _fast_scope_json(SeriesScope(provider_ids=(pid,), station_ids=(st,), product_ids=(pr,)))
                                for st, pr in zip(
                                    base_df["station_id"].to_list(), base_df["product_id"].to_list(), strict=True
                                )
                            ],
                            dtype=pl.String,
                        )
                        .reshape((-1, 1))
                        .cast(pl.List(pl.String))
                    )
                ck_unique = base_df["last_catalogue_check"].unique()
                if ck_unique.len() == 1:
                    inv_vint_s = _repeat_shared([ck_unique[0].isoformat()], n, pl.List(pl.String), "inventory_vintage")
                else:
                    inv_vint_s = (
                        base_df.select(
                            pl.col("last_catalogue_check").dt.to_string("%Y-%m-%d").alias("inventory_vintage")
                        )["inventory_vintage"]
                        .reshape((-1, 1))
                        .cast(pl.List(pl.String))
                    )
                inv_stat_s = _repeat_shared(["incomplete"], n, pl.List(pl.String), "inventory_status")
            else:
                plain_regex = r"^[A-Za-z0-9._:/-]+$"
                if _PLAIN_JSON_ASCII_FULLMATCH(pid) is not None and bool(
                    base_df.select(
                        (
                            pl.col("station_id").str.contains(plain_regex)
                            & pl.col("product_id").str.contains(plain_regex)
                        ).all()
                    ).item()
                ):
                    p0_p = f"{_SCOPE_P0}{pid}{_SCOPE_P1}"
                    scope_scalar_expr = pl.concat_str(
                        [pl.lit(p0_p), pl.col("station_id"), pl.lit(_SCOPE_P2), pl.col("product_id"), pl.lit(_SCOPE_P3)]
                    )
                else:
                    scope_scalar_expr = pl.Series(
                        "_sc",
                        [
                            _fast_scope_json(SeriesScope(provider_ids=(pid,), station_ids=(st,), product_ids=(pr,)))
                            for st, pr in zip(
                                base_df["station_id"].to_list(), base_df["product_id"].to_list(), strict=True
                            )
                        ],
                        dtype=pl.String,
                    )
                inv_frame = base_df.with_columns(pl.Series("_x", flat_ids, dtype=pl.String)).select(
                    pl.when(pl.col("_x").is_not_null())
                    .then(pl.concat_list("_x"))
                    .otherwise(pl.lit([], dtype=pl.List(pl.String)))
                    .alias("inventory_ids"),
                    pl.when(pl.col("_x").is_not_null())
                    .then(pl.concat_list(scope_scalar_expr))
                    .otherwise(pl.lit([], dtype=pl.List(pl.String)))
                    .alias("inventory_scope"),
                    pl.when(pl.col("_x").is_not_null())
                    .then(pl.concat_list(pl.col("last_catalogue_check").dt.to_string("%Y-%m-%d")))
                    .otherwise(pl.lit([], dtype=pl.List(pl.String)))
                    .alias("inventory_vintage"),
                    pl.when(pl.col("_x").is_not_null())
                    .then(pl.lit(["incomplete"], dtype=pl.List(pl.String)))
                    .otherwise(pl.lit([], dtype=pl.List(pl.String)))
                    .alias("inventory_status"),
                )
                inv_ids_s = inv_frame["inventory_ids"]
                inv_scope_s = inv_frame["inventory_scope"]
                inv_vint_s = inv_frame["inventory_vintage"]
                inv_stat_s = inv_frame["inventory_status"]
                del inv_frame, flat_ids

        empty_l = _repeat_shared([], n, pl.List(pl.String))
        col_dict: dict[str, pl.Series] = {
            "provider_id": base_df["provider_id"],
            "station_id": base_df["station_id"],
            "product_id": base_df["product_id"],
            "series_id": base_df["series_id"],
            "facts_id": _repeat_shared(used_fids[0], n, pl.String, "facts_id")
            if single_fid
            else row_fids.alias("facts_id"),
            "identity_namespace": _tcol("identity_namespace", pl.String, "identity_namespace"),
            "published_id": _tcol("identity_published_id", pl.String, "published_id"),
            "description": _tcol("identity_description", pl.String, "description"),
            "identity_origin": _tcol("identity_origin", pl.String, "identity_origin"),
            "variant": _tcol("variant", pl.String, "variant"),
            "requested_variants": _repeat_shared(req_variants, n, pl.List(pl.String), "requested_variants"),
            "requested_series_ids": _repeat_shared(req_series_ids, n, pl.List(pl.String), "requested_series_ids"),
            "requested_selector_kind": _repeat_shared(None, n, pl.String, "requested_selector_kind"),
            "requested_selector_value": _repeat_shared(None, n, pl.String, "requested_selector_value"),
            "physical_match": _repeat_shared("matched", n, pl.String, "physical_match"),
            "admission": _fcol([d.status for d in decisions], pl.String, "admission"),
            "admission_reason": _fcol([d.reason for d in decisions], pl.String, "admission_reason"),
            "source_unit": _fcol([f.source_unit.value for f in uf], pl.String, "source_unit"),
            "source_unit_state": _fcol([f.source_unit.state.value for f in uf], pl.String, "source_unit_state"),
            "source_unit_evidence": _fcol(
                [list(f.source_unit.evidence) for f in uf], pl.List(pl.String), "source_unit_evidence"
            ),
            "normalized_unit": _fcol([f.normalized_unit for f in uf], pl.String, "normalized_unit"),
            "identity_evidence": _tcol("identity_evidence", pl.List(pl.String), "identity_evidence"),
            "unit": _fcol([d.target_unit for d in decisions], pl.String, "unit"),
        }
        field_objs = {fn: [getattr(f, fn) for f in uf] for fn in _PHYSICAL_FIELDS}
        for fn in _PHYSICAL_FIELDS:
            col_dict[fn] = _fcol([o.value for o in field_objs[fn]], pl.String, fn)
        for fn in _PHYSICAL_FIELDS:
            col_dict[f"{fn}_state"] = _fcol([o.state.value for o in field_objs[fn]], pl.String, f"{fn}_state")
        for fn in _PHYSICAL_FIELDS:
            col_dict[f"{fn}_evidence"] = _fcol(
                [list(o.evidence) for o in field_objs[fn]], pl.List(pl.String), f"{fn}_evidence"
            )
        col_dict.update(
            {
                "inventory_ids": inv_ids_s,
                "inventory_scope": inv_scope_s,
                "inventory_windows": empty_l.alias("inventory_windows"),
                "outcome_windows": empty_l.alias("outcome_windows"),
                "inventory_vintage": inv_vint_s,
                "inventory_status": inv_stat_s,
                "outcomes": empty_l.alias("outcomes"),
                "outcome_reasons": empty_l.alias("outcome_reasons"),
            }
        )
        out_chunks.append(pl.DataFrame(col_dict))

    return pl.concat(out_chunks, rechunk=False) if out_chunks else pl.DataFrame(schema=_SERIES_FRAME_SCHEMA)


def _frames_series_frame(frames: _SelectionFrames, scope: SeriesScope) -> pl.DataFrame:
    """Build the exact _SERIES_FRAME_SCHEMA table directly in Polars without object construction."""
    if (
        not frames.has_materialized_series
        and not frames.has_materialized_inventories
        and frames._provider_chunks is not None
    ):
        return _chunked_series_frame(frames, scope)
    if scope.state is ScopeState.EMPTY or frames.series_df.is_empty():
        return pl.DataFrame(schema=_SERIES_FRAME_SCHEMA)
    matching_fids = _matching_fact_ids_from_map(frames.facts_by_id, scope)
    matched = frames.series_df.filter(_series_match_expr(scope, matching_fids))
    if matched.is_empty():
        return pl.DataFrame(schema=_SERIES_FRAME_SCHEMA)

    exploded = matched.explode("facts_ids").rename({"facts_ids": "facts_id"})
    if scope.predicates:
        exploded = exploded.filter(pl.col("facts_id").is_in(list(matching_fids)))
    if exploded.is_empty():
        return pl.DataFrame(schema=_SERIES_FRAME_SCHEMA)

    exploded = exploded.rename({"identity_published_id": "published_id", "identity_description": "description"})
    if exploded.height > 1:
        exploded = exploded.select(
            pl.all().gather(pl.struct(["provider_id", "station_id", "product_id", "series_id", "facts_id"]).arg_sort())
        )
    used_fids = exploded["facts_id"].unique().to_list()
    facts_table = _facts_summary_frame([frames.facts_by_id[fid] for fid in used_fids])
    joined = exploded.join(facts_table, on="facts_id", how="left", maintain_order="left")

    inv_df = frames.inventories_df.filter(pl.col("members").list.len() > 0)
    if not inv_df.is_empty():
        simple_mask_expr = (
            (pl.col("scope_state") == "active")
            & (pl.col("scope_restriction") == "all")
            & (pl.col("scope_predicates_json") == "[]")
            & (pl.col("scope_provider_ids").list.len() == 1)
            & (pl.col("scope_station_ids").list.len() == 1)
            & (pl.col("scope_product_ids").list.len() == 1)
            & (pl.col("scope_variants").list.len() == 0)
            & (pl.col("scope_series_ids").list.len() == 0)
        )
        plain_regex = r"^[A-Za-z0-9._:/-]+$"
        inv_with_meta = inv_df.with_columns(
            pl.when(
                simple_mask_expr
                & pl.col("scope_provider_ids").list.first().str.contains(plain_regex)
                & pl.col("scope_station_ids").list.first().str.contains(plain_regex)
                & pl.col("scope_product_ids").list.first().str.contains(plain_regex)
            )
            .then(
                pl.concat_str(
                    [
                        pl.lit(_SCOPE_P0),
                        pl.col("scope_provider_ids").list.first(),
                        pl.lit(_SCOPE_P1),
                        pl.col("scope_station_ids").list.first(),
                        pl.lit(_SCOPE_P2),
                        pl.col("scope_product_ids").list.first(),
                        pl.lit(_SCOPE_P3),
                    ]
                )
            )
            .otherwise(None)
            .alias("_fast_scope"),
            pl.coalesce([pl.col("acquired_at"), pl.col("catalogue_check_date").dt.to_string("%Y-%m-%d")]).alias(
                "_vintage"
            ),
        )
        if inv_with_meta["_fast_scope"].null_count() > 0:
            slow_indices = [idx for idx, val in enumerate(inv_with_meta["_fast_scope"].to_list()) if val is None]
            slow_snaps = _inventories_df_to_tuple(inv_df[slow_indices])
            slow_jsons = [_fast_scope_json(item.scope) for item in slow_snaps]
            full_scopes = inv_with_meta["_fast_scope"].to_list()
            for idx, s_json in zip(slow_indices, slow_jsons, strict=True):
                full_scopes[idx] = s_json
            inv_with_meta = inv_with_meta.with_columns(pl.Series("_fast_scope", full_scopes, dtype=pl.String))

        inv_agg = (
            inv_with_meta.explode("members")
            .rename({"members": "series_id"})
            .group_by("series_id", maintain_order=True)
            .agg(
                pl.col("snapshot_id").alias("inventory_ids"),
                pl.col("_fast_scope").alias("inventory_scope"),
                pl.col("window_json").drop_nulls().alias("inventory_windows"),
                pl.col("_vintage").drop_nulls().alias("inventory_vintage"),
                pl.col("completeness").unique().sort().alias("inventory_status"),
            )
        )
        joined = joined.join(inv_agg, on="series_id", how="left", maintain_order="left")
    else:
        empty_lists = pl.repeat([], joined.height, dtype=pl.List(pl.String), eager=True)
        joined = joined.with_columns(
            empty_lists.alias("inventory_ids"),
            empty_lists.alias("inventory_scope"),
            empty_lists.alias("inventory_windows"),
            empty_lists.alias("inventory_vintage"),
            empty_lists.alias("inventory_status"),
        )

    n_rows = joined.height
    empty_str = pl.repeat(None, n_rows, dtype=pl.String, eager=True)
    empty_list = pl.repeat([], n_rows, dtype=pl.List(pl.String), eager=True)
    joined = joined.with_columns(
        pl.col("inventory_ids").fill_null([]),
        pl.col("inventory_scope").fill_null([]),
        pl.col("inventory_windows").fill_null([]),
        pl.col("inventory_vintage").fill_null([]),
        pl.col("inventory_status").fill_null([]),
        pl.repeat(list(scope.variants), n_rows, dtype=pl.List(pl.String), eager=True).alias("requested_variants"),
        pl.repeat(list(scope.series_ids), n_rows, dtype=pl.List(pl.String), eager=True).alias("requested_series_ids"),
        empty_str.alias("requested_selector_kind"),
        empty_str.alias("requested_selector_value"),
        pl.repeat("matched", n_rows, dtype=pl.String, eager=True).alias("physical_match"),
        empty_list.alias("outcome_windows"),
        empty_list.alias("outcomes"),
        empty_list.alias("outcome_reasons"),
    )
    return joined.select(list(_SERIES_FRAME_SCHEMA))


def _series_frame(
    definitions: tuple[SourceSeries, ...],
    scope: SeriesScope,
    inventories: tuple[InventorySnapshot, ...] = (),
    outcomes: tuple[RetrievalOutcome, ...] = (),
    *,
    provider_id: str | None = None,
) -> pl.DataFrame:
    schema = _SERIES_FRAME_SCHEMA
    inventory_by_series: dict[str, list[InventorySnapshot]] = {}
    for inventory in inventories:
        for member in inventory.members:
            inventory_by_series.setdefault(member, []).append(inventory)

    if not outcomes:
        if not definitions or scope.state is ScopeState.EMPTY:
            return pl.DataFrame(schema=schema)

        unrestricted_scope = (
            scope.state is ScopeState.ACTIVE
            and not scope.provider_ids
            and not scope.station_ids
            and not scope.product_ids
            and scope.restriction is RestrictionKind.ALL
            and not scope.predicates
        )

        # Deduplicate shared PhysicalFacts and SourceIdentity instances to compact indices
        # and expand in native Polars via .gather() after scanning definitions.
        unique_facts: list[PhysicalFacts] = []
        facts_idx_cache: dict[int, tuple[PhysicalFacts, int, str]] = {}
        unique_idents: list[SourceIdentity] = []
        ident_idx_cache: dict[int, tuple[SourceIdentity, int]] = {}
        inv_meta_cache: dict[int, tuple[InventorySnapshot, str, str | None, str | None]] = {}

        c_prov: list[str] = []
        c_stat: list[str] = []
        c_prod: list[str] = []
        c_sid: list[str] = []
        c_var: list[str | None] = []
        c_ident_idx: list[int] = []
        c_fact_idx: list[int] = []

        inv_offsets: list[int] = [0]
        flat_inv_ids: list[str] = []
        flat_inv_scope: list[str] = []
        win_offsets: list[int] = [0]
        flat_inv_win: list[str] = []
        vint_offsets: list[int] = [0]
        flat_inv_vint: list[str] = []
        stat_offsets: list[int] = [0]
        flat_inv_stat: list[str] = []

        sorted_defs = sorted(definitions, key=_SERIES_SORT_KEY)
        for definition in sorted_defs:
            if unrestricted_scope:
                if not definition.facts:
                    continue
            elif not scope.matches(definition):
                continue
            series_inventory = inventory_by_series.get(definition.series_id)
            ident = definition.identity
            ident_key = id(ident)
            cached_ident = ident_idx_cache.get(ident_key)
            if cached_ident is None:
                ident_idx = len(unique_idents)
                unique_idents.append(ident)
                ident_idx_cache[ident_key] = (ident, ident_idx)
            else:
                ident_idx = cached_ident[1]

            def_facts = (
                definition.facts if len(definition.facts) == 1 else sorted(definition.facts, key=_FACTS_SORT_KEY)
            )
            for facts in def_facts:
                fid_key = id(facts)
                cached_fact = facts_idx_cache.get(fid_key)
                if cached_fact is None:
                    if unrestricted_scope or scope.matches_facts(facts):
                        f_idx = len(unique_facts)
                        unique_facts.append(facts)
                        fid_str = facts.facts_id
                        facts_idx_cache[fid_key] = (facts, f_idx, fid_str)
                    else:
                        facts_idx_cache[fid_key] = (facts, -1, "")
                        continue
                else:
                    f_idx = cached_fact[1]
                    if f_idx < 0:
                        continue
                    fid_str = cached_fact[2]

                c_prov.append(definition.provider_id)
                c_stat.append(definition.station_id)
                c_prod.append(definition.product_id)
                c_sid.append(definition.series_id)
                c_var.append(definition.variant)
                c_ident_idx.append(ident_idx)
                c_fact_idx.append(f_idx)

                if not series_inventory:
                    inv_offsets.append(len(flat_inv_ids))
                    win_offsets.append(len(flat_inv_win))
                    vint_offsets.append(len(flat_inv_vint))
                    stat_offsets.append(len(flat_inv_stat))
                elif len(series_inventory) == 1:
                    inv = series_inventory[0]
                    if not inv.member_facts or _inventory_contains_facts(inv, definition.series_id, fid_str):
                        inv_key = id(inv)
                        cached_inv = inv_meta_cache.get(inv_key)
                        if cached_inv is None:
                            s_json = _fast_scope_json(inv.scope)
                            w_json = inv.window.model_dump_json() if inv.window is not None else None
                            v_str = _inventory_vintage(inv)
                            inv_meta_cache[inv_key] = (inv, s_json, w_json, v_str)
                        else:
                            _, s_json, w_json, v_str = cached_inv
                        flat_inv_ids.append(inv.snapshot_id)
                        flat_inv_scope.append(s_json)
                        inv_offsets.append(len(flat_inv_ids))
                        if w_json is not None:
                            flat_inv_win.append(w_json)
                        win_offsets.append(len(flat_inv_win))
                        if v_str is not None:
                            flat_inv_vint.append(v_str)
                        vint_offsets.append(len(flat_inv_vint))
                        flat_inv_stat.append(inv.completeness.value)
                        stat_offsets.append(len(flat_inv_stat))
                    else:
                        inv_offsets.append(len(flat_inv_ids))
                        win_offsets.append(len(flat_inv_win))
                        vint_offsets.append(len(flat_inv_vint))
                        stat_offsets.append(len(flat_inv_stat))
                else:
                    matched_inv = [
                        item
                        for item in series_inventory
                        if not item.member_facts or _inventory_contains_facts(item, definition.series_id, fid_str)
                    ]
                    for item in matched_inv:
                        flat_inv_ids.append(item.snapshot_id)
                        flat_inv_scope.append(_fast_scope_json(item.scope))
                        if item.window is not None:
                            flat_inv_win.append(item.window.model_dump_json())
                        vint = _inventory_vintage(item)
                        if vint is not None:
                            flat_inv_vint.append(vint)
                    inv_offsets.append(len(flat_inv_ids))
                    win_offsets.append(len(flat_inv_win))
                    vint_offsets.append(len(flat_inv_vint))
                    if matched_inv:
                        flat_inv_stat.extend(sorted({item.completeness.value for item in matched_inv}))
                    stat_offsets.append(len(flat_inv_stat))

        n_rows = len(c_prov)
        if not n_rows:
            return pl.DataFrame(schema=schema)

        pa_str = pa.string()
        pa_i32 = pa.int32()
        pa_str_list = pa.list_(pa_str)

        def _list_series(name: str, values: list[list[str]]) -> pl.Series:
            return cast("pl.Series", pl.from_arrow(pa.array(values, type=pa_str_list))).rename(name)

        def _flat_list_series(name: str, offsets_arr: pa.Array, flat_values: list[str]) -> pl.Series:
            arr = pa.ListArray.from_arrays(offsets_arr, pa.array(flat_values, type=pa_str))
            return cast("pl.Series", pl.from_arrow(arr)).rename(name)

        empty_str_series = pl.repeat(None, n_rows, dtype=pl.String, eager=True)
        empty_list_series = pl.repeat([], n_rows, dtype=pl.List(pl.String), eager=True)

        fact_idx_s = pl.Series("_f_idx", c_fact_idx, dtype=pl.UInt32)
        expanded_facts = _facts_summary_frame(unique_facts).select(pl.all().gather(fact_idx_s))

        ident_df = pl.DataFrame(
            [
                pl.Series("identity_namespace", [i.namespace for i in unique_idents], dtype=pl.String),
                pl.Series("published_id", [i.published_id for i in unique_idents], dtype=pl.String),
                pl.Series("description", [i.description for i in unique_idents], dtype=pl.String),
                pl.Series("identity_origin", [i.origin for i in unique_idents], dtype=pl.String),
                _list_series("identity_evidence", [list(i.evidence) for i in unique_idents]),
            ]
        )
        ident_idx_s = pl.Series("_i_idx", c_ident_idx, dtype=pl.UInt32)
        expanded_idents = ident_df.select(pl.all().gather(ident_idx_s))

        inv_offsets_pa = pa.array(inv_offsets, type=pa_i32)
        columns_map: dict[str, pl.Series] = {
            "provider_id": pl.Series("provider_id", c_prov, dtype=pl.String),
            "station_id": pl.Series("station_id", c_stat, dtype=pl.String),
            "product_id": pl.Series("product_id", c_prod, dtype=pl.String),
            "series_id": pl.Series("series_id", c_sid, dtype=pl.String),
            "variant": pl.Series("variant", c_var, dtype=pl.String),
            "requested_variants": pl.repeat(list(scope.variants), n_rows, dtype=pl.List(pl.String), eager=True).alias(
                "requested_variants"
            ),
            "requested_series_ids": pl.repeat(
                list(scope.series_ids), n_rows, dtype=pl.List(pl.String), eager=True
            ).alias("requested_series_ids"),
            "requested_selector_kind": empty_str_series.alias("requested_selector_kind"),
            "requested_selector_value": empty_str_series.alias("requested_selector_value"),
            "physical_match": pl.repeat("matched", n_rows, dtype=pl.String, eager=True).alias("physical_match"),
            "inventory_ids": (
                _flat_list_series("inventory_ids", inv_offsets_pa, flat_inv_ids)
                if flat_inv_ids
                else empty_list_series.alias("inventory_ids")
            ),
            "inventory_scope": (
                _flat_list_series("inventory_scope", inv_offsets_pa, flat_inv_scope)
                if flat_inv_scope
                else empty_list_series.alias("inventory_scope")
            ),
            "inventory_windows": (
                _flat_list_series("inventory_windows", pa.array(win_offsets, type=pa_i32), flat_inv_win)
                if flat_inv_win
                else empty_list_series.alias("inventory_windows")
            ),
            "outcome_windows": empty_list_series.alias("outcome_windows"),
            "inventory_vintage": (
                _flat_list_series("inventory_vintage", pa.array(vint_offsets, type=pa_i32), flat_inv_vint)
                if flat_inv_vint
                else empty_list_series.alias("inventory_vintage")
            ),
            "inventory_status": (
                _flat_list_series("inventory_status", pa.array(stat_offsets, type=pa_i32), flat_inv_stat)
                if flat_inv_stat
                else empty_list_series.alias("inventory_status")
            ),
            "outcomes": empty_list_series.alias("outcomes"),
            "outcome_reasons": empty_list_series.alias("outcome_reasons"),
        }
        for col in expanded_facts.get_columns():
            columns_map[col.name] = col
        for col in expanded_idents.get_columns():
            columns_map[col.name] = col
        return pl.DataFrame([columns_map[col_name] for col_name in schema])

    outcomes_by_series: dict[str, list[RetrievalOutcome]] = {}
    for outcome in outcomes:
        if outcome.series_id is not None:
            outcomes_by_series.setdefault(outcome.series_id, []).append(outcome)
    identity_scope = scope.model_copy(update={"predicates": ()})

    def described_rows() -> Iterator[dict[str, object]]:
        for definition in sorted(
            definitions, key=lambda item: (item.provider_id, item.station_id, item.product_id, item.series_id)
        ):
            series_inventory = inventory_by_series.get(definition.series_id, ())
            series_outcomes = outcomes_by_series.get(definition.series_id, ())
            failures = tuple(
                item for item in series_outcomes if item.status.value in ("failed", "unsupported", "unresolved")
            )
            if not scope.matches(definition) and not (failures and identity_scope.matches(definition)):
                continue
            for facts in sorted(definition.facts, key=lambda item: item.facts_id):
                matches = scope.matches_facts(facts)
                failed_facts = any(not outcome.facts_ids or facts.facts_id in outcome.facts_ids for outcome in failures)
                if not matches and not failed_facts:
                    continue
                decision = admission(facts)
                selected_outcomes = tuple(
                    item
                    for item in series_outcomes
                    if item.series_id == definition.series_id
                    and (not item.facts_ids or facts.facts_id in item.facts_ids)
                )
                matched_inv = [
                    item
                    for item in series_inventory
                    if _inventory_contains_facts(item, definition.series_id, facts.facts_id)
                ]
                row: dict[str, object] = {
                    "provider_id": definition.provider_id,
                    "station_id": definition.station_id,
                    "product_id": definition.product_id,
                    "series_id": definition.series_id,
                    "facts_id": facts.facts_id,
                    "identity_namespace": definition.identity.namespace,
                    "published_id": definition.identity.published_id,
                    "description": definition.identity.description,
                    "identity_origin": definition.identity.origin,
                    "variant": definition.variant,
                    "requested_variants": list(scope.variants),
                    "requested_series_ids": list(scope.series_ids),
                    "requested_selector_kind": None,
                    "requested_selector_value": None,
                    "physical_match": "matched"
                    if matches
                    else (
                        "unestablished"
                        if any(getattr(facts, predicate.field).value is None for predicate in scope.predicates)
                        else "not_matched"
                    ),
                    "admission": decision.status,
                    "admission_reason": decision.reason,
                    "source_unit": facts.source_unit.value,
                    "source_unit_state": facts.source_unit.state.value,
                    "source_unit_evidence": list(facts.source_unit.evidence),
                    "normalized_unit": facts.normalized_unit,
                    "identity_evidence": list(definition.identity.evidence),
                    "unit": decision.target_unit,
                    "inventory_ids": [item.snapshot_id for item in matched_inv],
                    "inventory_scope": [_fast_scope_json(item.scope) for item in matched_inv],
                    "inventory_windows": [
                        item.window.model_dump_json() for item in matched_inv if item.window is not None
                    ],
                    "outcome_windows": [item.window.model_dump_json() for item in selected_outcomes],
                    "inventory_vintage": [
                        vintage for item in matched_inv if (vintage := _inventory_vintage(item)) is not None
                    ],
                    "inventory_status": sorted({item.completeness.value for item in matched_inv}),
                    "outcomes": [item.status.value for item in selected_outcomes],
                    "outcome_reasons": [item.reason for item in selected_outcomes if item.reason is not None],
                }
                row.update({field_name: getattr(facts, field_name).value for field_name in _PHYSICAL_FIELDS})
                row.update(
                    {f"{field_name}_state": getattr(facts, field_name).state.value for field_name in _PHYSICAL_FIELDS}
                )
                row.update(
                    {
                        f"{field_name}_evidence": list(getattr(facts, field_name).evidence)
                        for field_name in _PHYSICAL_FIELDS
                    }
                )
                yield row

    def unresolved_rows() -> Iterator[dict[str, object]]:
        for outcome in sorted(outcomes, key=lambda item: (item.station_id, item.product_id)):
            if outcome.series_id is not None:
                continue
            if scope.provider_ids and provider_id is not None and provider_id not in scope.provider_ids:
                continue
            requested = outcome.requested_selector
            if requested is not None:
                member_scope = _intersect_scope(scope, _selection_scope(**{requested.kind: requested.value}))
                if member_scope.state is ScopeState.EMPTY:
                    continue
                if scope.series_ids:
                    identified = {item.series_id: item for item in definitions}
                    if all(identifier in identified for identifier in scope.series_ids) and not any(
                        member_scope.model_copy(update={"predicates": ()}).matches(identified[identifier])
                        for identifier in scope.series_ids
                    ):
                        continue
            if scope.station_ids and outcome.station_id not in scope.station_ids:
                continue
            if scope.product_ids and outcome.product_id not in scope.product_ids:
                continue
            if scope.state is ScopeState.EMPTY:
                continue
            row: dict[str, object] = dict.fromkeys(schema)
            row.update(
                {
                    "provider_id": provider_id or (scope.provider_ids[0] if len(scope.provider_ids) == 1 else None),
                    "station_id": outcome.station_id,
                    "product_id": outcome.product_id,
                    "requested_variants": list(scope.variants),
                    "requested_series_ids": list(scope.series_ids),
                    "requested_selector_kind": requested.kind if requested is not None else None,
                    "requested_selector_value": requested.value if requested is not None else None,
                    "physical_match": "unestablished",
                    "outcomes": [outcome.status.value],
                    "outcome_windows": [outcome.window.model_dump_json()],
                    "outcome_reasons": [outcome.reason] if outcome.reason is not None else [],
                }
            )
            yield row

    def row_order(row: dict[str, object]) -> tuple[tuple[bool, str], ...]:
        return tuple(
            (row[name] is not None, str(row[name]) if row[name] is not None else "")
            for name in ("provider_id", "station_id", "product_id", "series_id", "facts_id")
        )

    from heapq import merge

    frames: list[pl.DataFrame] = []
    rows: list[dict[str, object]] = []
    for row in merge(described_rows(), unresolved_rows(), key=row_order):
        rows.append(row)
        if len(rows) >= 512:
            frames.append(pl.DataFrame(rows, schema=schema))
            rows.clear()
    if rows:
        frames.append(pl.DataFrame(rows, schema=schema))
    if not frames:
        return pl.DataFrame(schema=schema)
    return pl.concat(frames)


def _as_frame(selection: _Selection, *, annotations: AnnotationSelection = False) -> pl.DataFrame:
    from rivretrieve._internal.source_annotations import AnnotationBundle

    _require_selection(selection)
    frames = selection._frames
    if (
        frames is not None
        and _is_lazy_field(selection, "known_series")
        and _is_lazy_field(selection, "inventories")
        and (
            (not frames.has_materialized_inventories and frames._provider_chunks is not None)
            or frames.inventories_df.is_empty()
            or (frames.inventories_df["member_facts_json"] == "[]").all()
        )
    ):
        frame = _frames_series_frame(frames, selection.scope)
    else:
        frame = _series_frame(selection.known_series, selection.scope, selection.inventories)
    bundle = (
        selection.series_annotations
        if isinstance(selection.series_annotations, AnnotationBundle)
        else AnnotationBundle.empty()
    )
    return bundle.join_series_columns(frame, annotations)


def _station_keys(selection: _Selection) -> pl.DataFrame:
    """Project selected gauge identities independently of numeric admission or geometry."""
    _require_selection(selection)
    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "known_series"):
        m_fids = _matching_fact_ids_from_map(frames.facts_by_id, selection.scope)
        if not frames.has_materialized_series and frames._provider_chunks is not None:
            parts: list[pl.DataFrame] = []
            for chunk in frames._provider_chunks:
                matched = _filter_compact_by_scope(chunk.compact_df, chunk.templates_df, selection.scope, m_fids)
                if not matched.is_empty():
                    parts.append(matched.select("provider_id", "station_id").unique())
            if not parts:
                return pl.DataFrame(schema={"provider_id": pl.String, "station_id": pl.String})
            return pl.concat(parts, rechunk=False).unique().sort(["provider_id", "station_id"])
        matched = frames.series_df.filter(_series_match_expr(selection.scope, m_fids))
        if matched.is_empty():
            return pl.DataFrame(schema={"provider_id": pl.String, "station_id": pl.String})
        return matched.select("provider_id", "station_id").unique().sort(["provider_id", "station_id"])
    keys = sorted(
        {(item.provider_id, item.station_id) for item in selection.known_series if selection.scope.matches(item)}
    )
    if not keys:
        return pl.DataFrame(schema={"provider_id": pl.String, "station_id": pl.String})
    provs, stats = zip(*keys, strict=True)
    return pl.DataFrame(
        {"provider_id": provs, "station_id": stats}, schema={"provider_id": pl.String, "station_id": pl.String}
    )


def _station_frame(selection: _Selection) -> StationCatalog:
    _require_selection(selection)
    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "known_series") and _is_lazy_field(selection, "locations"):
        keys = _station_keys(selection)
        if keys.is_empty() or frames.locations_df.is_empty():
            return pl.DataFrame(schema=STATION_CATALOG_SCHEMA.polars_schema)
        return frames.locations_df.join(keys, on=["provider_id", "station_id"], how="semi").unique(
            subset=["provider_id", "station_id"], keep="first", maintain_order=True
        )
    selected = {(item.provider_id, item.station_id) for item in selection.known_series if selection.scope.matches(item)}
    if not selected or not selection.locations:
        return pl.DataFrame(schema=STATION_CATALOG_SCHEMA.polars_schema)
    seen: set[tuple[str, str]] = set()
    provs: list[str] = []
    stats: list[str] = []
    lats: list[float | None] = []
    lons: list[float | None] = []
    crs_list: list[str] = []
    for loc in selection.locations:
        key = (loc.provider_id, loc.station_id)
        if key in selected and key not in seen:
            seen.add(key)
            provs.append(loc.provider_id)
            stats.append(loc.station_id)
            lats.append(loc.latitude)
            lons.append(loc.longitude)
            crs_list.append(loc.crs)
    return pl.DataFrame(
        {
            "provider_id": provs,
            "station_id": stats,
            "latitude": lats,
            "longitude": lons,
            "crs": crs_list,
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    )


def _from_frame(records: Sequence[_CatalogueRecord], frame: pl.DataFrame) -> _Selection:
    raise ValueError("Bare selection frames are not a durable format. Use from_bundle with a versioned export bundle.")


def _require_selection(selection: object) -> None:
    if not isinstance(selection, _Selection):
        raise TypeError("selection must be a RivRetrieve selection")
