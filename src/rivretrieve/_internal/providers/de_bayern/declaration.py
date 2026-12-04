"""Bavaria LfU GKD Bayern (``de_bayern``) provider declaration with lazy stage loading."""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import DEFAULT_SERVICE_POLICY, PublisherServicePolicy

if TYPE_CHECKING:
    from rivretrieve._internal.providers.de_bayern.parse import DeBayernStationCodeEntry

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _optional_non_empty_str(item: Mapping[str, object], key: str, station_id: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise FatalContractError(f"de_bayern station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


@lru_cache(maxsize=2)
def _load_station_codes(catalogue: Path) -> Mapping[str, DeBayernStationCodeEntry]:
    """Verify and load packaged ``station_codes.json`` against ``croissant.json`` digest."""
    from rivretrieve._internal.providers.de_bayern.parse import DeBayernStationCodeEntry

    descriptor_path = catalogue / "croissant.json"
    try:
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"de_bayern croissant.json unreadable: {exc}") from exc
    if not isinstance(descriptor, dict) or not isinstance(descriptor.get("distribution"), list):
        raise FatalContractError("de_bayern croissant.json must decode to an object with a 'distribution' list")
    entries = {
        item.get("contentUrl"): item
        for item in descriptor["distribution"]
        if isinstance(item, dict) and isinstance(item.get("contentUrl"), str)
    }
    file_entry = entries.get("station_codes.json")
    if file_entry is None or not isinstance(file_entry.get("sha256"), str):
        raise FatalContractError("de_bayern catalogue descriptor lacks station_codes.json digest")
    try:
        payload = (catalogue / "station_codes.json").read_bytes()
    except OSError as exc:
        raise FatalContractError(f"de_bayern station_codes.json unreadable: {exc}") from exc
    actual_digest = sha256(payload).hexdigest()
    expected_digest = file_entry["sha256"]
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"de_bayern station_codes.json checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )
    try:
        raw = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"de_bayern station_codes.json invalid JSON: {exc}") from exc
    if not isinstance(raw, dict) or not raw:
        raise FatalContractError("de_bayern station_codes.json must decode to a non-empty JSON object")

    parsed: dict[str, DeBayernStationCodeEntry] = {}
    for station_id, item in raw.items():
        if not isinstance(station_id, str) or len(station_id) != 8 or not station_id.isdigit() or not isinstance(item, dict):
            raise FatalContractError(f"de_bayern station_codes.json invalid entry for {station_id!r}")
        is_virt = item.get("is_virtual_gauge")
        if type(is_virt) is not bool:
            raise FatalContractError(f"de_bayern station_codes.json {station_id!r} invalid is_virtual_gauge: {is_virt!r}")
        parsed[station_id] = DeBayernStationCodeEntry(
            abfluss_slug=_optional_non_empty_str(item, "abfluss_slug", station_id),
            wasserstand_slug=_optional_non_empty_str(item, "wasserstand_slug", station_id),
            wassertemperatur_slug=_optional_non_empty_str(item, "wassertemperatur_slug", station_id),
            is_virtual_gauge=is_virt,
            operator=_optional_non_empty_str(item, "operator", station_id),
            gauge_zero_raw=_optional_non_empty_str(item, "gauge_zero_raw", station_id),
            vertical_datum=_optional_non_empty_str(item, "vertical_datum", station_id),
        )
    return MappingProxyType(parsed)


def _load_stages() -> type:
    from rivretrieve._internal.providers.de_bayern.config import config as _config
    from rivretrieve._internal.providers.de_bayern.config import window_declarations as _window_declarations
    from rivretrieve._internal.providers.de_bayern.fetch import DeBayernRequestPlanner
    from rivretrieve._internal.providers.de_bayern.parse import parse as _parse
    from rivretrieve._internal.providers.de_bayern.parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        """GKD Bayern live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = DeBayernRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_GKD_HTML_POLICY = PublisherServicePolicy(
    service_id="de_bayern.gkd_html",
    host_origins=("https://www.gkd.bayern.de",),
    operations=("observations",),
    recommendations=DEFAULT_SERVICE_POLICY.recommendations,
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_GKD_HTML_POLICY,),
)
