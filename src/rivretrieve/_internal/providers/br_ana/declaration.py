"""provider declaration : PackagedCatalogue × LiveStages × CredentialExchangeBinding → DeclaredProvider."""

from pathlib import Path

from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.providers.registration import (
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
    ProviderDeclaration,
)
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.br_ana.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.br_ana.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.br_ana.fetch import BrAnaRequestPlanner
    from rivretrieve._internal.providers.br_ana.parse import parse as _parse
    from rivretrieve._internal.providers.br_ana.parse import parse_group as _parse_group

    class _Stages:
        """Adopted ANA telemetry stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = BrAnaRequestPlanner()
        parse = staticmethod(_parse)
        parse_group = staticmethod(_parse_group)

    return _Stages


_HIDROWEB_POLICY = PublisherServicePolicy(
    service_id="br_ana.hidroweb",
    host_origins=("https://www.ana.gov.br",),
    operations=("observations", "auth_exchange"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        request_window_days=366,
        reason="Conservative operating recommendation for authenticated ANA HidroWebService endpoints.",
    ),
    max_window_days_restriction=(
        366,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "ANA daily endpoints accept at most 366 inclusive days per request.",
        ("https://www.ana.gov.br/hidrowebservice/",),
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=("ANA_IDENTIFICADOR", "ANA_SENHA"),
    credential_exchange=CredentialExchangeBinding(
        spec=ExchangeSpec.ana(),
        credential_headers=(
            CredentialHeaderBinding("ANA_IDENTIFICADOR", "Identificador", ("https://www.ana.gov.br",)),
            CredentialHeaderBinding("ANA_SENHA", "Senha", ("https://www.ana.gov.br",)),
        ),
    ),
    service_policies=(_HIDROWEB_POLICY,),
)
