"""Brazil ANA HidroWeb runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import (
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
)
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("br_ana")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.hidroweb"

ANA_EXCHANGE_SPEC: Final[ExchangeSpec] = ExchangeSpec(
    exchange_url="https://www.ana.gov.br/hidrowebservice/EstacoesTelemetricas/OAUth/v1",
    token_json_path=("items", "tokenautenticacao"),
    output_scheme="Bearer",
    lifetime_seconds=3600,
    refresh_after_seconds=3300,
    allowed_data_origin="https://www.ana.gov.br",
)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import BrAnaRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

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
    service_id=SERVICE_ID,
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

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("BRA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=("ANA_IDENTIFICADOR", "ANA_SENHA"),
    credential_exchange=CredentialExchangeBinding(
        spec=ANA_EXCHANGE_SPEC,
        credential_headers=(
            CredentialHeaderBinding("ANA_IDENTIFICADOR", "Identificador", ("https://www.ana.gov.br",)),
            CredentialHeaderBinding("ANA_SENHA", "Senha", ("https://www.ana.gov.br",)),
        ),
    ),
    service_policies=(_HIDROWEB_POLICY,),
)
