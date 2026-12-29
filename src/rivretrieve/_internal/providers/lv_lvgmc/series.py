"""Published LVĢMC series identities and physical facts for ``hidro_arhiva_dati``.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue publication and live response parsing share one deterministic
contract for LVĢMC's rolling 365-day hourly archive on ``data.gov.lv``
(dataset ``hidrometeorologiskie-noverojumi``, resource
``a90de53b-e8b6-4cda-97c4-ecb86fbafc2d``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import SeriesMapping
from rivretrieve._internal.source_series import SourceSeries

from .plugin import PROVIDER_ID

NAMESPACE_ARCHIVE = f"{PROVIDER_ID}/hidro_arhiva_dati"

_STATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

_ASSOCIATION_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.associations"
_PARAMETER_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.parameter_definitions"
_TEMPORAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.temporal_semantics"
_STAGE_VERTICAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.stage_vertical_reference"


@dataclass(frozen=True, slots=True)
class LvLvgmcProductSpec:
    """Verified LVĢMC archive product mapping and physical contract."""

    product_id: Literal["stage_hourly_mean", "water_temperature_hourly_mean"]
    abbreviation: Literal["LIMEN", "WTEMD"]
    quantity: Literal["stage", "temperature"]
    source_unit: Literal["cm", "°C"]
    normalized_unit: Literal["cm", "degC"]

    def series_mapping(self) -> SeriesMapping:
        """Build the verified ``SeriesMapping`` with explicit evidence links."""
        evidence: list[str] = [_ASSOCIATION_EVIDENCE, _PARAMETER_EVIDENCE, _TEMPORAL_EVIDENCE]
        if self.quantity == "stage":
            evidence.append(_STAGE_VERTICAL_EVIDENCE)
        return SeriesMapping(
            namespace=NAMESPACE_ARCHIVE,
            published_id=self.abbreviation,
            quantity=self.quantity,
            source_unit=self.source_unit,
            normalized_unit=self.normalized_unit,
            frequency="PT1H",
            statistic="mean",
            day_definition=None,
            time_zone="+00:00",
            evidence=tuple(evidence),
            identity_evidence=(_PARAMETER_EVIDENCE, _ASSOCIATION_EVIDENCE),
            temporal_support="interval",
            timestamp_anchor="end",
            vertical_reference="gauge_zero" if self.quantity == "stage" else None,
            vertical_datum=None,
            label_time=None,
        )


PRODUCT_SPECS: tuple[LvLvgmcProductSpec, ...] = (
    LvLvgmcProductSpec(
        product_id="stage_hourly_mean",
        abbreviation="LIMEN",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
    ),
    LvLvgmcProductSpec(
        product_id="water_temperature_hourly_mean",
        abbreviation="WTEMD",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, LvLvgmcProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPECS_BY_ABBREVIATION: dict[str, LvLvgmcProductSpec] = {spec.abbreviation: spec for spec in PRODUCT_SPECS}
IN_SCOPE_ABBREVIATIONS: frozenset[str] = frozenset(SPECS_BY_ABBREVIATION)
SERIES_MAPPINGS: dict[str, SeriesMapping] = {spec.product_id: spec.series_mapping() for spec in PRODUCT_SPECS}


def validate_station_id(station_id: str) -> str:
    """Validate that a station identifier is safe for CKAN DataStore SQL predicates."""
    if not isinstance(station_id, str) or not _STATION_ID_RE.fullmatch(station_id):
        raise FatalContractError(f"{PROVIDER_ID} station_id has invalid characters: {station_id!r}")
    return station_id


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one LVĢMC station-product pair."""
    clean_station = validate_station_id(station_id)
    mapping = SERIES_MAPPINGS.get(product_id)
    if mapping is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")
    return mapping.source_series(str(PROVIDER_ID), clean_station, product_id)
