"""Candidate source series listed by the Panama Canal Authority's AQUARIUS WebPortal.

The series part of this catalogue is provisional. A series name selects a
candidate but establishes nothing about it: only the quantity is known, from
the portal's ``ParameterName``. Units, cadence, statistics, time labels and
stage reference levels stay unestablished.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import PRODUCT_CATALOG_SCHEMA, ProductCatalog
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, known, stable_id

from .plugin import PROVIDER_ID

SERIES_NAMESPACE = "AQUARIUS.DisplayText"
_LISTING_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.portal_series_lists"

# Spot measurements, and the monthly and annual extremes, are outside the provider's scope.
_FIELD_VISITS = "Field Visits"
_EXTREME_PREFIXES = ("Qmax_", "Qmin_")

SERIES_SCHEMA = pl.Schema(
    {"station_id": pl.String, "product_id": pl.String, "ParameterName": pl.String, "DisplayText": pl.String}
)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One provisional product: a river quantity as the portal files it."""

    product_id: str
    parameter_name: str
    quantity: Literal["discharge", "stage", "temperature"]
    observed_property: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec("discharge", "Discharge", "discharge", "discharge"),
    ProductSpec("stage", "Height of Gauge (River Stage)", "stage", "stage"),
    ProductSpec("water_temperature", "Temperature of Water", "temperature", "water_temperature"),
)
_PRODUCT_BY_PARAMETER = {spec.parameter_name: spec for spec in PRODUCT_SPECS}


def candidate_series(series_lists: Mapping[str, Sequence[Mapping[str, Any]]]) -> pl.DataFrame:
    """Select the in-scope candidates from each gauge's series list, keeping ``DisplayText`` exact."""
    rows: list[dict[str, str]] = []
    for station_id, entries in sorted(series_lists.items()):
        for entry in entries:
            values = [entry.get(name) for name in ("LocationIdentifier", "ParameterName", "Id", "DisplayText")]
            if any(not isinstance(value, str) or not value for value in values):
                raise FatalContractError(f"{PROVIDER_ID} series list for {station_id} has an incomplete entry")
            listed_station, parameter, identifier, display_text = (str(value) for value in values)
            if listed_station != station_id:
                raise FatalContractError(
                    f"{PROVIDER_ID} series list for {station_id} contains a series of {listed_station}"
                )
            spec = _PRODUCT_BY_PARAMETER.get(parameter)
            if spec is None or identifier == _FIELD_VISITS or identifier.startswith(_EXTREME_PREFIXES):
                continue
            rows.append(
                {
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "ParameterName": parameter,
                    "DisplayText": display_text,
                }
            )
    frame = pl.DataFrame(rows, schema=SERIES_SCHEMA).sort("station_id", "product_id", "DisplayText")
    if frame["DisplayText"].n_unique() != frame.height:
        raise FatalContractError(f"{PROVIDER_ID} series lists repeat a DisplayText")
    if missing := sorted(set(series_lists) - set(frame["station_id"])):
        raise FatalContractError(f"{PROVIDER_ID} gauges without a candidate series: {missing}")
    return frame


def physical_facts(spec: ProductSpec) -> PhysicalFacts:
    """State the listed quantity and leave every other physical fact unestablished."""
    facts = PhysicalFacts(facts_id="unidentified", quantity=known(spec.quantity, _LISTING_EVIDENCE))
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def catalogue_products() -> ProductCatalog:
    """Build the provisional product table."""
    rows = [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.parameter_name,
            observed_property=spec.observed_property,
            unit="unknown",
        )
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def describe_series(series: pl.DataFrame) -> SourceDescriptions:
    """Describe each candidate separately, so parallel sensors stay distinct."""
    facts = {spec.product_id: physical_facts(spec) for spec in PRODUCT_SPECS}
    return SourceDescriptions(
        provider_id=str(PROVIDER_ID),
        descriptions=tuple(
            SourceDescription(
                product_id=row["product_id"],
                station_id=row["station_id"],
                native_coordinate=row["DisplayText"],
                identity=SourceIdentity(
                    namespace=SERIES_NAMESPACE,
                    published_id=row["DisplayText"],
                    origin="catalogue",
                    evidence=(_LISTING_EVIDENCE,),
                ),
                variant=row["DisplayText"],
                facts=(facts[row["product_id"]],),
            )
            for row in series.iter_rows(named=True)
        ),
    )
