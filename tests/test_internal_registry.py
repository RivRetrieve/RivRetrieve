from __future__ import annotations

import json
import warnings
from collections.abc import Callable, Iterator, Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime

import polars as pl
import polars.testing as pl_testing
import pytest
from pydantic import BaseModel

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
import rivretrieve._internal.driver.orchestration as driver_orchestration
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact, load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.store import MemoryCatalogueStore
from rivretrieve._internal.engine import (
    CanonicalRows,
    CanonicalRowsSchema,
    Daily,
    FetchWindow,
    Instant,
    Payload,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    RenderedWindow,
    Rows,
    RowsSchema,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownOriginFact,
    WindowDeclaration,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    WithIssues,
    ZoneValue,
)
from rivretrieve._internal.issues import (
    FatalContractError,
    InvalidObservationRequestError,
    Issue,
    IssuePolicyError,
    ObservationsUnavailableError,
)
from rivretrieve._internal.observations import (
    ObservationDataSchema,
    ObservationResult,
    Receipts,
)
from rivretrieve._internal.primitives import OnIssue, ProductId, ProviderId
from rivretrieve._internal.provider_info import ProviderInfo, ProviderInfoValidationError
from rivretrieve._internal.registry import ProviderRegistry, UnknownProviderError, _ProviderHandle, _registry
from rivretrieve._internal.results import CatalogProvenance
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    known,
)
from tests._planner_helpers import StaticAcquisitionPlanner
from tests._synthetic import (
    SyntheticProviderFixture,
    bulk_stage_spec,
    catalogue_only_spec,
    live_hydro_spec,
)


def _parsed(rows: Rows, payload: Payload, config: ProviderConfig, issues: tuple[Issue, ...] = ()) -> ParsedSeries:
    """A response-owned concrete definition and outcome for each test payload coordinate."""
    definitions = []
    outcomes = []
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    for station, product_id in payload.station_products:
        product = config.products[product_id]
        key = f"{station}:{product_id}"
        daily = isinstance(product.semantics, Daily)
        fact = PhysicalFacts(
            facts_id=f"{key}:facts",
            quantity=known("stage", "test source definition"),
            source_unit=known(product.unit.value, "test source definition"),
            normalized_unit=product.unit.value,
            frequency=known("P1D" if daily else "PT15M", "test source definition"),
            clipping_axis=ClippingAxis.CALENDAR_DATE if daily else ClippingAxis.SOURCE_TIMESTAMP,
            label_time=product.semantics.label_time.value if daily else None,
        )
        definitions.append(
            SourceSeries(
                series_id=key,
                provider_id=payload.scope.provider_ids[0],
                station_id=station,
                product_id=str(product_id),
                identity=SourceIdentity(
                    namespace="test-source", published_id=key, origin="response", evidence=("test payload",)
                ),
                facts=(fact,),
            )
        )
        outcomes.append(
            RetrievalOutcome(
                outcome_id=f"{key}:outcome",
                series_id=key,
                station_id=station,
                product_id=str(product_id),
                window=window,
                status=OutcomeStatus.EMPTY if rows.is_empty() else OutcomeStatus.SUCCESS,
                facts_ids=(fact.facts_id,),
            )
        )
    scope = payload.scope or SeriesScope(provider_ids=("test_provider",))
    inventory = InventorySnapshot(
        snapshot_id="inventory:" + ":".join(item.series_id for item in definitions),
        scope=scope,
        members=tuple(item.series_id for item in definitions),
        completeness=InventoryCompleteness.COMPLETE,
        access="test source",
        origin="response",
        window=window,
        evidence=("test response inventory",),
    )
    return ParsedSeries(rows, tuple(definitions), (inventory,), tuple(outcomes), issues)


def _instance_values(value: object) -> Iterator[object]:
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _instance_values(getattr(value, name))
    elif is_dataclass(value) and not isinstance(value, type):
        for field in fields(value):
            yield from _instance_values(getattr(value, field.name))
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _instance_values(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _instance_values(item)
    elif isinstance(value, pl.DataFrame):
        for row in value.iter_rows():
            yield from _instance_values(row)
    else:
        yield value


def _assert_sentinel_unreachable(result: ObservationResult) -> None:
    assert not any(value == b"test payload" for value in _instance_values(result))


def _origin() -> SourceCallOrigin:
    unknown = UnknownOriginFact()
    return SourceCallOrigin(unknown, unknown, unknown, unknown, unknown, unknown, unknown)


class _EngineModule:
    observation_source = "test-engine"
    coordinates = SourceCoordinates({"field": "value"})
    config = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("level"): ProductConfig(
                coordinates=coordinates,
                unit=Unit.M,
                semantics=Instant(),
            )
        },
    )
    window_declarations = ProductWindowDeclarations(
        {
            ProductId("level"): WindowDeclaration(
                WindowGranularity("date"), WindowRenderingVocabulary.DATE, StopConvention.INCLUSIVE
            )
        }
    )
    events: list[str] = []
    emitted_payload: Payload | None = None
    fetched_window: FetchWindow | None = None
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]] | None = None

    @staticmethod
    def _build_acquisition(
        needs: tuple[object, ...],
        config: ProviderConfig,
    ) -> WithIssues[tuple[Payload, ...]]:
        del config
        need = needs[0]
        window = need.fetch_window
        _EngineModule.events.append("fetch")
        _EngineModule.fetched_window = window
        _EngineModule.rendered_windows = {need.product: need.rendered}
        payload = Payload(
            source_coordinates=_EngineModule.coordinates,
            station_products=((need.station, need.product),),
            fetch_window=window,
            content=b"test payload",
            origin=_origin(),
            prerequisite_calls=(),
        )
        _EngineModule.emitted_payload = payload
        return WithIssues(
            value=(payload,),
            issues=(
                Issue(
                    severity="warning",
                    code="test.engine.warning",
                    message="engine warning",
                    provider_id=ProviderId("test_provider"),
                ),
            ),
        )

    request_planner = StaticAcquisitionPlanner(_build_acquisition)

    @staticmethod
    def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
        _EngineModule.events.append("parse")
        assert _EngineModule.emitted_payload is not None
        assert payload.content is _EngineModule.emitted_payload.content
        assert payload.origin is _EngineModule.emitted_payload.origin
        return _parsed(
            pl.DataFrame(
                {
                    "station_id": ["station-1"],
                    "product_id": ["level"],
                    "time": [datetime(2026, 1, 1)],
                    "value": [1.5],
                    "time_zone": ["+00:00"],
                    "series_id": ["station-1:level"],
                    "facts_id": ["station-1:level:facts"],
                    "source_unit": ["m"],
                },
                schema=RowsSchema.polars_schema,
            ),
            payload,
            config,
            (),
        )

    @staticmethod
    def info():
        raise NotImplementedError

    @staticmethod
    def products():
        raise NotImplementedError

    @staticmethod
    def stations():
        raise NotImplementedError

    @staticmethod
    def station_products():
        raise NotImplementedError


class _InfoOnlyEngineModule(_EngineModule):
    @staticmethod
    def _build_acquisition(
        needs: tuple[object, ...],
        config: ProviderConfig,
    ) -> WithIssues[tuple[Payload, ...]]:
        fetched = _EngineModule._build_acquisition(needs, config)
        return WithIssues(value=fetched.value)

    request_planner = StaticAcquisitionPlanner(_build_acquisition)


def test_registry_initially_empty() -> None:
    registry = ProviderRegistry()

    assert registry.list_provider_ids() == []
    assert registry.iter_records() == ()


def test_registry_registers_stub_provider_and_returns_handle(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")

    handle = registry.register("stub_provider", artifact)

    assert isinstance(handle, _ProviderHandle)
    assert handle.provider_id == "stub_provider"
    assert registry.get("stub_provider") is handle


def test_registry_module_without_engine_stages_rejects_observation_dispatch(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    from types import SimpleNamespace

    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("zz_legacy_mod")
    called = False

    def legacy_observations(*args: object, **kwargs: object) -> None:
        nonlocal called
        called = True

    legacy_module = SimpleNamespace(observations=legacy_observations)
    handle = registry.register("zz_legacy_mod", artifact, provider_module=legacy_module)

    assert handle._module is legacy_module
    assert registry.get("zz_legacy_mod") is handle
    with pytest.raises(
        ObservationsUnavailableError,
        match="Provider zz_legacy_mod has no observation stages registered",
    ):
        handle.observations(
            stations="station-1",
            products="level",
            start="2026-01-01",
            end="2026-01-02",
        )
    assert called is False


def test_registry_passes_widened_fetch_window_and_preserves_requested_provenance(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("test_provider")
    _EngineModule.events = []
    handle = registry.register(
        "test_provider",
        artifact,
        engine_provider_module=_EngineModule,
    )

    result = handle.observations(
        stations="station-1",
        products="level",
        start="2026-01-01",
        end="2026-01-02",
        on_issue="ignore",
    )

    assert _EngineModule.events == ["fetch", "parse"]
    assert isinstance(_EngineModule.fetched_window, FetchWindow)
    assert isinstance(_EngineModule.fetched_window.start, WindowEndpoint)
    assert _EngineModule.fetched_window.start.isoformat() == "2025-12-30T00:00:00"
    assert _EngineModule.fetched_window.end.isoformat() == "2026-01-04T23:59:59.999999"
    assert _EngineModule.rendered_windows == {ProductId("level"): (RenderedWindow("2025-12-30", "2026-01-04"),)}
    pl_testing.assert_frame_equal(
        result.data,
        pl.DataFrame(
            {
                "time": [datetime(2026, 1, 1)],
                "time_zone": ["+00:00"],
                "station_id": ["station-1"],
                "product_id": ["level"],
                "value": [1.5],
                "series_id": ["station-1:level"],
                "facts_id": ["station-1:level:facts"],
                "source_unit": ["m"],
                "quantity": ["stage"],
                "unit": ["m"],
            },
            schema=ObservationDataSchema.polars_schema,
        ),
        check_exact=True,
    )
    assert tuple(type(result).model_fields) == (
        "data",
        "provenance",
        "issues",
        "receipts",
        "source_series",
        "inventories",
        "outcomes",
        "supporting_outcomes",
        "scope",
        "view_scope",
    )
    assert result.provenance.source == "test-engine"
    assert result.provenance.request is not None
    assert result.provenance.request["start"] == "2026-01-01T00:00:00"
    assert result.provenance.request["end"] == "2026-01-02T23:59:59.999999"
    assert result.receipts == Receipts(provider_id=ProviderId("test_provider"), entries=())
    _assert_sentinel_unreachable(result)
    assert [issue.code for issue in result.issues] == [
        "test.engine.warning",
        "provenance.license_not_established",
        "provenance.citation_not_established",
    ]


def test_registry_ignores_unverified_provider_info_words(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    stub_artifact = stub_packaged_catalogue_artifact("test_provider")
    artifact = PackagedCatalogArtifact(
        provider_info={
            "provider_id": "test_provider",
            "name": "test_provider Provider",
            "live_stations": False,
            "live_products": False,
            "live_station_products": False,
            "bulk_observations": "none",
            "catalogue_version": "2026.01",
            "license": "https://terms.example.test/provider-license",
            "citation": "Example Hydrology Agency (2026), Gauge observations.",
        },
        products=stub_artifact.products,
        stations=stub_artifact.stations,
        station_products=stub_artifact.station_products,
    )
    handle = registry.register(
        "test_provider",
        artifact,
        engine_provider_module=_InfoOnlyEngineModule,
    )

    result = handle.observations(
        stations="station-1",
        products="level",
        start="2026-01-01",
        end="2026-01-02",
        on_issue="ignore",
    )

    assert result.provenance.license == "https://terms.example.test/provider-license"
    assert result.provenance.citation == "Example Hydrology Agency (2026), Gauge observations."
    assert result.issues == ()


@pytest.mark.parametrize("on_issue", ("warn", "raise"))
def test_registry_null_license_and_citation_are_silent_info_issues(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    capsys: pytest.CaptureFixture[str],
    on_issue: OnIssue,
) -> None:
    registry = ProviderRegistry()
    stub_artifact = stub_packaged_catalogue_artifact("test_provider")
    artifact = PackagedCatalogArtifact(
        provider_info={
            "provider_id": "test_provider",
            "name": "test_provider Provider",
            "live_stations": False,
            "live_products": False,
            "live_station_products": False,
            "bulk_observations": "none",
            "catalogue_version": "2026.01",
            "license": None,
            "citation": None,
        },
        products=stub_artifact.products,
        stations=stub_artifact.stations,
        station_products=stub_artifact.station_products,
    )
    handle = registry.register(
        "test_provider",
        artifact,
        engine_provider_module=_InfoOnlyEngineModule,
    )

    with warnings.catch_warnings(record=True) as recorded_warnings:
        warnings.simplefilter("always")
        result = handle.observations(
            stations="station-1",
            products="level",
            start="2026-01-01",
            end="2026-01-02",
            on_issue=on_issue,
        )
    captured = capsys.readouterr()

    assert result.provenance.license is None
    assert result.provenance.citation is None
    assert result.issues == (
        Issue(
            severity="info",
            code="provenance.license_not_established",
            message="RivRetrieve has not yet established the license for provider test_provider.",
            details={"field": "license"},
            provider_id=ProviderId("test_provider"),
        ),
        Issue(
            severity="info",
            code="provenance.citation_not_established",
            message="RivRetrieve has not yet established the citation for provider test_provider.",
            details={"field": "citation"},
            provider_id=ProviderId("test_provider"),
        ),
    )
    assert recorded_warnings == []
    assert captured.out == ""
    assert captured.err == ""


def test_registry_preserves_explicit_midnight_end(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    _EngineModule.events = []
    handle = registry.register(
        "test_provider",
        stub_packaged_catalogue_artifact("test_provider"),
        engine_provider_module=_EngineModule,
    )

    result = handle.observations(
        stations="station-1",
        products="level",
        start="2026-01-01",
        end="2026-01-02 00:00",
        on_issue="ignore",
    )

    assert _EngineModule.fetched_window is not None
    assert _EngineModule.fetched_window.end.isoformat() == "2026-01-04T00:00:00"
    assert result.provenance.request is not None
    assert result.provenance.request["end"] == "2026-01-02T00:00:00"


def test_registry_observations_converter_leak_raises_fatal_contract_error(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    _EngineModule.events = []
    _registry.register(
        "test_provider",
        stub_packaged_catalogue_artifact("test_provider"),
        engine_provider_module=_EngineModule,
    )

    def faulty_convert(
        rows: Rows,
        config: ProviderConfig,
        window: object,
        *,
        series: tuple[SourceSeries, ...],
    ) -> WithIssues[CanonicalRows]:
        return WithIssues(
            value=pl.DataFrame(
                {
                    "time": [datetime(2026, 1, 3)],
                    "time_zone": ["+00:00"],
                    "station_id": ["station-1"],
                    "product_id": ["level"],
                    "value": [1.5],
                    "series_id": ["station-1:level"],
                    "facts_id": ["station-1:level:facts"],
                    "source_unit": ["m"],
                    "quantity": ["stage"],
                    "unit": ["m"],
                },
                schema=CanonicalRowsSchema.polars_schema,
            )
        )

    monkeypatch.setattr(driver_orchestration, "convert", faulty_convert)

    with pytest.raises(FatalContractError) as exc_info:
        _registry.get("test_provider").observations(
            stations="station-1",
            products="level",
            start="2026-01-01T00:00:00",
            end="2026-01-02T23:59:59.999999",
            on_issue="ignore",
        )

    assert not isinstance(exc_info.value, IssuePolicyError)
    assert exc_info.value.issues == ()
    assert str(exc_info.value) == ("CanonicalRows contain observations outside the RequestedWindow physical axis")
    assert _EngineModule.events == ["fetch", "parse"]


def test_registry_observations_exclusive_stop_source_keeps_reading_at_closed_requested_end(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)

    class _ExclusiveStopModule:
        observation_source = "exclusive-stop-test"
        coordinates = SourceCoordinates({"field": "value"})
        config = ProviderConfig(
            zone=ZoneValue("+00:00"),
            products={
                ProductId("level"): ProductConfig(
                    coordinates=coordinates,
                    unit=Unit.M,
                    semantics=Instant(),
                )
            },
        )
        window_declarations = ProductWindowDeclarations(
            {
                ProductId("level"): WindowDeclaration(
                    WindowGranularity("iso-instant"),
                    WindowRenderingVocabulary.ISO_INSTANT,
                    StopConvention.EXCLUSIVE,
                )
            }
        )
        events: list[str] = []
        renderings: tuple[RenderedWindow, ...] = ()

        @staticmethod
        def _build_acquisition(
            needs: tuple[object, ...],
            config: ProviderConfig,
        ) -> WithIssues[tuple[Payload, ...]]:
            del config
            need = needs[0]
            _ExclusiveStopModule.events.append("fetch")
            _ExclusiveStopModule.renderings = need.rendered
            rendered = _ExclusiveStopModule.renderings[0]
            rendered_start = datetime.fromisoformat(rendered.start.removesuffix("Z"))
            assert rendered.stop is not None
            rendered_stop = datetime.fromisoformat(rendered.stop.removesuffix("Z"))
            reading = datetime(2026, 1, 2, 12)
            selected = (reading,) if rendered_start <= reading < rendered_stop else ()
            return WithIssues(
                value=(
                    Payload(
                        source_coordinates=_ExclusiveStopModule.coordinates,
                        station_products=((need.station, need.product),),
                        fetch_window=need.fetch_window,
                        content=json.dumps([value.isoformat() for value in selected]).encode(),
                        origin=_origin(),
                        prerequisite_calls=(),
                    ),
                )
            )

        request_planner = StaticAcquisitionPlanner(_build_acquisition)

        @staticmethod
        def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
            _ExclusiveStopModule.events.append("parse")
            readings = tuple(datetime.fromisoformat(value) for value in json.loads(payload.content))
            return _parsed(
                pl.DataFrame(
                    {
                        "station_id": ["station-1" for _ in readings],
                        "product_id": ["level" for _ in readings],
                        "time": list(readings),
                        "value": [1.5 for _ in readings],
                        "time_zone": ["+00:00" for _ in readings],
                        "series_id": [
                            f"{station}:{product}"
                            for station, product in zip(
                                ["station-1" for _ in readings], ["level" for _ in readings], strict=True
                            )
                        ],
                        "facts_id": [
                            f"{station}:{product}:facts"
                            for station, product in zip(
                                ["station-1" for _ in readings], ["level" for _ in readings], strict=True
                            )
                        ],
                        "source_unit": ["m"] * len(["station-1" for _ in readings]),
                    },
                    schema=RowsSchema.polars_schema,
                ),
                payload,
                config,
                (),
            )

    _registry.register(
        "exclusive_stop_provider",
        stub_packaged_catalogue_artifact("exclusive_stop_provider"),
        engine_provider_module=_ExclusiveStopModule,
    )

    result = _registry.get("exclusive_stop_provider").observations(
        stations="station-1",
        products="level",
        start="2026-01-02T12:00:00",
        end="2026-01-02T12:00:00",
        on_issue="ignore",
    )

    assert _ExclusiveStopModule.renderings == (
        RenderedWindow(
            start="2025-12-31T12:00:00Z",
            stop="2026-01-04T12:00:00.000001Z",
        ),
    )
    expected = pl.DataFrame(
        {
            "time": [datetime(2026, 1, 2, 12)],
            "time_zone": ["+00:00"],
            "station_id": ["station-1"],
            "product_id": ["level"],
            "value": [1.5],
            "series_id": ["station-1:level"],
            "facts_id": ["station-1:level:facts"],
            "source_unit": ["m"],
            "quantity": ["stage"],
            "unit": ["m"],
        },
        schema=ObservationDataSchema.polars_schema,
    )
    pl_testing.assert_frame_equal(result.data, expected, check_exact=True)
    assert result.issues == (
        Issue(
            severity="info",
            code="provenance.license_not_established",
            message="RivRetrieve has not yet established the license for provider exclusive_stop_provider.",
            details={"field": "license"},
            provider_id=ProviderId("exclusive_stop_provider"),
        ),
        Issue(
            severity="info",
            code="provenance.citation_not_established",
            message="RivRetrieve has not yet established the citation for provider exclusive_stop_provider.",
            details={"field": "citation"},
            provider_id=ProviderId("exclusive_stop_provider"),
        ),
    )
    assert _ExclusiveStopModule.events == ["fetch", "parse"]


def test_registry_observations_parameterless_fixed_span_returns_rows_and_undercoverage_issue(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    undercoverage_issue = Issue(
        severity="warning",
        code="fetch.source_under_coverage",
        message="ba_fhmzbih-shaped fixed-span source covers less than the requested window",
        details={
            "available_start": "2026-01-01T00:00:00",
            "available_end": "2026-01-02T00:00:00",
        },
        provider_id=ProviderId("fixed_span_provider"),
    )

    class _FixedSpanModule:
        observation_source = "fixed-span-test"
        coordinates = SourceCoordinates({"field": "value"})
        config = ProviderConfig(
            zone=ZoneValue("+00:00"),
            products={
                ProductId("level"): ProductConfig(
                    coordinates=coordinates,
                    unit=Unit.M,
                    semantics=Instant(),
                )
            },
        )
        window_declarations = ProductWindowDeclarations(
            {
                ProductId("level"): WindowDeclaration(
                    WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE
                )
            }
        )
        events: list[str] = []
        renderings: tuple[RenderedWindow, ...] | None = None

        @staticmethod
        def _build_acquisition(
            needs: tuple[object, ...],
            config: ProviderConfig,
        ) -> WithIssues[tuple[Payload, ...]]:
            del config
            need = needs[0]
            _FixedSpanModule.events.append("fetch")
            _FixedSpanModule.renderings = need.rendered
            assert _FixedSpanModule.renderings == ()
            return WithIssues(
                value=(
                    Payload(
                        source_coordinates=_FixedSpanModule.coordinates,
                        station_products=((need.station, need.product),),
                        fetch_window=need.fetch_window,
                        content=b'["2026-01-01T00:00:00","2026-01-02T00:00:00"]',
                        origin=_origin(),
                        prerequisite_calls=(),
                    ),
                ),
                issues=(undercoverage_issue,),
            )

        request_planner = StaticAcquisitionPlanner(_build_acquisition)

        @staticmethod
        def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
            _FixedSpanModule.events.append("parse")
            readings = tuple(datetime.fromisoformat(value) for value in json.loads(payload.content))
            return _parsed(
                pl.DataFrame(
                    {
                        "station_id": ["station-1", "station-1"],
                        "product_id": ["level", "level"],
                        "time": list(readings),
                        "value": [1.0, 2.0],
                        "time_zone": ["+00:00", "+00:00"],
                        "series_id": ["station-1:level", "station-1:level"],
                        "facts_id": ["station-1:level:facts", "station-1:level:facts"],
                        "source_unit": ["m", "m"],
                    },
                    schema=RowsSchema.polars_schema,
                ),
                payload,
                config,
                (),
            )

    _registry.register(
        "fixed_span_provider",
        stub_packaged_catalogue_artifact("fixed_span_provider"),
        engine_provider_module=_FixedSpanModule,
    )

    result = _registry.get("fixed_span_provider").observations(
        stations="station-1",
        products="level",
        start="2025-01-01T00:00:00",
        end="2026-01-03T00:00:00",
        on_issue="ignore",
    )

    assert _FixedSpanModule.renderings == ()
    expected = pl.DataFrame(
        {
            "time": [datetime(2026, 1, 1), datetime(2026, 1, 2)],
            "time_zone": ["+00:00", "+00:00"],
            "station_id": ["station-1", "station-1"],
            "product_id": ["level", "level"],
            "value": [1.0, 2.0],
            "series_id": ["station-1:level", "station-1:level"],
            "facts_id": ["station-1:level:facts", "station-1:level:facts"],
            "source_unit": ["m", "m"],
            "quantity": ["stage", "stage"],
            "unit": ["m", "m"],
        },
        schema=ObservationDataSchema.polars_schema,
    )
    pl_testing.assert_frame_equal(result.data, expected, check_exact=True)
    assert result.issues == (
        undercoverage_issue,
        Issue(
            severity="info",
            code="provenance.license_not_established",
            message="RivRetrieve has not yet established the license for provider fixed_span_provider.",
            details={"field": "license"},
            provider_id=ProviderId("fixed_span_provider"),
        ),
        Issue(
            severity="info",
            code="provenance.citation_not_established",
            message="RivRetrieve has not yet established the citation for provider fixed_span_provider.",
            details={"field": "citation"},
            provider_id=ProviderId("fixed_span_provider"),
        ),
    )
    assert isinstance(result.issues[0], Issue)
    assert _FixedSpanModule.events == ["fetch", "parse"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            "start must be wall-clock time without a time zone; remove it with `start = start.replace(tzinfo=None)`.",
        ),
        (
            "2026-01-01T00:00:00+02:00",
            "start must be wall-clock time without a time zone; remove it with `start = datetime.fromisoformat(start).replace(tzinfo=None)`.",
        ),
    ],
)
def test_registry_rejects_zone_carrying_endpoint_before_fetch(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    value: object,
    message: str,
) -> None:
    registry = ProviderRegistry()
    _EngineModule.events = []
    handle = registry.register(
        "test_provider",
        stub_packaged_catalogue_artifact("test_provider"),
        engine_provider_module=_EngineModule,
    )

    with pytest.raises(InvalidObservationRequestError) as exc_info:
        handle.observations(
            stations="station-1",
            products="level",
            start=value,
            end="2026-01-02",
            on_issue="ignore",
        )

    assert str(exc_info.value) == message
    assert _EngineModule.events == []


def test_registry_engine_module_warns_for_accumulated_issue(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    handle = registry.register(
        "test_provider",
        stub_packaged_catalogue_artifact("test_provider"),
        engine_provider_module=_EngineModule,
    )

    with pytest.warns(RuntimeWarning, match="engine warning"):
        handle.observations(
            stations="station-1",
            products="level",
            start="2026-01-01",
            end="2026-01-02",
            on_issue="warn",
        )


def test_registry_engine_module_raises_for_accumulated_issue(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    handle = registry.register(
        "test_provider",
        stub_packaged_catalogue_artifact("test_provider"),
        engine_provider_module=_EngineModule,
    )

    with pytest.raises(IssuePolicyError):
        handle.observations(
            stations="station-1",
            products="level",
            start="2026-01-01",
            end="2026-01-02",
            on_issue="raise",
        )


def test_registry_rejects_both_module_registration_modes(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("test_provider")

    with pytest.raises(
        FatalContractError,
        match="Register either provider_module or engine_provider_module, not both",
    ):
        registry.register(
            "test_provider",
            artifact,
            provider_module=_EngineModule,
            engine_provider_module=_EngineModule,
        )


def test_registry_register_artifact_only_remains_back_compatible(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")

    handle = registry.register("stub_provider", artifact)

    assert handle._module is None
    assert handle.info() == ProviderInfo.from_row(artifact.provider_info)


def test_registry_rejects_duplicate_provider_id(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")
    registry.register("stub_provider", artifact)

    with pytest.raises(FatalContractError):
        registry.register("stub_provider", artifact)


@pytest.mark.parametrize("provider_id", ["", "ProviderId", "BAD-Provider", "provider.id", "1provider"])
def test_registry_rejects_invalid_provider_id_format(
    provider_id: str,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")

    with pytest.raises(FatalContractError):
        registry.register(provider_id, artifact)


def test_registry_rejects_provider_id_mismatch(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")

    with pytest.raises(FatalContractError):
        registry.register("other_provider", artifact)


def test_registry_get_unknown_provider_raises_unknown_provider_error() -> None:
    registry = ProviderRegistry()

    with pytest.raises(UnknownProviderError) as exc_info:
        registry.get("missing")

    assert isinstance(exc_info.value, FatalContractError)
    assert not isinstance(exc_info.value, IssuePolicyError)


def _has_issue_policy_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, IssuePolicyError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def test_registered_runtime_info_fatal_failures_are_direct(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    artifact = stub_packaged_catalogue_artifact("stub_provider")
    bad_artifact = PackagedCatalogArtifact(
        provider_info={**artifact.provider_info, "name": 123},
        products=artifact.products,
        stations=artifact.stations,
        station_products=artifact.station_products,
    )
    handle = _ProviderHandle(
        provider_id=ProviderId("stub_provider"), _catalogue_store=MemoryCatalogueStore(bad_artifact)
    )

    with pytest.raises(ProviderInfoValidationError) as exc_info:
        handle.info()

    assert not _has_issue_policy_error(exc_info.value)


def test_registered_runtime_info_reads_packaged_artifact_row(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    registry = ProviderRegistry()
    artifact = stub_packaged_catalogue_artifact("stub_provider")

    handle = registry.register("stub_provider", artifact)

    assert handle.info() == ProviderInfo.from_row(artifact.provider_info)


def test_registered_bulk_runtime_is_bulk_and_rejects_removed_extras(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_bulk(bulk_stage_spec("zz_bulk_runtime"))
    handle = _registry.get("zz_bulk_runtime")

    assert handle._stages is None
    assert handle._store_config is not None
    assert handle._store_root == mounted.store_root
    for attribute in ("cache_status", "refresh_cache", "row_annotation_schema"):
        with pytest.raises(AttributeError, match=rf"Provider 'zz_bulk_runtime' has no attribute '{attribute}'"):
            getattr(handle, attribute)


def test_registered_runtime_info_malformed_artifact_row_raises_provider_info_validation_error(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    artifact = stub_packaged_catalogue_artifact("stub_provider")
    bad_artifact = PackagedCatalogArtifact(
        provider_info={**artifact.provider_info, "live_products": None},
        products=artifact.products,
        stations=artifact.stations,
        station_products=artifact.station_products,
    )
    handle = _ProviderHandle(
        provider_id=ProviderId("stub_provider"), _catalogue_store=MemoryCatalogueStore(bad_artifact)
    )

    with pytest.raises(ProviderInfoValidationError):
        handle.info()


def _unimplemented_module():
    from types import SimpleNamespace

    def _fail():
        raise NotImplementedError

    return SimpleNamespace(products=_fail, stations=_fail, station_products=_fail)


def test_registered_runtime_products_reads_artifact_not_provider_module(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    module = _unimplemented_module()
    with pytest.raises(NotImplementedError):
        module.products()

    cat_dir = synthetic_provider.catalogue_dir(catalogue_only_spec("zz_reg_mod"))
    artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
    handle = ProviderRegistry().register("zz_reg_mod", artifact, provider_module=module)
    result = handle.products()

    pl_testing.assert_frame_equal(result.data, artifact.products, check_exact=True)
    assert result.issues == ()


def test_registered_runtime_stations_reads_artifact_not_provider_module(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    module = _unimplemented_module()
    with pytest.raises(NotImplementedError):
        module.stations()

    cat_dir = synthetic_provider.catalogue_dir(catalogue_only_spec("zz_reg_mod"))
    artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
    handle = ProviderRegistry().register("zz_reg_mod", artifact, provider_module=module)
    result = handle.stations()

    pl_testing.assert_frame_equal(result.data, artifact.stations, check_exact=True)
    assert result.issues == ()


def test_registered_runtime_station_products_reads_artifact_not_provider_module(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    module = _unimplemented_module()
    with pytest.raises(NotImplementedError):
        module.station_products()

    cat_dir = synthetic_provider.catalogue_dir(catalogue_only_spec("zz_reg_mod"))
    artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
    handle = ProviderRegistry().register("zz_reg_mod", artifact, provider_module=module)
    result = handle.station_products()

    pl_testing.assert_frame_equal(result.data, artifact.station_products, check_exact=True)
    assert result.issues == ()


def test_registered_runtime_catalogue_methods_have_registered_provider_provenance(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from hashlib import sha256

    mounted = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_reg_prov"), registry=ProviderRegistry())
    expected_sha = sha256((mounted.catalogue_dir / "provenance.json").read_bytes()).hexdigest()
    expected = CatalogProvenance(
        source="packaged",
        provider_id=ProviderId("zz_reg_prov"),
        rivretrieve_version=rr.__version__,
        catalogue_version="2026-01-01",
        catalogue_provenance_sha256=expected_sha,
        artifact_id=None,
        artifact_path=None,
        artifact_hash=None,
        generated_at=None,
        retrieved_at=None,
        endpoints=(),
        query=None,
        response_version=None,
    )

    assert mounted.handle.products().provenance == expected
    assert mounted.handle.stations().provenance == expected
    assert mounted.handle.station_products().provenance == expected


def test_observation_result_carries_shared_acquisition_provenance(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from hashlib import sha256

    cat_dir = synthetic_provider.catalogue_dir(live_hydro_spec("test_provider"))
    shared = load_packaged_catalogue_artifact(cat_dir, on_issue="raise").acquisition_provenance
    assert shared is not None
    base_stub = stub_packaged_catalogue_artifact("test_provider")
    artifact = PackagedCatalogArtifact(
        provider_info={**base_stub.provider_info, "license": None, "citation": None},
        products=base_stub.products,
        stations=base_stub.stations,
        station_products=base_stub.station_products,
        acquisition_provenance=shared,
    )
    registry = ProviderRegistry()
    handle = registry.register("test_provider", artifact, engine_provider_module=_EngineModule)

    result = handle.observations(
        stations="station-1",
        products="level",
        start="2026-01-01",
        end="2026-01-02",
        on_issue="ignore",
    )

    expected_sha = sha256((shared.header.model_dump_json() + "\n").encode()).hexdigest()
    assert result.provenance.catalogue_provenance_sha256 == expected_sha
    assert result.data.columns == [
        "time",
        "time_zone",
        "station_id",
        "product_id",
        "series_id",
        "facts_id",
        "quantity",
        "source_unit",
        "unit",
        "value",
    ]


@pytest.mark.parametrize(
    ("license_text", "citation_text", "expected_issues"),
    [
        ("Open Licence 1.0", "Synthetic Agency (2026)", set()),
        ("Open Licence 1.0", None, {"provenance.citation_not_established"}),
        (None, "Synthetic Agency (2026)", {"provenance.license_not_established"}),
        (None, None, {"provenance.license_not_established", "provenance.citation_not_established"}),
    ],
)
def test_registry_terms_come_from_verified_acquisition_statements(
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
    synthetic_provider: SyntheticProviderFixture,
    license_text: str | None,
    citation_text: str | None,
    expected_issues: set[str],
) -> None:
    provider_id = "zz_terms"
    cat_dir = synthetic_provider.catalogue_dir(
        live_hydro_spec(provider_id, license_text=license_text, citation_text=citation_text)
    )
    loaded = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
    base = stub_packaged_catalogue_artifact(provider_id)
    artifact = PackagedCatalogArtifact(
        provider_info={
            **base.provider_info,
            "license": loaded.provider_info["license"],
            "citation": loaded.provider_info["citation"],
        },
        products=base.products,
        stations=base.stations,
        station_products=base.station_products,
        acquisition_provenance=loaded.acquisition_provenance,
    )
    handle = ProviderRegistry().register(provider_id, artifact, engine_provider_module=_InfoOnlyEngineModule)
    result = handle.observations(
        stations="station-1", products="level", start="2026-01-01", end="2026-01-02", on_issue="ignore"
    )
    assert result.provenance.license == license_text
    assert result.provenance.citation == citation_text
    assert {issue.code for issue in result.issues} == expected_issues
