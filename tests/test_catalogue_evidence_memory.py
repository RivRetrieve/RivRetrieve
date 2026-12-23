"""National evidence normalization releases duplicate build buffers before validation."""

from __future__ import annotations

import inspect
from pathlib import Path

import polars.testing as pl_testing

from rivretrieve._internal.catalogues import evidence as evidence_module
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.providers.br_ana.origins import STATION_METADATA_FIELDS as BR_ANA_METADATA_FIELDS
from tests._provenance import legacy_provenance


def test_national_normalization_releases_row_buffers_before_closure(monkeypatch):
    artifact = load_packaged_catalogue_artifact(Path("src/rivretrieve/_internal/providers/br_ana/catalogue"))
    expected = artifact.acquisition_provenance
    assert expected is not None
    provenance = legacy_provenance(expected)
    original_validate = evidence_module._validate_relations
    retained_counts = []
    validated_sizes = []

    def instrument_validation(evidence):
        frame = inspect.currentframe()
        count = 0
        try:
            frame = frame.f_back
            while frame is not None:
                for value in frame.f_locals.values():
                    if (
                        isinstance(value, dict)
                        and value.keys() == evidence_module.EVIDENCE_SCHEMAS.keys()
                        and all(isinstance(rows, list) for rows in value.values())
                    ):
                        count += sum(len(rows) for rows in value.values())
                frame = frame.f_back
        finally:
            del frame
        retained_counts.append(count)
        validated_sizes.append(evidence.facts.height)
        # Instrument, but never replace or bypass, the real closure validator.
        original_validate(evidence)

    monkeypatch.setattr(evidence_module, "_validate_relations", instrument_validation)
    result = evidence_module.normalize_provenance(
        provenance, stations=artifact.stations, station_products=artifact.station_products
    )
    metadata_facts = {f"metadata.{field.source_field}" for field in BR_ANA_METADATA_FIELDS}
    actual_metadata_facts = {name for name in expected.facts["name"] if name.startswith("metadata.")}
    assert actual_metadata_facts == metadata_facts
    source_metadata_extensions = {"source.ana.station_elevation_field_context"}
    assert source_metadata_extensions <= set(expected.facts["name"])
    assert expected.facts.height - len(metadata_facts) - len(source_metadata_extensions) == 107578
    assert validated_sizes == [107578 + len(metadata_facts) + len(source_metadata_extensions)]
    assert retained_counts == [0], "Raw relation row buffers overlap full national closure validation"
    assert result.header.model_dump(exclude={"files"}) == expected.header.model_dump(exclude={"files"})
    assert result.header.files.keys() == expected.header.files.keys()
    for filename, actual_file in result.header.files.items():
        expected_file = expected.header.files[filename]
        assert actual_file.path == expected_file.path
        assert actual_file.row_count == expected_file.row_count
        assert actual_file.schema_version == expected_file.schema_version
    for name in evidence_module.EVIDENCE_SCHEMAS:
        pl_testing.assert_frame_equal(getattr(result, name), getattr(expected, name))
