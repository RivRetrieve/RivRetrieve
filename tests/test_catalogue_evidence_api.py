"""Public selection and live retrieval carry normalized Profile 3 evidence values."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256

import polars as pl
import polars.testing as pl_testing

import rivretrieve as rr
from rivretrieve._internal.catalogues.evidence import CatalogueEvidence
from rivretrieve._internal.engine import CanonicalRowsSchema
from rivretrieve._internal.observations import ObservationProvenance
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    live_hydro_spec,
    multi_variant_catalogue_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def test_real_selection_exposes_normalized_metadata_without_legacy_aliases(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = multi_variant_catalogue_spec("zz_variants", station_id="S100")
    mounted = synthetic_provider.mount_catalogue_only(spec)
    selection = rr.find(provider="zz_variants", station="S100", quantity="discharge", statistic="instantaneous")
    expected_sha = sha256((mounted.catalogue_dir / "provenance.json").read_bytes()).hexdigest()
    assert selection.catalogue_provenance_sha256 == {"zz_variants": expected_sha}
    assert not hasattr(selection, "acquisition_provenance")
    evidence = rr.provenance("zz_variants")
    assert type(evidence) is CatalogueEvidence
    assert evidence.header.schema_version == 3
    assert evidence.header.provider_id == "zz_variants"
    assert not hasattr(evidence, "fact_bindings")
    assert not hasattr(evidence.header.source_records[0], "acquisitions")
    assert len(repr(evidence)) < 300
    locator = evidence.facts.filter(
        (pl.col("station_id") == "S100")
        & (pl.col("product_id") == "discharge_instantaneous")
        & (pl.col("locator_role") == "availability")
    )
    assert locator.height == 1
    frame = rr.as_frame(selection)
    assert frame["station_id"].to_list() == ["S100"] * 4
    assert set(frame["variant"]) == {"raw", "validated", "pre_validated_and_validated", "most_valid"}


def test_recorded_public_fetch_normalized_provenance_serialization(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = live_hydro_spec(
        "zz_live_ev",
        license_text="Synthetic Open Hydrology License 1.0",
        citation_text="Synthetic Hydrology Agency (2026) Observation Dataset",
    )
    transport = ScriptedTransport(
        lambda req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_instantaneous",
                    published_id="ts-s1-inst",
                    variant="ts-s1-inst",
                    namespace="zz_live_ev.time_series_id",
                    observations=[
                        SyntheticObservationRow(datetime(2010, 6, 1, 6, 0), 120.0, "+00:00"),
                        SyntheticObservationRow(datetime(2010, 6, 1, 12, 0), 135.0, "+00:00"),
                    ],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(spec, transport=transport)
    selection = rr.find(provider="zz_live_ev", station="S1", quantity="discharge", temporal_support="instantaneous")
    result = rr.fetch(selection, start="2010-06-01T05:00:00", end="2010-06-02T04:59:59", on_issue="ignore")
    expected_sha = sha256((mounted.catalogue_dir / "provenance.json").read_bytes()).hexdigest()
    assert result.provenance.catalogue_provenance_sha256 == expected_sha
    assert not hasattr(result.provenance, "acquisition_provenance")
    assert result.data.schema == CanonicalRowsSchema.polars_schema
    assert result.data.height > 0
    python_value = result.provenance.model_dump(mode="python")
    assert python_value["catalogue_provenance_sha256"] == expected_sha
    json_value = result.provenance.model_dump(mode="json")
    assert json_value["catalogue_provenance_sha256"] == expected_sha
    restored = ObservationProvenance.model_validate_json(result.provenance.model_dump_json())
    assert restored.catalogue_provenance_sha256 == expected_sha
    assert restored.license == result.provenance.license == "Synthetic Open Hydrology License 1.0"
    assert restored.citation == result.provenance.citation == "Synthetic Hydrology Agency (2026) Observation Dataset"
    evidence = rr.provenance("zz_live_ev")
    assert evidence.header.provider_id == "zz_live_ev"
    round_trip_bundle = rr.to_bundle(result, include_provenance=True)
    extracted = rr.bundle_provenance(round_trip_bundle)["zz_live_ev"]
    assert extracted.header == evidence.header
    for name in ("facts", "acquisitions", "bindings", "binding_facts", "external_inputs"):
        pl_testing.assert_frame_equal(getattr(extracted, name), getattr(evidence, name), check_exact=True)
