"""Acquire Argentina INA Alerta5 series lookups and punctual observation chunks."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Literal

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.ar_ina.config import (
    ArInaSeriesLookupCoordinates,
    ArInaSourceCoordinates,
)
from rivretrieve._internal.providers.ar_ina.parse import (
    parse,
    reused_series,
)
from rivretrieve._internal.providers.ar_ina.parse import (
    resolve_series_lookup as resolve_series_lookup,
)
from rivretrieve._internal.providers.ar_ina.series import (
    CATALOGUE_IDENTITY_EVIDENCE,
    NAMESPACE,
    source_series,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupFailureOutcome,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportFailure,
    TransportRequest,
)

_PROVIDER_ID = ProviderId("ar_ina")
_SERIES_URL = "https://alerta.ina.gob.ar/a5/obs/puntual/series"
_REQUIRED_LOOKUP_KEY = "ar_ina_required_lookup"
_ANNOTATION_LOOKUP_KEY = "ar_ina_annotation_lookup"


def _validated_need(need: ConsumerNeed, config: ProviderConfig) -> ArInaSourceCoordinates:
    if not need.station or need.station.strip() != need.station:
        raise FatalContractError(f"ar_ina station identifier must be a nonblank canonical string: {need.station!r}")
    coords = _coordinates(need.product, config)
    if not need.rendered:
        raise FatalContractError(f"ar_ina fetch requires at least one rendered window for {need.product}")
    for window in need.rendered:
        if window.stop is None or window.bounds is None:
            raise FatalContractError(
                f"ar_ina rendered windows for {need.product} require closed endpoints and engine bounds"
            )
    return coords


def _pair_context(
    need: ConsumerNeed, coords: ArInaSourceCoordinates
) -> tuple[SeriesScope, tuple[SourceSeries, ...], bool]:
    pair_scope = need.scope.model_copy(
        update={
            "provider_ids": ("ar_ina",),
            "station_ids": (need.station,),
            "product_ids": (str(need.product),),
        }
    )
    pair_known = tuple(
        item
        for item in need.known_series
        if item.station_id == need.station
        and item.product_id == str(need.product)
        and item.identity.namespace == NAMESPACE
        and item.identity.published_id is not None
        and item.identity.published_id.isascii()
        and item.identity.published_id.isdigit()
    )
    if coords.published_series_id is not None:
        return pair_scope, pair_known, True
    known_ids = {item.series_id for item in pair_known}
    known_variants = {
        value for item in pair_known for value in (item.variant, item.identity.published_id) if value is not None
    }
    explicit_satisfied = pair_scope.restriction is not RestrictionKind.EXPLICIT or (
        set(pair_scope.series_ids).issubset(known_ids) and set(pair_scope.variants).issubset(known_variants)
    )
    return pair_scope, pair_known, bool(pair_known and explicit_satisfied)


def _on_annotation_lookup_failure(
    failure: TransportFailure | CredentialExchangeError,
    request: TransportRequest,
    consumers: tuple[ConsumerNeed, ...],
    acq_id: str,
    call_id: str,
) -> LookupFailureOutcome:
    del failure, request, acq_id, call_id
    issues = tuple(
        Issue(
            severity="warning",
            code="source.annotation_unavailable",
            message=(
                "INA Alerta5 /obs/puntual/series metadata request failed; data_availability "
                "annotation is unavailable for this already-established series"
            ),
            details={"station_id": need.station, "product_id": str(need.product)},
            provider_id=_PROVIDER_ID,
        )
        for need in consumers
    )
    return LookupFailureOutcome(issues=issues)


def _lookup_request(station: str, coords: ArInaSourceCoordinates) -> TransportRequest:
    return TransportRequest(
        method=HttpMethod.GET,
        url=_SERIES_URL,
        params={
            "estacion_id": station,
            "var_id": str(coords.var_id),
            "proc_id": str(coords.proc_id),
            "format": "json",
        },
        headers={"Accept": "application/json"},
    )


class ArInaRequestPlanner:
    """Plan required identity lookups or optional annotation probes before INA observation requests."""

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        lookups: list[PlannedLookup] = []
        for need in needs:
            coords = _validated_need(need, config)
            pair_scope, pair_known, sync_ready = _pair_context(need, coords)
            scoped_need = replace(need, scope=pair_scope, known_series=pair_known)
            if not sync_ready:
                lookups.append(
                    PlannedLookup(
                        key=(_REQUIRED_LOOKUP_KEY, need.station, need.product),
                        consumers=(scoped_need,),
                        request=_lookup_request(need.station, coords),
                        source_coordinates=SourceCoordinates(
                            ArInaSeriesLookupCoordinates(coords.var_id, coords.proc_id)
                        ),
                        fetch_window=need.fetch_window,
                        window_in_identity=False,
                        emit_payload=True,
                        service_id="ar_ina.alerta5",
                        optional=False,
                        interpret_payload=parse,
                    )
                )
                continue

            if coords.published_series_id is not None:
                fixed = reused_series(
                    source_series(
                        need.station,
                        str(need.product),
                        published_series_id=coords.published_series_id,
                        origin="catalogue",
                        identity_evidence=CATALOGUE_IDENTITY_EVIDENCE,
                    ),
                    pair_known,
                )
                established_series: tuple[SourceSeries, ...] = (fixed,)
            else:
                established_series = tuple(sorted(pair_known, key=lambda item: int(item.identity.published_id or "0")))
            targets = tuple(item for item in established_series if pair_scope.matches(item))
            if targets:
                ann_need = replace(need, scope=pair_scope, known_series=established_series)
                lookups.append(
                    PlannedLookup(
                        key=(_ANNOTATION_LOOKUP_KEY, need.station, need.product),
                        consumers=(ann_need,),
                        request=_lookup_request(need.station, coords),
                        source_coordinates=SourceCoordinates(
                            ArInaSeriesLookupCoordinates(coords.var_id, coords.proc_id, best_effort=True)
                        ),
                        fetch_window=need.fetch_window,
                        window_in_identity=False,
                        emit_payload=True,
                        service_id="ar_ina.alerta5",
                        optional=True,
                        interpret_payload=parse,
                        on_failure=_on_annotation_lookup_failure,
                    )
                )
        return tuple(lookups)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        if not needs:
            return ObservationPlan()
        requests: list[PlannedObservationRequest] = []
        definitions: dict[str, SourceSeries] = {}
        inventories: list[InventorySnapshot] = []
        outcomes: list[RetrievalOutcome] = []
        issues: list[Issue] = []

        for need in needs:
            need_window = SeriesWindow(
                start=datetime.fromisoformat(need.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(need.fetch_window.end.isoformat()),
            )
            coords = _validated_need(need, config)
            pair_scope, pair_known, sync_ready = _pair_context(need, coords)
            lookup_acq_id: str | None = None
            lookup_retrieved_at: datetime | None = None
            inventory_incomplete_reason: str | None = None

            if not sync_ready:
                res = lookups.get(((_REQUIRED_LOOKUP_KEY, need.station, need.product), need.station, need.product))
                if isinstance(res, LookupFailureResult):
                    continue
                if not isinstance(res, ResolvedLookup) or res.parsed is None or res.payload is None:
                    raise FatalContractError(
                        f"Missing ar_ina series lookup resolution for {need.station}/{need.product}"
                    )
                lookup_parsed = res.parsed
                if any(
                    outcome.status in (OutcomeStatus.FAILED, OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED)
                    for outcome in lookup_parsed.outcomes
                ):
                    continue
                discovered = lookup_parsed.series
                if not discovered and not pair_known:
                    continue

                lookup_acq_id = res.acquisition_id
                lookup_retrieved_at = (
                    res.payload.origin.retrieved_at if isinstance(res.payload.origin.retrieved_at, datetime) else None
                )
                discovered_by_id = {item.series_id: item for item in discovered}
                historical = {item.series_id: item for item in pair_known if item.series_id not in discovered_by_id}
                if historical:
                    inventory_incomplete_reason = (
                        "Previously known INA series is absent from current /obs/puntual/series metadata; "
                        "historical inventory remains unresolved"
                    )
                    issues.append(
                        Issue(
                            severity="warning",
                            code="source.inventory_unresolved",
                            message=inventory_incomplete_reason,
                            details={"station_id": need.station, "product_id": str(need.product)},
                            provider_id=_PROVIDER_ID,
                        )
                    )
                merged = {**historical, **discovered_by_id}
                established_series = tuple(
                    sorted(merged.values(), key=lambda item: int(item.identity.published_id or "0"))
                )
                prerequisite_ids: tuple[str, ...] = (lookup_acq_id,)
            else:
                if coords.published_series_id is not None:
                    fixed = reused_series(
                        source_series(
                            need.station,
                            str(need.product),
                            published_series_id=coords.published_series_id,
                            origin="catalogue",
                            identity_evidence=CATALOGUE_IDENTITY_EVIDENCE,
                        ),
                        pair_known,
                    )
                    established_series = (fixed,)
                else:
                    established_series = tuple(
                        sorted(pair_known, key=lambda item: int(item.identity.published_id or "0"))
                    )
                prerequisite_ids = ()
                ann_res = lookups.get(
                    ((_ANNOTATION_LOOKUP_KEY, need.station, need.product), need.station, need.product)
                )
                if (
                    isinstance(ann_res, ResolvedLookup)
                    and ann_res.parsed is not None
                    and ann_res.payload is not None
                    and ann_res.parsed.series
                ):
                    lookup_acq_id = ann_res.acquisition_id
                    lookup_retrieved_at = (
                        ann_res.payload.origin.retrieved_at
                        if isinstance(ann_res.payload.origin.retrieved_at, datetime)
                        else None
                    )
                    discovered_by_id = {item.series_id: item for item in ann_res.parsed.series}
                    historical = {
                        item.series_id: item for item in established_series if item.series_id not in discovered_by_id
                    }
                    if historical:
                        inventory_incomplete_reason = (
                            "Previously known INA series is absent from current /obs/puntual/series metadata; "
                            "historical inventory remains unresolved"
                        )
                    merged = {**historical, **discovered_by_id}
                    established_series = tuple(
                        sorted(merged.values(), key=lambda item: int(item.identity.published_id or "0"))
                    )

            for item in established_series:
                definitions[item.series_id] = item

            targets = tuple(item for item in established_series if pair_scope.matches(item))
            identity_only = pair_scope.model_copy(update={"predicates": ()})
            unresolved_predicate = not targets and any(
                getattr(fact, predicate.field).value is None
                for item in established_series
                if identity_only.matches(item)
                for fact in item.facts
                for predicate in pair_scope.predicates
            )
            incomplete_reason = inventory_incomplete_reason or (
                "INA Alerta5 metadata does not establish the requested physical fact predicate"
                if unresolved_predicate
                else None
            )

            unrestricted_scope = SeriesScope(
                provider_ids=("ar_ina",),
                station_ids=(need.station,),
                product_ids=(str(need.product),),
            )
            if lookup_acq_id is not None:
                inventory_origin: Literal["catalogue", "response", "compiled"] = "response"
            elif coords.published_series_id is not None:
                inventory_origin = "catalogue"
            elif established_series and established_series[0].identity.origin in ("catalogue", "response", "compiled"):
                inventory_origin = established_series[0].identity.origin
            else:
                inventory_origin = "catalogue"
            pair_inventory = InventorySnapshot(
                snapshot_id=stable_id(
                    "ar_ina",
                    "pair-series-inventory",
                    need.station,
                    str(need.product),
                    need_window.model_dump_json(),
                    lookup_acq_id if lookup_acq_id is not None else "known-series",
                    incomplete_reason,
                    *(item.series_id for item in established_series),
                ),
                scope=unrestricted_scope,
                members=tuple(item.series_id for item in established_series),
                member_facts=tuple(
                    (item.series_id, tuple(fact.facts_id for fact in item.facts)) for item in established_series
                ),
                completeness=(
                    InventoryCompleteness.INCOMPLETE
                    if incomplete_reason is not None
                    else InventoryCompleteness.COMPLETE
                ),
                access=(
                    "INA Alerta5 /obs/puntual/series station-variable-procedure inventory"
                    if lookup_acq_id is not None
                    else "INA Alerta5 catalogue-established station-variable-procedure inventory"
                ),
                origin=inventory_origin,
                acquired_at=lookup_retrieved_at,
                window=need_window,
                evidence=(
                    (f"source-call:{lookup_acq_id}",) if lookup_acq_id is not None else (CATALOGUE_IDENTITY_EVIDENCE,)
                ),
                reason=incomplete_reason,
            )
            inventories.append(pair_inventory)

            if not targets:
                if pair_scope.restriction is RestrictionKind.ALL:
                    status = OutcomeStatus.UNRESOLVED if incomplete_reason is not None else OutcomeStatus.NO_MATCH
                    reason = incomplete_reason or (
                        "INA Alerta5 publishes no series matching the requested physical facts"
                    )
                    outcome = RetrievalOutcome(
                        outcome_id=stable_id(
                            pair_inventory.snapshot_id,
                            pair_scope.model_dump_json(),
                            status,
                            reason,
                        ),
                        series_id=None,
                        station_id=need.station,
                        product_id=str(need.product),
                        window=need_window,
                        status=status,
                        reason=reason,
                        retrieved_at=lookup_retrieved_at,
                    )
                    outcomes.append(outcome)
                    issues.append(
                        Issue(
                            severity="warning",
                            code="source.inventory_unresolved"
                            if status is OutcomeStatus.UNRESOLVED
                            else "source.no_match",
                            message=reason,
                            details={
                                "station_id": need.station,
                                "product_id": str(need.product),
                                "outcome_id": outcome.outcome_id,
                            },
                            provider_id=_PROVIDER_ID,
                        )
                    )
                continue

            for target in targets:
                published_id = target.identity.published_id
                assert published_id is not None
                pub_id_int = int(published_id)
                obs_coords = ArInaSourceCoordinates(coords.var_id, coords.proc_id, pub_id_int)
                obs_need = replace(need, scope=pair_scope, known_series=(target,))
                for window in need.rendered:
                    assert window.stop is not None and window.bounds is not None
                    requests.append(
                        PlannedObservationRequest(
                            consumers=(obs_need,),
                            request=TransportRequest(
                                method=HttpMethod.GET,
                                url=f"{_SERIES_URL}/{pub_id_int}/observaciones",
                                params={
                                    "timestart": window.start,
                                    "timeend": window.stop,
                                    "skip_nulls": "true",
                                },
                                headers={"Accept": "application/json"},
                            ),
                            source_coordinates=SourceCoordinates(obs_coords),
                            fetch_window=window.bounds,
                            prerequisite_acquisition_ids=prerequisite_ids,
                            failure_targets=(target,),
                            service_id="ar_ina.alerta5",
                        )
                    )
        return ObservationPlan(
            requests=tuple(requests),
            series=tuple(definitions.values()),
            inventories=tuple(inventories),
            outcomes=tuple(outcomes),
            issues=tuple(issues),
        )


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Fetch INA Alerta5 punctual observation spans while verifying unestablished series first.

    ``GET /obs/puntual/series/{series_id}/observaciones`` with ``skip_nulls=true``
    avoids upstream ``generateRegularSeries`` boundary-null corruption, but
    bypasses INA's server-side series existence check (returning ``200 []`` even
    for nonexistent ``series_id`` values) and omits ``estacion_id`` on
    observation rows. Consequently, whenever ``known_series`` does not already
    establish the concrete ``INA.Alerta5.series_id`` for a station-product pair
    or an explicit caller selector, ``fetch`` first queries
    ``GET /obs/puntual/series?estacion_id=...&var_id=...&proc_id=...&format=json``
    to verify station ownership and series existence before requesting
    observation chunks.
    """
    if not stations or not products:
        raise FatalContractError("ar_ina fetch requires at least one station and product")

    for product in products:
        _coordinates(product, config)
        windows = rendered_windows.get(product, ())
        if not windows:
            raise FatalContractError(f"ar_ina fetch requires at least one rendered window for {product}")
        for window in windows:
            if window.stop is None or window.bounds is None:
                raise FatalContractError(
                    f"ar_ina rendered windows for {product} require closed endpoints and engine bounds"
                )

    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.NATIVE)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE)
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=(
                scope.model_copy(
                    update={"provider_ids": ("ar_ina",), "station_ids": (station,), "product_ids": (str(product),)}
                )
                if scope is not None
                else SeriesScope(provider_ids=("ar_ina",), station_ids=(station,), product_ids=(str(product),))
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows[product],
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(ArInaRequestPlanner(), needs, config, transport)


def _coordinates(product: ProductId, config: ProviderConfig) -> ArInaSourceCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"ar_ina product is absent from provider config: {product}") from error
    if not isinstance(value, ArInaSourceCoordinates):
        raise FatalContractError(f"ar_ina product has invalid source coordinates: {product}")
    return value
