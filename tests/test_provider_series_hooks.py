from __future__ import annotations

from datetime import UTC, datetime
from types import MappingProxyType

import polars as pl
import polars.testing as pl_testing
import pytest

from rivretrieve._internal.engine import (
    Instant,
    Payload,
    ProductConfig,
    ProviderConfig,
    RowsSchema,
    SourceCallOrigin,
    SourceCoordinates,
    Unit,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    WithIssues,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import (
    NATIVE_SCHEMA,
    MappedAnnotationColumns,
    MappedNativeSeries,
    SeriesMapping,
    UnsupportedSourceStructureError,
    build_native_frame,
    build_rows_frame,
    parse_mapped_group,
    parse_mapped_series,
)
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
)
from rivretrieve._internal.source_series import OutcomeStatus


def _config() -> ProviderConfig:
    return ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("discharge"): ProductConfig(SourceCoordinates("q"), Unit.M3_S, Instant()),
        },
    )


def _payload(station: str = "s1") -> Payload:
    return Payload(
        source_coordinates=SourceCoordinates("q"),
        station_products=((station, ProductId("discharge")),),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 2, 0, 0)),
        ),
        content=b"{}",
        origin=SourceCallOrigin(
            url="https://example.invalid/data",
            request_parameters=MappingProxyType({}),
            status_code=200,
            content_type="application/json",
            source_path="/data",
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            retrieved_at=datetime(2026, 1, 2, 0, 0, tzinfo=UTC),
        ),
        prerequisite_calls=(),
    )


def _mapping(*, variant: str | None = None) -> SeriesMapping:
    return SeriesMapping(
        namespace="test_ns",
        published_id="Q",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        variant=variant,
        evidence=("test evidence",),
    )


def _schema() -> AnnotationSchema:
    return AnnotationSchema(
        schema_id="test_provider.obs",
        provider_id="test_provider",
        scope=AnnotationScope.OBSERVATION,
        fields=(AnnotationField(name="flag", dtype="String", description="Quality flag."),),
    )


def test_series_mapping_optional_variant_and_coverage_hook() -> None:
    mapping = _mapping(variant="validated")
    series = mapping.source_series("test_provider", "s1", "discharge")
    assert series.variant == "validated"

    default_series = _mapping().source_series("test_provider", "s1", "discharge")
    assert default_series.variant is None

    frame = pl.DataFrame(
        {
            "station_id": ["s1"],
            "product_id": ["discharge"],
            "time": [datetime(2026, 1, 1, 12, 0)],
            "value": [4.2],
            "time_zone": ["+00:00"],
        },
        schema=NATIVE_SCHEMA,
    )
    parsed = parse_mapped_series(
        _payload("s1"),
        _config(),
        provider="test_provider",
        mappings={"discharge": mapping},
        native_parse=lambda _p, _c: WithIssues(frame),
        coverage="observations",
    )
    assert parsed.series[0].variant == "validated"
    assert parsed.outcomes[0].coverage == "observations"


def test_parse_mapped_series_and_group_annotation_return_channel() -> None:
    schema = _schema()
    mapping = _mapping()
    frame = pl.DataFrame(
        {
            "station_id": ["s1", "s1"],
            "product_id": ["discharge", "discharge"],
            "time": [datetime(2026, 1, 1, 12, 0), datetime(2026, 1, 1, 13, 0)],
            "value": [1.0, 2.0],
            "time_zone": ["+00:00", "+00:00"],
        },
        schema=NATIVE_SCHEMA,
    )

    parsed = parse_mapped_series(
        _payload("s1"),
        _config(),
        provider="test_provider",
        mappings={"discharge": mapping},
        native_parse=lambda _p, _c: WithIssues(
            MappedNativeSeries(
                rows=frame,
                annotations=MappedAnnotationColumns(schema=schema, columns={"flag": ["ok", "est"]}),
            )
        ),
    )
    assert schema.schema_id in parsed.annotations.observation_tables
    table = parsed.annotations.observation_tables[schema.schema_id]
    assert table.measurement_indices == (0, 1)
    assert table.rows["flag"].to_list() == ["ok", "est"]

    empty_parsed = parse_mapped_series(
        _payload("s1"),
        _config(),
        provider="test_provider",
        mappings={"discharge": mapping},
        native_parse=lambda _p, _c: WithIssues(
            MappedNativeSeries(
                rows=pl.DataFrame(schema=NATIVE_SCHEMA),
                annotations=MappedAnnotationColumns(schema=schema, columns={"flag": []}),
            )
        ),
    )
    assert empty_parsed.annotations == AnnotationBundle.empty()

    failed_parsed = parse_mapped_series(
        _payload("s1"),
        _config(),
        provider="test_provider",
        mappings={"discharge": mapping},
        native_parse=lambda _p, _c: (_ for _ in ()).throw(UnsupportedSourceStructureError("bad")),
    )
    assert failed_parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert failed_parsed.annotations == AnnotationBundle.empty()

    with pytest.raises(FatalContractError, match="length mismatch"):
        parse_mapped_series(
            _payload("s1"),
            _config(),
            provider="test_provider",
            mappings={"discharge": mapping},
            native_parse=lambda _p, _c: WithIssues(
                MappedNativeSeries(
                    rows=frame,
                    annotations=MappedAnnotationColumns(schema=schema, columns={"flag": ["only_one"]}),
                )
            ),
        )

    p1 = _payload("s1")
    p2 = _payload("s2")
    key1 = ("s1", ProductId("discharge"))
    key2 = ("s2", ProductId("discharge"))
    grouped = parse_mapped_group(
        p1,
        {key1: p1, key2: p2},
        _config(),
        provider="test_provider",
        mappings={"discharge": mapping},
        native_parse_group=lambda _p, _m, _c: {
            key1: WithIssues(
                MappedNativeSeries(
                    rows=frame,
                    annotations=MappedAnnotationColumns(schema=schema, columns={"flag": ["a", "b"]}),
                )
            ),
            key2: WithIssues(
                MappedNativeSeries(
                    rows=pl.DataFrame(schema=NATIVE_SCHEMA),
                    annotations=MappedAnnotationColumns(schema=schema, columns={"flag": []}),
                )
            ),
        },
        coverage="observations",
    )
    assert grouped[key1].outcomes[0].coverage == "observations"
    assert grouped[key1].annotations.observation_tables[schema.schema_id].rows["flag"].to_list() == ["a", "b"]
    assert grouped[key2].annotations == AnnotationBundle.empty()


def test_parse_mapped_series_merges_annotations_across_multiple_products_with_offsets() -> None:
    schema = _schema()
    multi_config = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("discharge"): ProductConfig(SourceCoordinates("q"), Unit.M3_S, Instant()),
            ProductId("stage"): ProductConfig(SourceCoordinates("h"), Unit.M, Instant()),
        },
    )
    multi_payload = Payload(
        source_coordinates=SourceCoordinates("multi"),
        station_products=(("s1", ProductId("discharge")), ("s1", ProductId("stage"))),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 2, 0, 0)),
        ),
        content=b"{}",
        origin=SourceCallOrigin(
            url="https://example.invalid/data",
            request_parameters=MappingProxyType({}),
            status_code=200,
            content_type="application/json",
            source_path="/data",
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            retrieved_at=datetime(2026, 1, 2, 0, 0, tzinfo=UTC),
        ),
        prerequisite_calls=(),
    )
    mappings = {
        "discharge": _mapping(),
        "stage": SeriesMapping(
            namespace="test_ns_stage",
            published_id="H",
            quantity="stage",
            source_unit="m",
            normalized_unit="m",
            evidence=("test evidence",),
        ),
    }

    def _native(tagged: Payload, _cfg: ProviderConfig) -> WithIssues[pl.DataFrame | MappedNativeSeries]:
        station, product = tagged.station_products[0]
        if product == "discharge":
            return WithIssues(
                pl.DataFrame(
                    {
                        "station_id": [station, station],
                        "product_id": ["discharge", "discharge"],
                        "time": [datetime(2026, 1, 1, 12, 0), datetime(2026, 1, 1, 13, 0)],
                        "value": [1.0, 2.0],
                        "time_zone": ["+00:00", "+00:00"],
                    },
                    schema=NATIVE_SCHEMA,
                )
            )
        stage_frame = pl.DataFrame(
            {
                "station_id": [station],
                "product_id": ["stage"],
                "time": [datetime(2026, 1, 1, 12, 0)],
                "value": [0.5],
                "time_zone": ["+00:00"],
            },
            schema=NATIVE_SCHEMA,
        )
        return WithIssues(
            MappedNativeSeries(
                rows=stage_frame,
                annotations=MappedAnnotationColumns(schema=schema, columns={"flag": ["stage_ok"]}),
            )
        )

    parsed = parse_mapped_series(
        multi_payload,
        multi_config,
        provider="test_provider",
        mappings=mappings,
        native_parse=_native,
    )
    assert parsed.rows.height == 3
    table = parsed.annotations.observation_tables[schema.schema_id]
    assert table.measurement_indices == (2,)
    assert table.rows["flag"].to_list() == ["stage_ok"]


def test_build_native_frame_empty_scalar_and_columnar_inputs() -> None:
    empty = build_native_frame(
        station_id="s1",
        product_id=ProductId("discharge"),
        times=[],
        values=[],
        time_zone="+00:00",
    )
    pl_testing.assert_frame_equal(empty, pl.DataFrame(schema=NATIVE_SCHEMA))

    t1 = datetime(2026, 1, 1, 0, 0)
    t2 = datetime(2026, 1, 1, 1, 0)
    scalar_meta = build_native_frame(
        station_id="s1",
        product_id=ProductId("discharge"),
        times=[t1, t2],
        values=[1.5, None],
        time_zone="unknown",
    )
    expected = pl.DataFrame(
        {
            "station_id": ["s1", "s1"],
            "product_id": ["discharge", "discharge"],
            "time": [t1, t2],
            "value": [1.5, None],
            "time_zone": ["unknown", "unknown"],
        },
        schema=NATIVE_SCHEMA,
    )
    pl_testing.assert_frame_equal(scalar_meta, expected)

    series_meta = build_native_frame(
        station_id=pl.Series("station_id", ["s1", "s2"], dtype=pl.String),
        product_id=["discharge", "stage"],
        times=pl.Series("time", [t1, t2], dtype=pl.Datetime("us")),
        values=pl.Series("value", [1.5, 2.5], dtype=pl.Float64),
        time_zone=["+01:00", "+02:00"],
    )
    expected_series = pl.DataFrame(
        {
            "station_id": ["s1", "s2"],
            "product_id": ["discharge", "stage"],
            "time": [t1, t2],
            "value": [1.5, 2.5],
            "time_zone": ["+01:00", "+02:00"],
        },
        schema=NATIVE_SCHEMA,
    )
    pl_testing.assert_frame_equal(series_meta, expected_series)

    with pytest.raises(pl.exceptions.ShapeError):
        build_native_frame(
            station_id="s1",
            product_id="discharge",
            times=[t1, t2],
            values=[1.5],
            time_zone="+00:00",
        )


def test_build_rows_frame_empty_scalar_and_nullable_source_unit() -> None:
    empty = build_rows_frame(
        station_id="s1",
        product_id="discharge",
        times=[],
        values=[],
        time_zone="+00:00",
        series_id="ser1",
        facts_id="f1",
        source_unit="m3/s",
    )
    pl_testing.assert_frame_equal(empty, pl.DataFrame(schema=RowsSchema.polars_schema))

    t1 = datetime(2026, 1, 1, 0, 0)
    t2 = datetime(2026, 1, 1, 1, 0)
    frame = build_rows_frame(
        station_id="s1",
        product_id=ProductId("discharge"),
        times=[t1, t2],
        values=[None, 3.25],
        time_zone=["+01:00", "+02:00"],
        series_id="ser1",
        facts_id=["f1", "f2"],
        source_unit=None,
    )
    expected = pl.DataFrame(
        {
            "station_id": ["s1", "s1"],
            "product_id": ["discharge", "discharge"],
            "time": [t1, t2],
            "value": [None, 3.25],
            "time_zone": ["+01:00", "+02:00"],
            "series_id": ["ser1", "ser1"],
            "facts_id": ["f1", "f2"],
            "source_unit": [None, None],
        },
        schema=RowsSchema.polars_schema,
    )
    pl_testing.assert_frame_equal(frame, expected)
