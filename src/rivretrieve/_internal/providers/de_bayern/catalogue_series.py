"""Minimal Step 2 catalogue-level product and source descriptions for ``de_bayern``.

Step 2 establishes the 12 Step 1 products with their quantities and units while leaving Step 3
physical facts (``frequency``, ``statistic``, ``temporal_support``, ``timestamp_anchor``,
``time_zone``, ``day_definition``, ``vertical_reference``, ``vertical_datum``) unestablished
(``NOT_ESTABLISHED`` / ``"unknown"``) until Effort #1221 certifies them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, known, stable_id

PROVIDER_ID = "de_bayern"
_STEP1_SCOPE_EVIDENCE = "catalogue:de_bayern:source.product.download_methodology"

type QuantityKind = Literal["discharge", "stage", "temperature"]
type ThemeName = Literal["abfluss", "wasserstand", "wassertemperatur"]


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One Step 2 catalogue product entry aligned with Step 1 scope."""

    product_id: str
    theme: ThemeName
    quantity: QuantityKind
    source_unit: str
    normalized_unit: str
    native_coordinate: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec("discharge_daily_max", "abfluss", "discharge", "m3/s", "m3/s", "abfluss/jahreswerte/Maximum"),
    ProductSpec("discharge_daily_mean", "abfluss", "discharge", "m3/s", "m3/s", "abfluss/jahreswerte/Mittelwert"),
    ProductSpec("discharge_daily_min", "abfluss", "discharge", "m3/s", "m3/s", "abfluss/jahreswerte/Minimum"),
    ProductSpec("discharge_subdaily", "abfluss", "discharge", "m3/s", "m3/s", "abfluss/messwerte/Abfluss"),
    ProductSpec("stage_daily_max", "wasserstand", "stage", "cm", "cm", "wasserstand/jahreswerte/Maximum"),
    ProductSpec("stage_daily_mean", "wasserstand", "stage", "cm", "cm", "wasserstand/jahreswerte/Mittelwert"),
    ProductSpec("stage_daily_min", "wasserstand", "stage", "cm", "cm", "wasserstand/jahreswerte/Minimum"),
    ProductSpec("stage_subdaily", "wasserstand", "stage", "cm", "cm", "wasserstand/messwerte/Wasserstand"),
    ProductSpec(
        "temperature_daily_max",
        "wassertemperatur",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Maximum",
    ),
    ProductSpec(
        "temperature_daily_mean",
        "wassertemperatur",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Wassertemperatur",
    ),
    ProductSpec(
        "temperature_daily_min",
        "wassertemperatur",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Minimum",
    ),
    ProductSpec(
        "temperature_subdaily",
        "wassertemperatur",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/messwerte/Wassertemperatur",
    ),
)

PRODUCTS_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def step2_physical_facts(spec: ProductSpec) -> PhysicalFacts:
    """Return Step 2 physical facts carrying only established quantity and units."""
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=known(spec.quantity, _STEP1_SCOPE_EVIDENCE),
        source_unit=known(spec.source_unit, _STEP1_SCOPE_EVIDENCE),
        normalized_unit=spec.normalized_unit,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def catalogue_product_rows() -> list[dict[str, object]]:
    """Build canonical product rows with Step 3 physical facts left ``unknown``."""
    return [
        product_row(PROVIDER_ID, spec.product_id, spec.native_coordinate, step2_physical_facts(spec))
        for spec in PRODUCT_SPECS
    ]


def describe_catalogue(artifact: PackagedCatalogArtifact | None = None) -> SourceDescriptions:
    """Return minimal Step 2 catalogue-level source descriptions for all 12 products."""
    product_ids = (
        tuple(artifact.products["product_id"].to_list())
        if artifact is not None
        else tuple(spec.product_id for spec in PRODUCT_SPECS)
    )
    descriptions = []
    for product_id in product_ids:
        spec = PRODUCTS_BY_ID[product_id]
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=spec.native_coordinate,
                identity=SourceIdentity(
                    namespace=f"de_bayern/{spec.product_id}",
                    origin="mapping",
                    description="Step 2 catalogue product mapping; full series identity and semantics belong to Step 3",
                    evidence=(_STEP1_SCOPE_EVIDENCE,),
                ),
                facts=(step2_physical_facts(spec),),
            )
        )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=tuple(descriptions))
