"""Real public selection and recorded retrieval carry normalized evidence values."""

from hashlib import sha256
from importlib.resources import files
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.catalogues.evidence import CatalogueEvidence
from rivretrieve._internal.engine import CanonicalRowsSchema
from rivretrieve._internal.observations import ObservationProvenance

ROOT = Path(__file__).parents[1]


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_real_selection_exposes_normalized_metadata_without_legacy_aliases():
    selection = rr.find(
        provider="fr_hydroportail", station="1232000101", quantity="discharge", statistic="instantaneous"
    )
    expected_sha = sha256(
        Path(
            str(files("rivretrieve._internal.providers").joinpath("fr_hydroportail", "catalogue", "provenance.json"))
        ).read_bytes()
    ).hexdigest()
    assert selection.catalogue_provenance_sha256 == {"fr_hydroportail": expected_sha}
    assert not hasattr(selection, "acquisition_provenance")
    evidence = rr.provenance("fr_hydroportail")
    assert type(evidence) is CatalogueEvidence
    assert evidence.header.schema_version == 3
    assert evidence.header.provider_id == "fr_hydroportail"
    assert not hasattr(evidence, "fact_bindings")
    assert not hasattr(evidence.header.source_records[0], "acquisitions")
    assert len(repr(evidence)) < 300
    locator = evidence.facts.filter(
        (pl.col("station_id") == "1232000101")
        & (pl.col("product_id") == "discharge_instantaneous")
        & (pl.col("locator_role") == "availability")
    )
    assert locator.height == 1
    frame = rr.as_frame(selection)
    assert frame["station_id"].to_list() == ["1232000101"] * 4
    assert set(frame["variant"]) == {"raw", "validated", "pre_validated_and_validated", "most_valid"}


@pytest.mark.recorded("tests/test_data/usgs_modern_skip_geometry")
def test_recorded_public_fetch_normalized_provenance_serialization(
    monkeypatch: pytest.MonkeyPatch, retained_evidence_root: Path
):
    from tests.usgs_modern_recordings import ModernReplay

    replay = ModernReplay("continuous-07374000-2010-discharge", evidence_root=retained_evidence_root)
    monkeypatch.setattr(discovery, "_credentialed_transport", lambda provider_id, values, **_kw: replay)
    selection = rr.find(
        provider="usgs_nwis", station="07374000", quantity="discharge", temporal_support="instantaneous"
    )
    result = rr.fetch(selection, start="2010-06-01T05:00:00", end="2010-06-02T04:59:59", on_issue="ignore")
    expected_sha = sha256(
        Path(
            str(files("rivretrieve._internal.providers").joinpath("usgs_nwis", "catalogue", "provenance.json"))
        ).read_bytes()
    ).hexdigest()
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
    assert restored.license == result.provenance.license
    assert restored.citation == result.provenance.citation
    evidence = rr.provenance("usgs_nwis")
    assert evidence.header.provider_id == "usgs_nwis"
    round_trip_bundle = rr.to_bundle(result, include_provenance=True)
    extracted = rr.bundle_provenance(round_trip_bundle)["usgs_nwis"]
    assert extracted.header == evidence.header
    for name in ("facts", "acquisitions", "bindings", "binding_facts", "external_inputs"):
        pl_testing.assert_frame_equal(getattr(extracted, name), getattr(evidence, name), check_exact=True)
