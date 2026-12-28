"""Synthetic LiveStages implementation built strictly on the #1637 SourceRequestPlanner contract."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from rivretrieve._internal.engine import (
    CacheConfig,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceAcquisition,
    ZoneValue,
)
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import build_rows_frame
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import (
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationSchema,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest
from tests._synthetic.specs import SyntheticCatalogueSpec

type ParseHook = Callable[[ParsedSeries, Payload, ProviderConfig], ParsedSeries]
type AcquisitionFinalizeHook = Callable[[SourceAcquisition], SourceAcquisition]


@dataclass(frozen=True, slots=True)
class SyntheticObservationRow:
    """One synthetic observation point serialized into a scripted JSON payload."""

    time: datetime
    value: float | None | str
    time_zone: str = "+00:00"
    annotations: Mapping[str, object] | None = None


def synthetic_series_payload(
    *,
    station_id: str,
    product_id: str,
    observations: Sequence[SyntheticObservationRow] = (),
    published_id: str | None = None,
    variant: str | None = None,
    namespace: str | None = None,
    origin: str = "response",
    time_zone: str | None = None,
    evidence: Sequence[str] = ("https://example.test/docs",),
    status: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Build one series block inside a synthetic JSON response document."""
    return {
        "station_id": station_id,
        "product_id": product_id,
        "published_id": published_id,
        "variant": variant,
        "namespace": namespace,
        "origin": origin,
        "time_zone": time_zone,
        "evidence": list(evidence),
        "status": status,
        "reason": reason,
        "observations": [
            {
                "time": row.time.isoformat(),
                "value": row.value,
                "time_zone": row.time_zone,
                **({"annotations": dict(row.annotations)} if row.annotations is not None else {}),
            }
            for row in observations
        ],
    }


def synthetic_json_document(
    series: Sequence[Mapping[str, Any]],
    *,
    completeness: str = "complete",
) -> dict[str, Any]:
    """Build a synthetic JSON response body containing zero or more series blocks."""
    return {"series": list(series), "completeness": completeness}


def _unestablished_variant_target(
    provider_id: str,
    station: str,
    product: ProductId,
    variant: str,
    matching: tuple[SourceSeries, ...],
) -> SourceSeries:
    for item in matching:
        if item.variant == variant or item.identity.published_id == variant:
            return item
    identifier = stable_id(provider_id, station, str(product), "requested_variant", variant)
    return SourceSeries(
        series_id=identifier,
        provider_id=provider_id,
        station_id=station,
        product_id=str(product),
        identity=SourceIdentity(
            namespace=f"{provider_id}.requested_variant",
            published_id=None,
            origin="mapping",
            evidence=(f"Caller requested variant {variant}; source identity remains unestablished",),
        ),
        variant=variant,
        facts=(PhysicalFacts(facts_id=stable_id(identifier, "unestablished")),),
    )


class SyntheticRequestPlanner:
    """Whole-selection SourceRequestPlanner for synthetic LiveStages providers."""

    def __init__(
        self,
        spec: SyntheticCatalogueSpec,
        *,
        service_id: str,
        base_url: str = "https://example.test/observations",
        acquisition_finalize_hook: AcquisitionFinalizeHook | None = None,
    ) -> None:
        self._spec = spec
        self._service_id = service_id
        self._base_url = base_url
        self._acquisition_finalize_hook = acquisition_finalize_hook

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[object, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            product_spec = self._spec.product_by_id(str(need.product))
            axis = product_spec.resolved_axis()
            local_scope = need.scope.model_copy(
                update={"station_ids": (need.station,), "product_ids": (str(need.product),)}
            )
            matching = tuple(item for item in need.known_series if local_scope.matches(item))

            if local_scope.restriction is RestrictionKind.EXPLICIT:
                selectors: tuple[str | None, ...] = tuple(
                    sorted(
                        {
                            *(item.identity.published_id for item in matching if item.identity.published_id),
                            *local_scope.variants,
                        }
                    )
                )
            else:
                selectors = (None,)

            for rendered in need.rendered:
                acquisition_window = rendered.bounds or need.fetch_window
                for selector in selectors:
                    params: dict[str, str] = {
                        "station_id": need.station,
                        "product_id": str(need.product),
                        "start": rendered.start,
                    }
                    if rendered.stop is not None:
                        params["end"] = rendered.stop
                    if selector is not None:
                        params["variant"] = selector
                    req_scope = (
                        local_scope
                        if selector is None
                        else local_scope.model_copy(
                            update={"restriction": RestrictionKind.EXPLICIT, "variants": (selector,), "series_ids": ()}
                        )
                    )
                    scoped_known = tuple(
                        item
                        for item in matching
                        if selector is None or item.variant == selector or item.identity.published_id == selector
                    )
                    scoped_need = replace(
                        need,
                        scope=req_scope,
                        known_series=scoped_known,
                        fetch_window=acquisition_window,
                    )
                    if selector is not None:
                        target = _unestablished_variant_target(
                            self._spec.provider_id, need.station, need.product, selector, scoped_known
                        )
                        targets = (target,)
                    else:
                        targets = failure_targets_for_consumers((scoped_need,))
                    requests.append(
                        PlannedObservationRequest(
                            consumers=(scoped_need,),
                            request=TransportRequest(HttpMethod.GET, self._base_url, params),
                            source_coordinates=config.products[need.product].coordinates,
                            fetch_window=acquisition_window,
                            acquisition_axis=axis,
                            service_id=self._service_id,
                            failure_targets=targets,
                        )
                    )
        return ObservationPlan(
            requests=tuple(requests),
            finalize=self._acquisition_finalize_hook,
        )


def _parse_numeric_value(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("Observation value cannot be boolean")
    if isinstance(raw, (int, float, str)):
        number = float(raw)
    else:
        raise ValueError(f"Unsupported observation value type: {type(raw).__name__}")
    if not math.isfinite(number):
        raise ValueError("Observation value is not finite")
    return number


def _build_parser(
    spec: SyntheticCatalogueSpec,
    *,
    parse_hook: ParseHook | None = None,
    annotation_schema: AnnotationSchema | None = None,
) -> Callable[[Payload, ProviderConfig], ParsedSeries]:
    provider_id = spec.provider_id

    def _parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
        station, product = payload.station_products[0]
        product_spec = spec.product_by_id(str(product))
        document = json.loads(payload.content.decode("utf-8"))
        window = SeriesWindow(
            start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
            end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            axis=payload.acquisition_axis,
        )
        retrieved_at = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
        content_hash = hashlib.sha256(payload.content).hexdigest()
        capture = stable_id(
            payload.acquisition_id,
            content_hash,
            retrieved_at.isoformat() if retrieved_at is not None else None,
            window.model_dump_json(),
        )
        scope = (
            payload.scope
            if payload.scope is not None
            else SeriesScope(provider_ids=(provider_id,), station_ids=(station,), product_ids=(str(product),))
        )
        known_by_id = {item.series_id: item for item in payload.known_series}

        series_map: dict[str, SourceSeries] = {}
        outcomes: list[RetrievalOutcome] = []
        issues: list[Issue] = []
        times: list[datetime] = []
        values: list[float | None] = []
        time_zones: list[str] = []
        series_ids: list[str] = []
        facts_ids: list[str] = []
        source_units: list[str | None] = []
        annotation_rows: list[Mapping[str, object]] = []

        blocks: list[Mapping[str, Any]] = document.get("series", [])
        completeness = InventoryCompleteness(document.get("completeness", "complete"))
        inventory_reason: str | None = document.get("reason")

        for block in blocks:
            blk_station = str(block.get("station_id", station))
            blk_product = str(block.get("product_id", product))
            if blk_station != station or blk_product != str(product):
                continue
            pub_id = block.get("published_id")
            variant = block.get("variant")
            ns = block.get("namespace") or product_spec.resolved_namespace(provider_id)
            origin = block.get("origin") or "response"
            ev = tuple(block.get("evidence") or product_spec.evidence)
            identity = SourceIdentity(namespace=ns, published_id=pub_id, origin=origin, evidence=ev)
            sid = stable_id(provider_id, station, identity.namespace, identity.published_id)
            tz_override = block.get("time_zone")
            facts = product_spec.physical_facts(time_zone_override=tz_override)
            definition = SourceSeries(
                series_id=sid,
                provider_id=provider_id,
                station_id=station,
                product_id=str(product),
                identity=identity,
                variant=variant if variant is not None else pub_id,
                facts=(facts,),
            )
            series_map[sid] = definition

            declared_status = block.get("status")
            raw_obs: list[Mapping[str, Any]] = block.get("observations", [])
            parse_error: str | None = None
            block_rows: list[tuple[datetime, float | None, str, Mapping[str, object] | None]] = []
            for obs in raw_obs:
                try:
                    ts = datetime.fromisoformat(str(obs["time"]))
                    val = _parse_numeric_value(obs.get("value"))
                    tz = str(obs.get("time_zone", product_spec.time_zone or "unknown"))
                except (KeyError, TypeError, ValueError) as exc:
                    parse_error = str(exc)
                    break
                block_rows.append((ts, val, tz, obs.get("annotations")))

            if parse_error is not None:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(capture, sid, "unsupported"),
                        series_id=sid,
                        station_id=station,
                        product_id=str(product),
                        window=window,
                        status=OutcomeStatus.UNSUPPORTED,
                        facts_ids=(facts.facts_id,),
                        reason=f"Unsupported observation cell: {parse_error}",
                        calls=(payload.acquisition_id,),
                        retrieved_at=retrieved_at,
                    )
                )
                issues.append(
                    Issue(
                        severity="error",
                        code="source.unsupported_value",
                        message=f"Unsupported observation cell: {parse_error}",
                        details={"station_id": station, "product_id": str(product), "series_id": sid},
                        provider_id=ProviderId(provider_id),
                    )
                )
                continue

            if declared_status in ("failed", "unsupported", "unresolved"):
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(capture, sid, declared_status),
                        series_id=sid,
                        station_id=station,
                        product_id=str(product),
                        window=window,
                        status=OutcomeStatus(declared_status),
                        facts_ids=(facts.facts_id,),
                        reason=str(block.get("reason") or f"Synthetic {declared_status} outcome"),
                        calls=(payload.acquisition_id,),
                        retrieved_at=retrieved_at,
                    )
                )
                continue

            if not block_rows:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(capture, sid, "empty"),
                        series_id=sid,
                        station_id=station,
                        product_id=str(product),
                        window=window,
                        status=OutcomeStatus.EMPTY,
                        facts_ids=(facts.facts_id,),
                        calls=(payload.acquisition_id,),
                        retrieved_at=retrieved_at,
                    )
                )
                continue

            for ts, val, tz, ann in block_rows:
                times.append(ts)
                values.append(val)
                time_zones.append(tz)
                series_ids.append(sid)
                facts_ids.append(facts.facts_id)
                source_units.append(product_spec.source_unit)
                if annotation_schema is not None:
                    annotation_rows.append(ann or {})

            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(capture, sid, "success"),
                    series_id=sid,
                    station_id=station,
                    product_id=str(product),
                    window=window,
                    status=OutcomeStatus.SUCCESS,
                    facts_ids=(facts.facts_id,),
                    calls=(payload.acquisition_id,),
                    retrieved_at=retrieved_at,
                )
            )

        if not blocks:
            matching_known = [item for item in known_by_id.values() if scope.matches(item)]
            if matching_known:
                for known_item in matching_known:
                    series_map[known_item.series_id] = known_item
                    outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id(capture, known_item.series_id, "empty"),
                            series_id=known_item.series_id,
                            station_id=station,
                            product_id=str(product),
                            window=window,
                            status=OutcomeStatus.EMPTY,
                            facts_ids=tuple(f.facts_id for f in known_item.facts),
                            calls=(payload.acquisition_id,),
                            retrieved_at=retrieved_at,
                        )
                    )
            elif scope.restriction is RestrictionKind.EXPLICIT:
                completeness = InventoryCompleteness.UNRESOLVED
                inventory_reason = "Requested explicit selector did not match any returned series"
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(capture, station, str(product), "unresolved"),
                        series_id=None,
                        station_id=station,
                        product_id=str(product),
                        window=window,
                        status=OutcomeStatus.UNRESOLVED,
                        reason="Requested explicit selector did not match any returned series",
                        calls=(payload.acquisition_id,),
                        retrieved_at=retrieved_at,
                    )
                )

        member_ids = tuple(series_map)
        member_facts = tuple((sid, tuple(f.facts_id for f in series_map[sid].facts)) for sid in member_ids)
        inv_scope = SeriesScope(
            provider_ids=(provider_id,),
            station_ids=(station,),
            product_ids=(str(product),),
            restriction=scope.restriction,
            variants=scope.variants,
            series_ids=scope.series_ids,
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(capture, "inventory", station, str(product), *member_ids),
            scope=inv_scope,
            members=member_ids,
            member_facts=member_facts,
            completeness=completeness,
            access="product",
            origin="response",
            acquired_at=retrieved_at,
            window=window,
            evidence=(f"call:{payload.acquisition_id}",),
            reason=inventory_reason,
        )

        rows = build_rows_frame(
            station_id=station,
            product_id=str(product),
            times=times,
            values=values,
            time_zone=time_zones,
            series_id=series_ids,
            facts_id=facts_ids,
            source_unit=source_units,
        )

        bundle = AnnotationBundle.empty()
        if annotation_schema is not None and times:
            ann_cols = {col.name: [row.get(col.name) for row in annotation_rows] for col in annotation_schema.fields}
            ann_table = ObservationAnnotationTable.from_measured_rows(
                schema=annotation_schema,
                rows=rows,
                columns=ann_cols,
            )
            bundle = AnnotationBundle(observation_tables={annotation_schema.schema_id: ann_table})

        parsed = ParsedSeries(
            rows=rows,
            series=tuple(series_map.values()),
            inventories=(inventory,),
            outcomes=tuple(outcomes),
            issues=tuple(issues),
            annotations=bundle,
        )
        if parse_hook is not None:
            return parse_hook(parsed, payload, config)
        return parsed

    return _parse


def build_live_provider_config(
    spec: SyntheticCatalogueSpec,
    *,
    zone: str = "unknown",
    cache: CacheConfig | None = None,
) -> ProviderConfig:
    """Build a ProviderConfig matching all products declared on spec."""
    return ProviderConfig(
        zone=ZoneValue(zone),
        products={ProductId(p.product_id): p.product_config() for p in spec.products},
        cache=cache,
    )


def build_live_window_declarations(spec: SyntheticCatalogueSpec) -> ProductWindowDeclarations:
    """Build ProductWindowDeclarations matching all products declared on spec."""
    return ProductWindowDeclarations(products={ProductId(p.product_id): p.resolved_window() for p in spec.products})


@dataclass(frozen=True, slots=True)
class SyntheticLiveStages:
    """Typed #1637-compliant LiveStages carrier with zero legacy fetch methods."""

    config: ProviderConfig
    window_declarations: ProductWindowDeclarations
    request_planner: SyntheticRequestPlanner
    parse: Callable[[Payload, ProviderConfig], ParsedSeries]
    observation_source: str = "live"


def build_live_stages(
    spec: SyntheticCatalogueSpec,
    *,
    service_id: str | None = None,
    base_url: str = "https://example.test/observations",
    zone: str = "unknown",
    parse_hook: ParseHook | None = None,
    acquisition_finalize_hook: AcquisitionFinalizeHook | None = None,
    annotation_schema: AnnotationSchema | None = None,
) -> SyntheticLiveStages:
    """Construct a #1637-compliant LiveStages instance with zero legacy fetch methods."""
    resolved_service_id = service_id or f"{spec.provider_id}.api"
    cfg = build_live_provider_config(spec, zone=zone)
    win = build_live_window_declarations(spec)
    planner = SyntheticRequestPlanner(
        spec,
        service_id=resolved_service_id,
        base_url=base_url,
        acquisition_finalize_hook=acquisition_finalize_hook,
    )
    parser = _build_parser(spec, parse_hook=parse_hook, annotation_schema=annotation_schema)
    return SyntheticLiveStages(
        config=cfg,
        window_declarations=win,
        request_planner=planner,
        parse=parser,
    )


def default_service_policy(
    service_id: str,
    *,
    origin: str = "https://example.test",
    operations: tuple[str, ...] = ("observations",),
) -> PublisherServicePolicy:
    """Build a zero-delay PublisherServicePolicy for fast deterministic tests."""
    return PublisherServicePolicy(
        service_id=service_id,
        host_origins=(origin,),
        operations=operations,
        recommendations=OperatingRecommendation(0.0, 1),
    )


def build_live_plugin(
    spec: SyntheticCatalogueSpec,
    catalogue_dir: Path,
    *,
    stages: object | None = None,
    parse_hook: ParseHook | None = None,
    acquisition_finalize_hook: AcquisitionFinalizeHook | None = None,
    annotation_schema: AnnotationSchema | None = None,
    zone: str = "unknown",
    base_url: str = "https://example.test/observations",
    service_id: str | None = None,
    service_policies: tuple[PublisherServicePolicy, ...] | None = None,
    required_credentials: tuple[str, ...] = (),
    optional_credentials: tuple[str, ...] = (),
    credential_headers: tuple[CredentialHeaderBinding, ...] = (),
    credential_exchange: CredentialExchangeBinding | None = None,
) -> ProviderPlugin:
    """Construct a ProviderPlugin wired with synthetic LiveStages."""
    resolved_service_id = service_id or f"{spec.provider_id}.api"
    resolved_stages = (
        stages
        if stages is not None
        else build_live_stages(
            spec,
            service_id=resolved_service_id,
            base_url=base_url,
            zone=zone,
            parse_hook=parse_hook,
            acquisition_finalize_hook=acquisition_finalize_hook,
            annotation_schema=annotation_schema,
        )
    )
    policies = service_policies if service_policies is not None else (default_service_policy(resolved_service_id),)
    return ProviderPlugin(
        provider_id=spec.provider_id,
        countries=spec.countries,
        catalogue=catalogue_dir,
        observations=LiveStages(stages_loader=lambda: resolved_stages),
        required_credentials=required_credentials,
        optional_credentials=optional_credentials,
        credential_headers=credential_headers,
        credential_exchange=credential_exchange,
        service_policies=policies,
    )
