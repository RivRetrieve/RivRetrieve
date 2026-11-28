"""provider declaration : PackagedCatalogue × LiveStages → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.providers.no_nve.config import config, window_declarations
from rivretrieve._internal.providers.no_nve.fetch import NoNveRequestPlanner
from rivretrieve._internal.providers.no_nve.parse import parse
from rivretrieve._internal.providers.registration import CredentialHeaderBinding, LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


class _Stages:
    """NVE HydAPI live observation stages consumed by the shared engine."""

    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = NoNveRequestPlanner()
    parse = staticmethod(parse)


_HYDAPI_POLICY = PublisherServicePolicy(
    service_id="no_nve.hydapi",
    host_origins=("https://hydapi.nve.no",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        batch_size=25,
        reason="Conservative NVE HydAPI operating recommendation with 25-item POST observation batches.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=("NVE_API_KEY",),
    credential_headers=(CredentialHeaderBinding("NVE_API_KEY", "X-API-Key", ("https://hydapi.nve.no",)),),
    service_policies=(_HYDAPI_POLICY,),
)
