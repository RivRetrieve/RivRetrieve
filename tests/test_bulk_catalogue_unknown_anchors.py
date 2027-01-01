"""Canonical products cannot establish anchors absent from source facts."""

from importlib import import_module

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.providers.plugin import load_provider_plugin


@pytest.mark.parametrize("provider", ["ca_eccc", "de_nrw", "es_cedex", "it_umbria", "pl_imgw"])
@pytest.mark.parametrize("representation", ["generator", "packaged"])
def test_unknown_source_anchor_remains_unknown_in_canonical_products(provider, representation):
    plugin = load_provider_plugin(provider)
    artifact = load_packaged_catalogue_artifact(plugin.catalogue)
    assert artifact.source_descriptions is not None
    descriptions = artifact.source_descriptions.descriptions
    assert all(facts.timestamp_anchor.value is None for item in descriptions for facts in item.facts)
    if representation == "generator":
        generator_module = import_module(f"rivretrieve._internal.providers.{provider}.generate_catalogue")
        build_products = getattr(generator_module, "build_products", None) or generator_module._build_products
        products = build_products()
    else:
        products = artifact.products
    actual = products.select("product_id", "period_anchor").sort("product_id")
    expected = actual.with_columns(pl.lit("unknown").alias("period_anchor"))
    assert_frame_equal(actual, expected)
