"""SYKE Hydrologiarajapinta live observation stages and packaged discovery catalogue."""

from pathlib import Path

from rivretrieve._internal.providers.fi_syke.config import config, window_declarations
from rivretrieve._internal.providers.fi_syke.fetch import FiSykeRequestPlanner
from rivretrieve._internal.providers.fi_syke.parse import parse
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


class _Stages:
    observation_source = "live"
    config = config()
    window_declarations = window_declarations()
    request_planner = FiSykeRequestPlanner()
    parse = staticmethod(parse)


_SYKE_ODATA_POLICY = PublisherServicePolicy(
    service_id="fi_syke.odata",
    host_origins=("https://rajapinnat.ymparisto.fi",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        page_size=500,
        reason="Conservative OData operating recommendation using server-driven 500-row $skip pagination.",
    ),
    max_page_size_restriction=(
        500,
        ConstraintBasis.CORRECTNESS_BOUND,
        "SYKE OData suppresses odata.nextLink when $top is sent; requests must rely on the server 500-row page size.",
        ("https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata",),
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages=_Stages),
    required_credentials=(),
    service_policies=(_SYKE_ODATA_POLICY,),
)
