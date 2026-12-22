"""Plan CKAN DataStore SQL requests for LVĢMC ``hidro_arhiva_dati``."""

from __future__ import annotations

from collections.abc import Hashable, Mapping

from rivretrieve._internal.engine import ProviderConfig, RenderedWindow, SourceCoordinates
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.lv_lvgmc.config import (
    ARCHIVE_RESOURCE_ID,
    DATASTORE_SQL_ROW_CAP,
    DATASTORE_SQL_URL,
    SERVICE_ID,
    LvLvgmcArchiveRoute,
    LvLvgmcSourceCoordinates,
)
from rivretrieve._internal.providers.lv_lvgmc.parse import parse, parse_group
from rivretrieve._internal.providers.lv_lvgmc.series import SERIES_MAPPINGS, validate_station_id
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.transport import HttpMethod, ReplaySafety, TransportRequest


def build_archive_sql(station: str, abbreviations: tuple[str, ...], start: str, stop: str) -> str:
    """Build a parameterized-safe CKAN DataStore SQL query for one station and UTC window."""
    clean_station = validate_station_id(station)
    if not abbreviations:
        raise FatalContractError("lv_lvgmc query requires at least one abbreviation")
    sorted_abbrs = tuple(sorted(set(abbreviations)))
    for abbr in sorted_abbrs:
        if abbr not in ("LIMEN", "WTEMD"):
            raise FatalContractError(f"Unsupported lv_lvgmc abbreviation in SQL builder: {abbr!r}")
    if "'" in start or "'" in stop or ";" in start or ";" in stop:
        raise FatalContractError("lv_lvgmc rendered window bounds contain unsafe SQL characters")
    if len(sorted_abbrs) == 1:
        abbr_clause = f"\"ABBREVIATION\" = '{sorted_abbrs[0]}'"
    else:
        quoted = ", ".join(f"'{abbr}'" for abbr in sorted_abbrs)
        abbr_clause = f'"ABBREVIATION" IN ({quoted})'
    return (
        'SELECT "STATION_ID", "ABBREVIATION", "DATETIME", "VALUE" '
        f'FROM "{ARCHIVE_RESOURCE_ID}" '
        f"WHERE \"STATION_ID\" = '{clean_station}' "
        f"AND {abbr_clause} "
        f"AND \"DATETIME\" >= '{start}' "
        f"AND \"DATETIME\" <= '{stop}' "
        'ORDER BY "DATETIME" ASC, "ABBREVIATION" ASC '
        f"LIMIT {DATASTORE_SQL_ROW_CAP}"
    )


class LvLvgmcRequestPlanner:
    """Coalesce ``LIMEN`` and ``WTEMD`` requests sharing one station and UTC window."""

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        groups: dict[tuple[str, RenderedWindow], list[tuple[ConsumerNeed, str]]] = {}
        for need in needs:
            coords = _coordinates(need.product, config)
            for window in need.rendered:
                if window.bounds is None or window.stop is None:
                    raise FatalContractError("lv_lvgmc acquisition requires engine-rendered bounds and stop")
                groups.setdefault((need.station, window), []).append((need, coords.abbreviation))

        requests: list[PlannedObservationRequest] = []
        for (station, window), items in groups.items():
            assert window.bounds is not None and window.stop is not None
            consumers = tuple(need for need, _ in items)
            abbreviations = tuple(abbr for _, abbr in items)
            sql = build_archive_sql(station, abbreviations, window.start, window.stop)
            request = TransportRequest(
                method=HttpMethod.GET,
                url=DATASTORE_SQL_URL,
                params={"sql": sql},
                headers={"Accept": "application/json"},
                replay_safety=ReplaySafety.SAFE,
            )
            failure_targets = tuple(
                SERIES_MAPPINGS[str(need.product)].source_series("lv_lvgmc", station, str(need.product))
                for need in consumers
            )
            requests.append(
                PlannedObservationRequest(
                    consumers=consumers,
                    request=request,
                    source_coordinates=SourceCoordinates(LvLvgmcArchiveRoute()),
                    fetch_window=window.bounds,
                    service_id=SERVICE_ID,
                    failure_targets=failure_targets,
                    interpret_payload=parse if len(consumers) == 1 else None,
                    interpret_group=parse_group if len(consumers) > 1 else None,
                )
            )
        return ObservationPlan(requests=tuple(requests))


def _coordinates(product: ProductId, config: ProviderConfig) -> LvLvgmcSourceCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"lv_lvgmc product is absent from provider config: {product}") from error
    if not isinstance(value, LvLvgmcSourceCoordinates):
        raise FatalContractError(f"lv_lvgmc product has invalid source coordinates: {product}")
    return value
