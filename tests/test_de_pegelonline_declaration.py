"""`declaration.py`'s shape for built-in `de_pegelonline` `LiveStages` observation stages."""

from __future__ import annotations

from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_pegelonline.declaration import declaration
from rivretrieve._internal.providers.registration import LiveStages, load_manifest


def test_declaration_is_a_live_stages_provider_with_no_required_credentials():
    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()
    assert declaration.optional_credentials == ()
    assert declaration.catalogue.name == "catalogue"


def test_declaration_passes_shared_manifest_validation():
    (declared,) = load_manifest(("de_pegelonline",), declaration_loader=lambda _provider_id: declaration)

    assert declared.provider_id == "de_pegelonline"


def test_declaration_stages_cover_every_product():
    stages = declaration.observations.stages

    assert stages.observation_source == "live"
    assert set(stages.config.products) == {ProductId(p) for p in ("W", "Q", "WT", "TRM", "TRM_WT")}
    assert set(stages.window_declarations.products) == set(stages.config.products)
