"""Published Iceland IMO WISKI Web X (``is_imo``) series identities and established Step 3 physical facts.

All 11 admitted products carry established ``quantity``, ``source_unit``,
``normalized_unit``, ``Admission`` conversion, and ``time_zone="+00:00"``
(backed by ``config/config.json`` ``unify.ts.dataFetch.timezone = "UTC"``,
UTC filter Parquet bounds, and strictly monotonic ``<i8`` Unix epoch seconds
verified across Iceland's 1968 timezone transition).

Following the KISTERS WISKI ``be_wal`` (``05-*.Complet``) precedent:
- ``frequency``, ``statistic``, ``temporal_support``, ``day_definition``, and
  ``timestamp_anchor`` remain ``not_established`` (and ``label_time=None``),
  because single IMO Zarr streams mix daily, irregular chart-breakpoint,
  hourly, and 1–15 minute intervals with ``ts_spacing=null``,
  ``ts_aggregations=null``, ``ts_value_type=null``, and ``statistic_labels=[]``.
- ``vertical_reference`` and ``vertical_datum`` remain ``not_established`` on
  all 8 stage products, because published heights mix local staff-gauge zero
  with sea-level heights (and shift mid-record on ``V89``) while
  ``station_height_value`` is null everywhere.
- Distinct streams are kept strictly separate via ``SourceSeries.variant``:
  ``station`` / ``site`` on discharge, ``compiled`` + 7 ``sensor_*`` variants
  on stage (preserving ``source_unit="cm"`` with ``×0.01`` Admission to ``m``
  on raw sensors), and ``None`` on water temperature.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import polars as pl

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import SeriesMapping, UnsupportedSourceStructureError
from rivretrieve._internal.source_series import (
    Admission,
    SourceSeries,
    admission,
)

from .plugin import PROVIDER_ID

IMO_SERIES_NAMESPACE = f"{PROVIDER_ID}.wiskiweb.series"

EXCLUDED_NON_RIVER_STATIONS: frozenset[str] = frozenset(
    {
        "V459",  # Kleifarvatn; Syðri-Stapi (Lake Kleifarvatn)
        "V416",  # Jökulsárlón II (Jökulsárlón glacial lagoon)
    }
)


def validate_station_id(station: str) -> str:
    """Validate and return a canonical non-blank ASCII IMO ``station_no``."""
    if (
        not isinstance(station, str)
        or not station
        or not station.isascii()
        or station.strip() != station
        or any(ch in "/?#" or ch.isspace() for ch in station)
    ):
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a canonical nonblank ASCII identifier: {station!r}")
    return station


_SERIES_EVIDENCE = (
    f"catalogue:{PROVIDER_ID}:source.product.wiski_series",
    f"catalogue:{PROVIDER_ID}:source.series.fields",
    f"catalogue:{PROVIDER_ID}:source.series.temporal_semantics",
)
_IDENTITY_EVIDENCE = (
    f"catalogue:{PROVIDER_ID}:source.product.wiski_series",
    f"catalogue:{PROVIDER_ID}:source.series.fields",
)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Native IMO WISKI Web X mapping and verified Step 3 physical contract for one product."""

    product_id: str
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: Literal["m³/s", "m", "cm", "°C"]
    normalized_unit: Literal["m3/s", "m", "cm", "degC"]
    stationparameter_name: str
    ts_shortname: str
    native_id: str
    variant: str | None
    available_reason: str
    unavailable_reason: str

    @property
    def status_column(self) -> str:
        return f"status_{self.product_id}"

    @property
    def start_column(self) -> str:
        return f"start_{self.product_id}"

    @property
    def end_column(self) -> str:
        return f"end_{self.product_id}"

    def series_mapping(self) -> SeriesMapping:
        """Build verified Step 3 ``SeriesMapping`` shared between catalogue publication and parsing."""
        return SeriesMapping(
            namespace=IMO_SERIES_NAMESPACE,
            published_id=self.native_id,
            quantity=self.quantity,
            source_unit=self.source_unit,
            normalized_unit=self.normalized_unit,
            frequency=None,
            statistic=None,
            time_zone="+00:00",
            evidence=_SERIES_EVIDENCE,
            identity_evidence=_IDENTITY_EVIDENCE,
            temporal_support=None,
            day_definition=None,
            timestamp_anchor=None,
            vertical_reference=None,
            vertical_datum=None,
            label_time=None,
            variant=self.variant,
        )


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="Q_U_FULL_STATION",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        stationparameter_name="Q.U",
        ts_shortname="Cmd_U_FULL_STATION",
        native_id="Q.U/Cmd_U_FULL_STATION",
        variant="station",
        available_reason="Non-null published record bounds in retained IMO surface_water_discharge.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_discharge.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="Q_U_FULL_SITE",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        stationparameter_name="Q.U",
        ts_shortname="Cmd_U_FULL_SITE",
        native_id="Q.U/Cmd_U_FULL_SITE",
        variant="site",
        available_reason="Non-null published site-level discharge bounds in retained IMO surface_water_discharge.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_discharge.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_U_FULL_STATION",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        stationparameter_name="W.U",
        ts_shortname="Cmd_U_FULL_STATION",
        native_id="W.U/Cmd_U_FULL_STATION",
        variant="compiled",
        available_reason="Non-null compiled stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_BR_S",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_BR_S",
        native_id="W/Cmd_L_BR_S",
        variant="sensor_br_s",
        available_reason="Non-null raw stilling-well sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S",
        native_id="W/Cmd_L_LB_S",
        variant="sensor_lb_s",
        available_reason="Non-null raw air-bubbler sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S1",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S1",
        native_id="W/Cmd_L_LB_S1",
        variant="sensor_lb_s1",
        available_reason="Non-null raw air-bubbler sensor 1 stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S2",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S2",
        native_id="W/Cmd_L_LB_S2",
        variant="sensor_lb_s2",
        available_reason="Non-null raw air-bubbler sensor 2 stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_RD",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_RD",
        native_id="W/Cmd_L_RD",
        variant="sensor_rd",
        available_reason="Non-null raw radar sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_SK",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_SK",
        native_id="W/Cmd_L_SK",
        variant="sensor_sk",
        available_reason="Non-null raw pressure-sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_SK2",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        stationparameter_name="W",
        ts_shortname="Cmd_L_SK2",
        native_id="W/Cmd_L_SK2",
        variant="sensor_sk2",
        available_reason="Non-null raw secondary pressure-sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="TWATER_L",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        stationparameter_name="TWater",
        ts_shortname="Cmd_L",
        native_id="TWater/Cmd_L",
        variant=None,
        available_reason="Non-null water temperature bounds in retained IMO surface_water_temperature.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_temperature.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPECS_BY_PAIR: dict[tuple[str, str], ProductSpec] = {
    (spec.stationparameter_name, spec.ts_shortname): spec for spec in PRODUCT_SPECS
}


def spec_for_product(product_id: str) -> ProductSpec:
    """Return the verified ``ProductSpec`` for ``product_id``, or raise ``UnsupportedSourceStructureError``."""
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise UnsupportedSourceStructureError(f"Unknown {PROVIDER_ID} product_id: {product_id!r}")
    return spec


def catalogue_product_rows() -> list[dict[str, object]]:
    """Project all 11 admitted ``SeriesMapping`` facts into canonical ``products.parquet`` rows."""
    return [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.native_id,
            spec.series_mapping().physical_facts(),
        )
        for spec in PRODUCT_SPECS
    ]


def describe_catalogue_series(station_products: pl.DataFrame) -> SourceDescriptions:
    """Build explicit ``SourceDescriptions`` preserving ``variant`` across all 11 ``is_imo`` products.

    Constructs ``SourceDescription(..., variant=mapping.variant, ...)`` explicitly
    because ``describe_mapped_products`` / ``generic_source_descriptions`` do not
    forward ``SeriesMapping.variant``.
    """
    grouped: dict[str, list[str]] = {}
    for row in station_products.select("station_id", "product_id").iter_rows(named=True):
        grouped.setdefault(str(row["product_id"]), []).append(str(row["station_id"]))

    descriptions: list[SourceDescription] = []
    for product_id in sorted(grouped):
        spec = SPECS_BY_PRODUCT_ID.get(product_id)
        if spec is None:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id in station_products: {product_id!r}")
        mapping = spec.series_mapping()
        identity = mapping.identity()
        facts = mapping.physical_facts()
        descriptions.append(
            SourceDescription(
                product_id=ProductId(spec.product_id),
                station_ids=tuple(sorted(set(grouped[product_id]))),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.native_id,
                identity=identity,
                variant=mapping.variant,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=tuple(descriptions))


def source_series(
    station_id: str,
    product_id: str | ProductId,
) -> SourceSeries:
    """Build the verified ``SourceSeries`` definition for ``(station_id, product_id)``."""
    clean_station = validate_station_id(station_id)
    pid = str(product_id)
    mapping = spec_for_product(pid).series_mapping()
    return mapping.source_series(str(PROVIDER_ID), clean_station, ProductId(pid))


def validate_zarr_group_attrs(attrs: Mapping[str, object]) -> None:
    """Verify IMO Zarr group ``.zattrs`` declares the supported ``['data', 'quality']`` column layout."""
    columns = attrs.get("columns")
    if columns != ["data", "quality"]:
        raise UnsupportedSourceStructureError(
            f"IMO Zarr .zattrs must declare columns ['data', 'quality'], got {columns!r}"
        )


def verify_or_classify_unit(product_id: str, observed_unit: str) -> Admission:
    """Evaluate ``Admission`` strictly against the admitted Step 3 source unit for ``product_id``.

    Blank or whitespace-only observed units raise ``UnsupportedSourceStructureError``.
    An exact match to ``spec.source_unit`` returns the product's supported ``Admission``;
    any other non-blank unit (including a same-dimension contradiction such as ``'m'`` on
    a ``'cm'`` raw sensor stream) returns ``Admission(status='unsupported', ...)`` rather
    than silently applying a mismatched conversion factor.
    """
    if not isinstance(observed_unit, str) or not observed_unit.strip():
        raise UnsupportedSourceStructureError(
            f"IMO observed unit for {product_id!r} must be a non-blank string, got {observed_unit!r}"
        )
    spec = spec_for_product(product_id)
    base_facts = spec.series_mapping().physical_facts()
    if observed_unit == spec.source_unit:
        return admission(base_facts)
    return Admission(
        status="unsupported",
        reason=(
            f"IMO observed unit {observed_unit!r} contradicts expected source unit "
            f"{spec.source_unit!r} for {product_id}"
        ),
    )


__all__ = [
    "EXCLUDED_NON_RIVER_STATIONS",
    "IMO_SERIES_NAMESPACE",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SPECS_BY_PAIR",
    "SPECS_BY_PRODUCT_ID",
    "ProductSpec",
    "catalogue_product_rows",
    "describe_catalogue_series",
    "source_series",
    "spec_for_product",
    "validate_station_id",
    "validate_zarr_group_attrs",
    "verify_or_classify_unit",
]
