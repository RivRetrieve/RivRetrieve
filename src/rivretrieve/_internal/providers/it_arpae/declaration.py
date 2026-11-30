"""Italy (Emilia-Romagna) ARPAE-SIMC provider declaration with lazy stage loading."""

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
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from rivretrieve._internal.providers.it_arpae.parse import ItArpaeStationCodeEntry

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


@lru_cache(maxsize=2)
def _load_station_codes(catalogue: Path) -> Mapping[str, ItArpaeStationCodeEntry]:
    """Verify and load packaged ``station_codes.json`` against ``croissant.json`` digest."""
    from rivretrieve._internal.providers.it_arpae.parse import ItArpaeStationCodeEntry

    descriptor_path = catalogue / "croissant.json"
    try:
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"it_arpae croissant.json unreadable: {exc}") from exc
    entries = {
        item.get("contentUrl"): item
        for item in descriptor.get("distribution", [])
        if isinstance(item, dict) and isinstance(item.get("contentUrl"), str)
    }
    file_entry = entries.get("station_codes.json")
    if file_entry is None or not isinstance(file_entry.get("sha256"), str):
        raise FatalContractError("it_arpae catalogue descriptor lacks station_codes.json digest")
    try:
        payload = (catalogue / "station_codes.json").read_bytes()
    except OSError as exc:
        raise FatalContractError(f"it_arpae station_codes.json unreadable: {exc}") from exc
    actual_digest = sha256(payload).hexdigest()
    expected_digest = file_entry["sha256"]
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"it_arpae station_codes.json checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )
    try:
        raw = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"it_arpae station_codes.json invalid JSON: {exc}") from exc
    if not isinstance(raw, dict) or not raw:
        raise FatalContractError("it_arpae station_codes.json must decode to a non-empty JSON object")

    parsed: dict[str, ItArpaeStationCodeEntry] = {}
    for station_id, item in raw.items():
        if not isinstance(station_id, str) or not station_id or not isinstance(item, dict):
            raise FatalContractError(f"it_arpae station_codes.json invalid entry for {station_id!r}")
        parsed[station_id] = ItArpaeStationCodeEntry(
            dballe_id=str(item["dballe_id"]),
            dballe_network=str(item["dballe_network"]),
            lon_e5=int(item["lon_e5"]),
            lat_e5=int(item["lat_e5"]),
            river_gauge_datum_m=(
                float(item["river_gauge_datum_m"]) if item.get("river_gauge_datum_m") is not None else None
            ),
            portata_istantanea_network=(
                str(item["portata_istantanea_network"]) if item.get("portata_istantanea_network") is not None else None
            ),
            portata_istantanea_frequency=(
                str(item["portata_istantanea_frequency"])
                if item.get("portata_istantanea_frequency") is not None
                else None
            ),
            water_temperature_dballe_id=(
                str(item["water_temperature_dballe_id"])
                if item.get("water_temperature_dballe_id") is not None
                else None
            ),
            water_temperature_frequency=(
                str(item["water_temperature_frequency"])
                if item.get("water_temperature_frequency") is not None
                else None
            ),
        )
    return MappingProxyType(parsed)


def _load_stages() -> type:
    from rivretrieve._internal.providers.it_arpae.config import config as _config
    from rivretrieve._internal.providers.it_arpae.config import window_declarations as _window_declarations
    from rivretrieve._internal.providers.it_arpae.fetch import ItArpaeRequestPlanner
    from rivretrieve._internal.providers.it_arpae.parse import parse as _parse
    from rivretrieve._internal.providers.it_arpae.parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        """ARPAE-SIMC live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItArpaeRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_EVE_REST_POLICY = PublisherServicePolicy(
    service_id="it_arpae.eve_rest",
    host_origins=("https://apps.arpae.it",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE OpenData Python-Eve REST endpoints.",
    ),
)

_DATI_SIMC_POLICY = PublisherServicePolicy(
    service_id="it_arpae.dati_simc",
    host_origins=("https://dati-simc.arpae.it",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE-SIMC static open-data feeds.",
    ),
)

_RT_DATA_POLICY = PublisherServicePolicy(
    service_id="it_arpae.rt_data",
    host_origins=("https://simc.arpae.it",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE-SIMC Meteozen rt_data endpoints.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_EVE_REST_POLICY, _DATI_SIMC_POLICY, _RT_DATA_POLICY),
)
