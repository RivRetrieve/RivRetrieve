"""ba_fhmzbih fetch : stations × products × rendered windows × FetchWindow × ProviderConfig × Transport → WithIssues[Payload[]].

Contributed by: Thiago von Däniken
"""

from collections.abc import Hashable, Mapping
from typing import cast

from rivretrieve._internal.engine import (
    ProviderConfig,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ba_fhmzbih.config import (
    BaFhmzbihMetadataCoordinates as BaFhmzbihMetadataCoordinates,
)
from rivretrieve._internal.providers.ba_fhmzbih.config import (
    BaFhmzbihSourceCoordinates,
)
from rivretrieve._internal.providers.ba_fhmzbih.parse import (
    interpret_metadata_group,
)
from rivretrieve._internal.providers.ba_fhmzbih.parse import (
    metadata_groups as metadata_groups,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    merge_fetch_windows,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest

_METADATA_URL = "https://vodostaji.voda.ba/data/internet/layers/20/index.json"
_WORKBOOK_ROOT = "https://vodostaji.voda.ba/data/internet/stations"


class BaFhmzbihRequestPlanner:
    """Plan one deduplicated metadata index lookup followed by per-pair workbook GETs."""

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del config
        if not needs:
            return ()
        for need in needs:
            if need.rendered != ():
                raise FatalContractError("ba_fhmzbih source-fixed product received an unexpected rendered window")
        return (
            PlannedLookup(
                key="metadata_index",
                consumers=needs,
                request=TransportRequest(
                    HttpMethod.GET, _METADATA_URL, params=None, headers={"Accept": "application/json"}
                ),
                source_coordinates=SourceCoordinates(BaFhmzbihMetadataCoordinates()),
                fetch_window=merge_fetch_windows([need.fetch_window for need in needs]),
                window_in_identity=False,
                emit_payload=True,
                service_id="ba_fhmzbih.vodostaji",
                resolve_payload=interpret_metadata_group,
            ),
        )

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            res = lookups.get(("metadata_index", need.station, need.product))
            if not isinstance(res, ResolvedLookup):
                continue
            groups = cast("tuple[dict[str, str], dict[str, str]]", res.value)[0]
            if need.station not in groups:
                continue
            product_config = config.products[need.product]
            coordinates = product_config.coordinates.value
            if not isinstance(coordinates, BaFhmzbihSourceCoordinates):
                raise FatalContractError(f"ba_fhmzbih product has invalid source coordinates: {need.product}")
            url = f"{_WORKBOOK_ROOT}/{groups[need.station]}/{need.station}/{coordinates.code}/{coordinates.workbook}"
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(
                        HttpMethod.GET,
                        url,
                        params=None,
                        headers={"Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
                    ),
                    source_coordinates=product_config.coordinates,
                    fetch_window=need.fetch_window,
                    prerequisite_acquisition_ids=(res.acquisition_id,),
                    service_id="ba_fhmzbih.vodostaji",
                )
            )
        return ObservationPlan(requests=tuple(requests))
