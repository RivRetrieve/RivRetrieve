from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance, verify_provenance_recordings
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.us_usgs import catalogue_build, generate_catalogue
from rivretrieve._internal.providers.us_usgs.plugin import PLUGIN

_CERTIFICATION_SCOPES = catalogue_build.CATALOGUE_PLUGIN.evidence_scopes.certification_scopes


def test_usgs_provenance_names_wdfn_and_verified_source_words() -> None:
    provenance = load_packaged_catalogue_artifact(PLUGIN.catalogue).acquisition_provenance
    assert provenance is not None
    source = provenance.header.source_records[0]
    assert source.issuer == "U.S. Geological Survey"
    assert source.operator == "Water Data for the Nation"
    assert {statement.kind for statement in source.statements} == {"license", "citation"}
    assert provenance.header.native_table.sha256 == "8b5ed4e90e421a6af464e74277084cda26ea47883471c5bbf9e2b6e88235f911"
    assert provenance.header.native_table.byte_size == 1_573_983
    assert provenance.header.withheld_facts == ()


@pytest.mark.governing(*_CERTIFICATION_SCOPES)
def test_usgs_build_rejects_changed_terms_recording(retained_evidence_root: Path, tmp_path: Path) -> None:
    selected = retained_evidence_root / "maintenance/catalogue/us_usgs/selected-acquisitions.json"
    provenance = AcquisitionProvenance.model_validate_json(selected.read_bytes())
    for source in provenance.source_records:
        for item in source.evidence:
            path = Path(item.recording.repository_path)
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(retained_evidence_root / path, target)
    verify_provenance_recordings(provenance, tmp_path)
    target = tmp_path / "tests/test_data/usgs_nwis_terms_licence-1.html"
    target.write_bytes(target.read_bytes() + b"changed")
    with pytest.raises(FatalContractError, match="usgs_nwis_terms_licence.*digest mismatch"):
        verify_provenance_recordings(provenance, tmp_path)


@pytest.fixture
def modern_publication_arguments(
    retained_evidence_root: Path,
    catalogue_input_receipt,
    catalogue_build_inputs,
    tmp_path: Path,
) -> list[str]:
    handoff = retained_evidence_root / "maintenance/catalogue/us_usgs"
    selected = handoff / "selected-acquisitions.json"
    provenance = AcquisitionProvenance.model_validate_json(selected.read_bytes())
    build_inputs = tmp_path / "build-inputs.json"
    build_inputs.write_text(catalogue_build_inputs(provenance).model_dump_json())
    input_receipt = tmp_path / "input-receipt.json"
    input_receipt.write_text(catalogue_input_receipt.model_dump_json())
    return [
        "--build-inputs",
        str(build_inputs),
        "--input-receipt",
        str(input_receipt),
        "--native",
        str(handoff / "modern-native.parquet"),
        "--evidence-root",
        str(retained_evidence_root),
        "--out",
        str(tmp_path / "out"),
    ]


@pytest.mark.governing(*_CERTIFICATION_SCOPES)
def test_usgs_cli_rejects_native_byte_substitution(modern_publication_arguments: list[str], tmp_path: Path) -> None:
    arguments = modern_publication_arguments
    index = arguments.index("--native") + 1
    native = tmp_path / "changed-native.parquet"
    native.write_bytes(Path(arguments[index]).read_bytes() + b"changed")
    arguments[index] = str(native)
    with pytest.raises(FatalContractError, match="native table digest mismatch: expected .* observed"):
        generate_catalogue.main(arguments)


@pytest.mark.governing(*_CERTIFICATION_SCOPES)
def test_usgs_cli_invokes_recording_verification(
    modern_publication_arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def reject(*_args: object) -> None:
        raise FatalContractError("recording verification invoked")

    monkeypatch.setattr(catalogue_build, "verify_provenance_recordings", reject)
    with pytest.raises(FatalContractError, match="recording verification invoked"):
        generate_catalogue.main(modern_publication_arguments)
