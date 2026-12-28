"""Fixture-centric synthetic test provider harness attached via #1637 ProviderPlugin."""

from __future__ import annotations

from tests._synthetic.bulk import (
    BulkStoreTemplateCache,
    SyntheticBulkRow,
    build_bulk_config,
    build_bulk_plugin,
    compile_synthetic_store,
)
from tests._synthetic.catalogue import CatalogueTemplateCache, write_synthetic_v4_catalogue
from tests._synthetic.fixtures import (
    MountedBulkProvider,
    MountedCatalogueProvider,
    MountedLiveProvider,
    SyntheticProviderFixture,
)
from tests._synthetic.live import (
    AcquisitionFinalizeHook,
    ParseHook,
    SyntheticLiveStages,
    SyntheticObservationRow,
    SyntheticRequestPlanner,
    build_live_plugin,
    build_live_provider_config,
    build_live_stages,
    build_live_window_declarations,
    default_service_policy,
    synthetic_json_document,
    synthetic_series_payload,
)
from tests._synthetic.presets import (
    bulk_stage_spec,
    catalogue_only_spec,
    daily_discharge_product,
    daily_stage_product,
    default_bulk_stage_rows,
    instantaneous_discharge_product,
    live_hydro_spec,
    multi_variant_catalogue_spec,
)
from tests._synthetic.specs import (
    SyntheticCatalogueSpec,
    SyntheticProductSpec,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
)
from tests._synthetic.transport import (
    DEFAULT_RETRIEVED_AT,
    ScriptedTransport,
    forbidden_transport,
    http_failure,
    json_response,
    refused_transport,
)

__all__ = [
    "DEFAULT_RETRIEVED_AT",
    "AcquisitionFinalizeHook",
    "BulkStoreTemplateCache",
    "CatalogueTemplateCache",
    "MountedBulkProvider",
    "MountedCatalogueProvider",
    "MountedLiveProvider",
    "ParseHook",
    "ScriptedTransport",
    "SyntheticBulkRow",
    "SyntheticCatalogueSpec",
    "SyntheticLiveStages",
    "SyntheticObservationRow",
    "SyntheticProductSpec",
    "SyntheticProviderFixture",
    "SyntheticRequestPlanner",
    "SyntheticSeriesSpec",
    "SyntheticStationSpec",
    "build_bulk_config",
    "build_bulk_plugin",
    "build_live_plugin",
    "build_live_provider_config",
    "build_live_stages",
    "build_live_window_declarations",
    "bulk_stage_spec",
    "catalogue_only_spec",
    "compile_synthetic_store",
    "daily_discharge_product",
    "daily_stage_product",
    "default_bulk_stage_rows",
    "default_service_policy",
    "forbidden_transport",
    "http_failure",
    "instantaneous_discharge_product",
    "json_response",
    "live_hydro_spec",
    "multi_variant_catalogue_spec",
    "refused_transport",
    "synthetic_json_document",
    "synthetic_series_payload",
    "write_synthetic_v4_catalogue",
]
