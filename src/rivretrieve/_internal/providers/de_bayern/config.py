"""Germany (Bavaria) LfU GKD Bayern (``de_bayern``) runtime config, window declarations, and route loader."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import MappingProxyType

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bayern.series import (
    PRODUCT_SPECS,
    DailyStatKind,
    ProductSpec,
    ResolutionKind,
    ThemeName,
)

GKD_BASE_URL = "https://www.gkd.bayern.de/de/fluesse"
GKD_SERVICE_ID = "de_bayern.gkd"

_STATION_ID_RE = re.compile(r"^[0-9]{8}$")
_VALID_THEMES: frozenset[str] = frozenset({"abfluss", "wasserstand", "wassertemperatur"})
_VALID_RESOLUTIONS: frozenset[str] = frozenset({"daily", "subdaily"})
_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "cm": Unit.CM,
    "degC": Unit.DEG_C,
}


def validate_station_id(station_id: str) -> str:
    """Validate that a ``de_bayern`` station identifier is an 8-digit ASCII numeric code."""
    if not isinstance(station_id, str) or not _STATION_ID_RE.match(station_id):
        raise FatalContractError(f"de_bayern station_id must be an 8-digit code, got {station_id!r}")
    return station_id


@dataclass(frozen=True, slots=True)
class DeBayernStationCodeEntry:
    """Per-station packaged routing slugs and ``de_bayern.series`` attributes."""

    abfluss_slug: str | None
    wasserstand_slug: str | None
    wassertemperatur_slug: str | None
    is_virtual_gauge: bool
    operator: str | None

    def slug_for_theme(self, theme: ThemeName) -> str | None:
        if theme == "abfluss":
            return self.abfluss_slug
        if theme == "wasserstand":
            return self.wasserstand_slug
        return self.wassertemperatur_slug


@dataclass(frozen=True, slots=True)
class DeBayernProductCoordinates:
    """Product-level route coordinates for one ``de_bayern`` observation product."""

    theme: ThemeName
    resolution: ResolutionKind
    daily_statistic: DailyStatKind | None = None

    def __post_init__(self) -> None:
        if self.theme not in _VALID_THEMES:
            raise ValueError(f"Unsupported de_bayern theme: {self.theme!r}")
        if self.resolution not in _VALID_RESOLUTIONS:
            raise ValueError(f"Unsupported de_bayern resolution: {self.resolution!r}")
        if self.resolution == "daily" and self.daily_statistic not in {"mean", "max", "min"}:
            raise ValueError(f"Daily de_bayern coordinates require daily_statistic, got {self.daily_statistic!r}")
        if self.resolution == "subdaily" and self.daily_statistic is not None:
            raise ValueError(f"Sub-daily de_bayern coordinates forbid daily_statistic, got {self.daily_statistic!r}")


@dataclass(frozen=True, slots=True)
class DeBayernRouteCoordinates:
    """Source-call route coordinates shared by all products served by one HTML table response."""

    theme: ThemeName
    resolution: ResolutionKind

    def __post_init__(self) -> None:
        if self.theme not in _VALID_THEMES:
            raise ValueError(f"Unsupported de_bayern theme: {self.theme!r}")
        if self.resolution not in _VALID_RESOLUTIONS:
            raise ValueError(f"Unsupported de_bayern resolution: {self.resolution!r}")


def _optional_slug(item: Mapping[str, object], key: str, station_id: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or "/" not in value or not value.endswith(f"-{station_id}"):
        raise FatalContractError(f"de_bayern station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def _optional_non_empty_str(item: Mapping[str, object], key: str, station_id: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"de_bayern station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def load_station_codes(catalogue_dir: Path) -> Mapping[str, DeBayernStationCodeEntry]:
    """Verify ``station_codes.json`` against ``croissant.json`` SHA-256 and load per-station entries."""
    descriptor_path = catalogue_dir / "croissant.json"
    try:
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"de_bayern croissant.json unreadable: {exc}") from exc
    if not isinstance(descriptor, dict) or not isinstance(descriptor.get("distribution"), list):
        raise FatalContractError("de_bayern croissant.json must decode to an object with a 'distribution' list")
    entries = {
        entry.get("contentUrl"): entry
        for entry in descriptor["distribution"]
        if isinstance(entry, dict) and isinstance(entry.get("contentUrl"), str)
    }
    file_entry = entries.get("station_codes.json")
    expected_digest = file_entry.get("sha256") if file_entry is not None else None
    if not isinstance(expected_digest, str) or not expected_digest:
        raise FatalContractError("de_bayern catalogue descriptor lacks station_codes.json digest")

    try:
        payload = (catalogue_dir / "station_codes.json").read_bytes()
    except OSError as exc:
        raise FatalContractError(f"de_bayern station_codes.json unreadable: {exc}") from exc
    actual_digest = hashlib.sha256(payload).hexdigest()
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"de_bayern station_codes.json checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )

    try:
        decoded = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"de_bayern station_codes.json invalid JSON: {exc}") from exc
    if not isinstance(decoded, dict) or not decoded:
        raise FatalContractError("de_bayern station_codes.json must decode to a non-empty JSON object")

    parsed: dict[str, DeBayernStationCodeEntry] = {}
    for station_id, raw_item in decoded.items():
        if not isinstance(station_id, str) or not _STATION_ID_RE.match(station_id) or not isinstance(raw_item, dict):
            raise FatalContractError(f"de_bayern station_codes.json invalid entry for {station_id!r}")
        raw_virtual = raw_item.get("is_virtual_gauge")
        if type(raw_virtual) is not bool:
            raise FatalContractError(
                f"de_bayern station_codes.json {station_id!r} invalid 'is_virtual_gauge': {raw_virtual!r}"
            )
        parsed[station_id] = DeBayernStationCodeEntry(
            abfluss_slug=_optional_slug(raw_item, "abfluss_slug", station_id),
            wasserstand_slug=_optional_slug(raw_item, "wasserstand_slug", station_id),
            wassertemperatur_slug=_optional_slug(raw_item, "wassertemperatur_slug", station_id),
            is_virtual_gauge=raw_virtual,
            operator=_optional_non_empty_str(raw_item, "operator", station_id),
        )
    return MappingProxyType(parsed)


def _product_config(spec: ProductSpec) -> ProductConfig:
    semantics = (
        Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
        if spec.resolution == "daily"
        else UnknownTemporalSupport()
    )
    return ProductConfig(
        coordinates=SourceCoordinates(
            DeBayernProductCoordinates(
                theme=spec.theme,
                resolution=spec.resolution,
                daily_statistic=spec.daily_statistic,
            )
        ),
        unit=_UNITS[spec.normalized_unit],
        semantics=semantics,
    )


_CONFIG = ProviderConfig(
    zone=ZoneValue("unknown"),
    products={ProductId(spec.product_id): _product_config(spec) for spec in PRODUCT_SPECS},
)

# Daily tables (/jahreswerte/tabelle) verified complete across 5-year (1,826 rows) and
# 10-year (3,653 rows) spans with zero row cap; 5-year chunks keep responses ~250-300 KB.
_DAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("n-year-chunk"),
    rendering=WindowRenderingVocabulary.YEAR,
    stop_convention=StopConvention.INCLUSIVE,
    size=5,
    fetch_padding=timedelta(0),
)

# Sub-daily tables (/messwerte/tabelle) render MEZ-filtered dates in MESZ (+1 h in summer),
# so each 31-day chunk extends rendered start backward by 1 day while keeping disjoint bounds.
_SUBDAILY_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=31,
    start_extension=timedelta(days=1),
    fetch_padding=timedelta(0),
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(
    {
        ProductId(spec.product_id): _DAILY_WINDOW if spec.resolution == "daily" else _SUBDAILY_WINDOW
        for spec in PRODUCT_SPECS
    }
)


def config() -> ProviderConfig:
    """Return Bavaria LfU GKD Bayern (``de_bayern``) configured observation products."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return per-product windowing contracts for GKD Bayern daily and sub-daily tables."""
    return _WINDOW_DECLARATIONS


__all__ = [
    "GKD_BASE_URL",
    "GKD_SERVICE_ID",
    "DeBayernProductCoordinates",
    "DeBayernRouteCoordinates",
    "DeBayernStationCodeEntry",
    "config",
    "load_station_codes",
    "validate_station_id",
    "window_declarations",
]
