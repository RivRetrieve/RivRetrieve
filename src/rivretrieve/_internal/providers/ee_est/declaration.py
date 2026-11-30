"""Provider declaration for Estonia Keskkonnaagentuur (ee_est)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


def _load_station_codes(catalogue: Path) -> Mapping[str, tuple[int, ...]]:
    """Verify and load packaged station_codes.json against croissant.json digest."""
    try:
        descriptor = json.loads((catalogue / "croissant.json").read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"ee_est catalogue descriptor unreadable: {exc}") from exc
    if not isinstance(descriptor, dict) or not isinstance(distribution := descriptor.get("distribution"), list):
        raise FatalContractError("ee_est catalogue descriptor lacks distribution list")
    entries = {
        entry["contentUrl"]: entry
        for entry in distribution
        if isinstance(entry, dict) and isinstance(entry.get("contentUrl"), str)
    }
    file_entry = entries.get("station_codes.json")
    expected_digest = file_entry.get("sha256") if file_entry is not None else None
    if not isinstance(expected_digest, str) or not expected_digest:
        raise FatalContractError("ee_est catalogue descriptor lacks station_codes.json digest")
    try:
        payload = (catalogue / "station_codes.json").read_bytes()
    except OSError as exc:
        raise FatalContractError(f"ee_est station_codes.json unreadable: {exc}") from exc
    actual_digest = hashlib.sha256(payload).hexdigest()
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"ee_est station_codes.json checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"ee_est station_codes.json invalid JSON: {exc}") from exc
    if not isinstance(decoded, dict) or not decoded:
        raise FatalContractError("ee_est station_codes.json must decode to a non-empty JSON object")
    codes: dict[str, tuple[int, ...]] = {}
    for station_id, raw_codes in decoded.items():
        if not isinstance(station_id, str) or not station_id or station_id.strip() != station_id:
            raise FatalContractError(f"ee_est station_codes.json invalid station_id: {station_id!r}")
        if not isinstance(raw_codes, list):
            raise FatalContractError(f"ee_est station_codes.json entry for {station_id!r} must be a list")
        parsed: list[int] = []
        seen: set[int] = set()
        for item in raw_codes:
            if type(item) is not int or item <= 0 or item in seen:
                raise FatalContractError(
                    f"ee_est station_codes.json invalid or duplicate jaam_kood {item!r} on {station_id!r}"
                )
            seen.add(item)
            parsed.append(item)
        codes[station_id] = tuple(parsed)
    return MappingProxyType(codes)


_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_stages() -> type:
    from rivretrieve._internal.providers.ee_est.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ee_est.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ee_est.fetch import EeEstRequestPlanner
    from rivretrieve._internal.providers.ee_est.parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = EeEstRequestPlanner(station_codes=_load_station_codes(_CATALOGUE_DIR))
        parse = staticmethod(_parse)

    return _Stages


def __getattr__(name: str) -> object:
    if name == "_STATION_CODES":
        value = _load_station_codes(_CATALOGUE_DIR)
        globals()["_STATION_CODES"] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_ESTMODEL_POLICY = PublisherServicePolicy(
    service_id="ee_est.estmodel",
    host_origins=("https://estmodel.envir.ee",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.2,
        max_in_flight=4,
        request_window_years=25,
        reason="Conservative RivRetrieve operating recommendation for EstModel daily endpoint.",
    ),
)

_KESKKONNAANDMED_POLICY = PublisherServicePolicy(
    service_id="ee_est.keskkonnaandmed",
    host_origins=("https://keskkonnaandmed.envir.ee",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        request_window_days=365,
        reason="Conservative RivRetrieve operating recommendation keeping hourly spans well under the 20,000-row ceiling.",
    ),
    max_page_size_restriction=(
        20_000,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "Keskkonnaandmed PostgREST enforces a hard 20,000-row response limit on f_hydroseire.",
        ("https://keskkonnaandmed.envir.ee/",),
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_ESTMODEL_POLICY, _KESKKONNAANDMED_POLICY),
)
