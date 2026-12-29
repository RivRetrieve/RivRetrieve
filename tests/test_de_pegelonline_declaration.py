"""`plugin.py`'s shape for built-in `de_pegelonline` `LiveStages` observation stages."""

from __future__ import annotations

from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_pegelonline.plugin import PLUGIN
from rivretrieve._internal.providers.plugin import load_provider_plugin, validate_provider_plugin
from rivretrieve._internal.providers.registration import LiveStages


def test_declaration_is_a_live_stages_provider_with_no_required_credentials():
    assert isinstance(PLUGIN.observations, LiveStages)
    assert PLUGIN.required_credentials == ()
    assert PLUGIN.optional_credentials == ()
    assert PLUGIN.catalogue.name == "catalogue"


def test_declaration_passes_shared_manifest_validation():
    validated = validate_provider_plugin(PLUGIN, expected_provider_id="de_pegelonline")
    declared = load_provider_plugin("de_pegelonline")

    assert validated.provider_id == "de_pegelonline"
    assert declared.provider_id == "de_pegelonline"


def test_declaration_stages_cover_every_product():
    assert isinstance(PLUGIN.observations, LiveStages)
    stages = PLUGIN.observations.stages

    assert stages.observation_source == "live"
    assert set(stages.config.products) == {ProductId(p) for p in ("W", "Q", "WT", "TRM", "TRM_WT")}
    assert set(stages.window_declarations.products) == set(stages.config.products)
