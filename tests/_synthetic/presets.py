"""Reusable declarative presets for synthetic live, bulk, and catalogue-only providers."""

from __future__ import annotations

from datetime import datetime

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Instant,
    StopConvention,
    Unit,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
)
from rivretrieve._internal.source_series import ClippingAxis
from rivretrieve._internal.time_axis import TimeAxis
from tests._synthetic.bulk import SyntheticBulkRow
from tests._synthetic.specs import (
    SyntheticCatalogueSpec,
    SyntheticProductSpec,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
)


def daily_discharge_product(
    *,
    product_id: str = "discharge_daily_mean",
    source_unit: str = "ft3/s",
    normalized_unit: str | None = None,
    time_zone: str | None = "unknown",
    published_id: str | None = "Q-daily",
    native_coordinate: str = "Q_daily",
    namespace: str | None = None,
) -> SyntheticProductSpec:
    """Daily mean discharge product with configurable native unit (default ft3/s -> m3/s)."""
    return SyntheticProductSpec(
        product_id=product_id,
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        time_zone=time_zone,
        source_unit=source_unit,
        normalized_unit=normalized_unit if normalized_unit is not None else source_unit,
        native_coordinate=native_coordinate,
        namespace=namespace,
        published_id=published_id,
        label_time="00:00",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        window=WindowDeclaration(
            granularity=WindowGranularity("date"),
            rendering=WindowRenderingVocabulary.DATE,
            stop_convention=StopConvention.INCLUSIVE,
        ),
        acquisition_axis=TimeAxis.NATIVE,
    )


def instantaneous_discharge_product(
    *,
    product_id: str = "discharge_instantaneous",
    source_unit: str = "ft3/s",
    normalized_unit: str | None = None,
    time_zone: str | None = "+00:00",
    published_id: str | None = "Q-inst",
    native_coordinate: str = "Q_inst",
    namespace: str | None = None,
) -> SyntheticProductSpec:
    """Instantaneous UTC-acquired discharge product supporting offset conversion and padding."""
    return SyntheticProductSpec(
        product_id=product_id,
        quantity="discharge",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        time_zone=time_zone,
        source_unit=source_unit,
        normalized_unit=normalized_unit if normalized_unit is not None else source_unit,
        native_coordinate=native_coordinate,
        namespace=namespace,
        published_id=published_id,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        engine_unit=Unit.FT3_S if source_unit == "ft3/s" else Unit.M3_S,
        semantics=Instant(),
        window=WindowDeclaration(
            granularity=WindowGranularity("capped-span"),
            size=365,
            rendering=WindowRenderingVocabulary.ISO_INSTANT,
            stop_convention=StopConvention.INCLUSIVE,
        ),
        acquisition_axis=TimeAxis.UTC,
    )


def daily_stage_product(
    *,
    product_id: str = "stage_daily_mean",
    source_unit: str = "m",
    normalized_unit: str = "m",
    time_zone: str | None = "+00:00",
    published_id: str | None = "H-daily",
    native_coordinate: str = "H_daily",
    namespace: str | None = None,
) -> SyntheticProductSpec:
    """Daily mean stage product in metres."""
    return SyntheticProductSpec(
        product_id=product_id,
        quantity="stage",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        time_zone=time_zone,
        source_unit=source_unit,
        normalized_unit=normalized_unit,
        native_coordinate=native_coordinate,
        namespace=namespace,
        published_id=published_id,
        label_time="00:00",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
        window=WindowDeclaration(
            granularity=WindowGranularity("date"),
            rendering=WindowRenderingVocabulary.DATE,
            stop_convention=StopConvention.INCLUSIVE,
        ),
        acquisition_axis=TimeAxis.NATIVE,
    )


def live_hydro_spec(
    provider_id: str = "zz_live",
    *,
    source_unit: str = "ft3/s",
    countries: tuple[str, ...] = ("LTU",),
    row_availability_locators: bool = False,
    license_text: str | None = None,
    citation_text: str | None = None,
) -> SyntheticCatalogueSpec:
    """Standard live provider preset with daily + instantaneous discharge across two stations."""
    daily = daily_discharge_product(
        source_unit=source_unit,
        namespace=f"{provider_id}.time_series_id",
        published_id="ts-s1-daily",
    )
    inst = instantaneous_discharge_product(
        source_unit=source_unit,
        namespace=f"{provider_id}.time_series_id",
        published_id="ts-s1-inst",
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Live Hydrology Agency",
        countries=countries,
        stations=(
            SyntheticStationSpec(
                station_id="S1",
                station_name="Alpha",
                latitude=46.2,
                longitude=7.1,
                extra_metadata={"region_code": "R1"},
            ),
            SyntheticStationSpec(
                station_id="S2", station_name="Beta", latitude=47.1, longitude=8.3, extra_metadata={"region_code": "R2"}
            ),
        ),
        products=(daily, inst),
        series=(
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id="ts-s1-daily",
                variant="ts-s1-daily",
                namespace=f"{provider_id}.time_series_id",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_instantaneous",
                published_id="ts-s1-inst",
                variant="ts-s1-inst",
                namespace=f"{provider_id}.time_series_id",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S2",
                product_id="discharge_daily_mean",
                published_id="ts-s2-current",
                variant="ts-s2-current",
                namespace=f"{provider_id}.time_series_id",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S2",
                product_id="discharge_daily_mean",
                published_id="ts-s2-ended",
                variant="ts-s2-ended",
                namespace=f"{provider_id}.time_series_id",
                origin="catalogue",
            ),
        ),
        row_availability_locators=row_availability_locators,
        license_text=license_text,
        citation_text=citation_text,
    )


def multi_variant_catalogue_spec(
    provider_id: str = "zz_variants",
    *,
    station_id: str = "S100",
    variants: tuple[str, ...] = ("raw", "validated", "pre_validated_and_validated", "most_valid"),
    countries: tuple[str, ...] = ("FRA",),
) -> SyntheticCatalogueSpec:
    """Catalogue preset with multiple named variants and per-pair Profile 3 availability locators."""
    product = instantaneous_discharge_product(
        source_unit="m3/s",
        time_zone="+00:00",
        namespace=f"{provider_id}.variant",
        published_id=None,
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Variant Hydrology Agency",
        countries=countries,
        stations=(
            SyntheticStationSpec(
                station_id=station_id,
                station_name="Variant Station",
                latitude=45.5,
                longitude=4.8,
                extra_metadata={"region_code": "R1"},
            ),
        ),
        products=(product,),
        series=tuple(
            SyntheticSeriesSpec(
                station_id=station_id,
                product_id=product.product_id,
                published_id=variant,
                variant=variant,
                namespace=f"{provider_id}.variant",
                origin="catalogue",
            )
            for variant in variants
        ),
        row_availability_locators=True,
    )


def bulk_stage_spec(
    provider_id: str = "zz_bulk",
    *,
    station_id: str = "B1",
    countries: tuple[str, ...] = ("CAN",),
    license_text: str | None = "Synthetic Open Hydrology Licence",
    citation_text: str | None = "Synthetic Bulk Hydrology Agency (2026).",
) -> SyntheticCatalogueSpec:
    """BulkStore preset offering daily stage and daily discharge."""
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Bulk Hydrology Agency",
        countries=countries,
        bulk_observations="local_compiled",
        license_text=license_text,
        citation_text=citation_text,
        stations=(
            SyntheticStationSpec(
                station_id=station_id,
                station_name="Bulk Station",
                latitude=43.5,
                longitude=-80.5,
                extra_metadata={"region_code": "ON"},
            ),
        ),
        products=(
            daily_stage_product(published_id="H", native_coordinate="H"),
            daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q", native_coordinate="Q"),
        ),
    )


def default_bulk_stage_rows(station_id: str = "B1") -> tuple[SyntheticBulkRow, ...]:
    """Sample compiled rows covering 2020-01-01 for bulk query tests."""
    return (
        SyntheticBulkRow(
            station_id=station_id,
            product_id="stage_daily_mean",
            time=datetime(2020, 1, 1),
            value=2.45,
            time_zone="+00:00",
            published_id="H",
        ),
        SyntheticBulkRow(
            station_id=station_id,
            product_id="discharge_daily_mean",
            time=datetime(2020, 1, 1),
            value=18.2,
            time_zone="+00:00",
            published_id="Q",
        ),
    )


def catalogue_only_spec(
    provider_id: str = "zz_catonly",
    *,
    countries: tuple[str, ...] = ("CHE", "DEU"),
) -> SyntheticCatalogueSpec:
    """CatalogueOnly preset with multi-country ISO-3 declaration."""
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Catalogue-Only Agency",
        countries=countries,
        stations=(
            SyntheticStationSpec(
                station_id="S1",
                station_name="Alpha",
                latitude=46.9,
                longitude=7.4,
                extra_metadata={"region_code": "R1"},
            ),
        ),
        products=(daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q"),),
    )
