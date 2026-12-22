"""Governing-evidence catalogue build checks for South Tyrol (``it_bolzano``)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import polars as pl
import pytest


@pytest.mark.governing(
    "maintenance/catalogue/it_bolzano/official",
    "maintenance/catalogue/it_bolzano/official/selection.json",
    "maintenance/catalogue/it_bolzano/station_metadata.json",
)
def test_selected_inputs_publish_deterministic_catalogue(
    retained_evidence_root: Path,
    catalogue_input_receipt,
    catalogue_build_inputs,
    tmp_path: Path,
) -> None:
    """Build the certified it_bolzano packaged catalogue deterministically from retained originals."""
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.it_bolzano.generate_catalogue import main, read_catalogue_sources
    from rivretrieve._internal.providers.it_bolzano.origins import (
        STATION_METADATA_NOTICE,
        VERIFIED_LICENSE,
    )

    configured = os.environ.get("RIVRETRIEVE_CATALOGUE_PRODUCT_OUTPUT")
    if not configured:
        pytest.fail("Reviewed catalogue generation requires restricted product output.", pytrace=False)
    product_root = Path(configured).resolve()
    selection = "maintenance/catalogue/it_bolzano/official/selection.json"
    sources = read_catalogue_sources(
        retained_evidence_root,
        selection_path=selection,
        input_receipt=catalogue_input_receipt,
    )
    build_inputs = catalogue_build_inputs(sources.provenance)
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(catalogue_input_receipt.model_dump_json(), encoding="utf-8")
    build_path = tmp_path / "build-inputs.json"
    build_path.write_text(build_inputs.model_dump_json(), encoding="utf-8")

    outputs = [product_root / "it_bolzano-candidate", product_root / "it_bolzano-candidate-repeat"]
    for output in outputs:
        assert (
            main(
                [
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--selection",
                    selection,
                    "--input-receipt",
                    str(receipt_path),
                    "--build-inputs",
                    str(build_path),
                    "--out",
                    str(output),
                ]
            )
            == 0
        )
        loaded = load_packaged_catalogue_artifact(output, on_issue="raise")
        assert loaded.acquisition_provenance is not None

        stations = pl.read_parquet(output / "stations.parquet")
        assert stations.height == 55
        assert stations["crs"].unique().to_list() == ["EPSG:4326"]

        products = pl.read_parquet(output / "products.parquet")
        assert products["product_id"].sort().to_list() == ["Q", "W", "WT"]

        pairs = pl.read_parquet(output / "station_products.parquet")
        assert pairs.height == 150
        assert pairs.filter(pl.col("availability") == "available").height == 150

        provider = json.loads((output / "provider.json").read_bytes())
        assert provider["license"] == VERIFIED_LICENSE
        assert provider["citation"] is None

        descriptor = json.loads((output / "croissant.json").read_bytes())
        assert STATION_METADATA_NOTICE in json.dumps(descriptor, ensure_ascii=False)
        assert not (output / "native.parquet").exists()

    names = {p.name for p in outputs[0].iterdir()}
    assert names == {p.name for p in outputs[1].iterdir()}
    for name in sorted(names):
        assert (outputs[0] / name).read_bytes() == (outputs[1] / name).read_bytes(), f"{name} is not deterministic"
