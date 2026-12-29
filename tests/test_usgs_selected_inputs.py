"""Selected derived inputs remain distinct from source recordings."""

import pytest

from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt, RetainedInputReference
from rivretrieve._internal.catalogues.inputs import select_catalogue_build_inputs
from rivretrieve._internal.providers.us_usgs import origins
from tests.test_usgs_selected_provenance import selected_graph


def test_selected_native_events_and_support_come_from_declared_roles():
    graph = selected_graph()
    assert origins.selected_native_acquisition_ids(graph) == ("original-0", "original-1")
    support = origins.station_metadata_supporting_inputs(graph)
    assert support["source.station.baseline_identity"] == (
        "maintenance/catalogue/us_usgs/baseline-monitoring-locations.json",
        "maintenance/catalogue/us_usgs/baseline/recovery.receipt.json",
    )
    assert not any("legacy-native.parquet" in paths for paths in support.values())
    bad = graph.model_copy(
        update={
            "fact_bindings": tuple(
                b for b in graph.fact_bindings if b.facts != ("selected.modern_monitoring_locations",)
            )
        }
    )
    with pytest.raises(ValueError, match="Missing selected"):
        origins.selected_native_acquisition_ids(bad)


def test_receipt_selection_adopts_modern_native_recordings_and_baseline_support():
    graph = selected_graph()
    refs = []

    def ref(path, identifier, digest, size, role):
        refs.append(
            RetainedInputReference(
                consumer_path=path,
                archive_repository="https://github.com/RivRetrieve/verification-evidence",
                archive_revision="a" * 40,
                collection_id="synthetic",
                manifest_sha256="c" * 64,
                artifact_id=identifier,
                sha256=digest,
                byte_size=size,
                role=role,
            )
        )

    ref(graph.native_table.repository_path, "modern", "b" * 64, 1, "derived_input")
    for source in graph.source_records:
        for evidence in source.evidence:
            record = evidence.recording
            ref(record.repository_path, record.recording_id.replace(":", "-"), record.sha256, 1, "response_recording")
    support = origins.station_metadata_supporting_inputs(graph)
    paths = {item.consumer_path for item in refs}
    for selected in support.values():
        for path in selected:
            if path not in paths:
                ref(
                    path,
                    "support-" + str(len(refs)),
                    ("f" * 64 if path.endswith("baseline-monitoring-locations.json") else "d" * 64),
                    2 if path.endswith("baseline-monitoring-locations.json") else 1,
                    "research_context",
                )
                paths.add(path)
    receipt = RetainedInputReceipt(
        schema_version=3,
        archive_code_revision="a" * 40,
        code_revision="e" * 40,
        declaration_revision="e" * 40,
        inputs=tuple(refs),
    )
    adopted = select_catalogue_build_inputs(
        graph,
        receipt,
        origins.selected_native_acquisition_ids(graph),
        (("src/rivretrieve/_internal/providers/us_usgs/origins.py", "build_modern_acquisition_provenance"),),
        supporting_inputs={
            path: tuple(fact for fact, paths in support.items() if path in paths)
            for path in {p for paths in support.values() for p in paths}
        },
    )
    baseline_support = [item for item in adopted.inputs if "source.station.baseline_identity" in item.facts]
    assert len(baseline_support) == 2
    assert (
        len([item for item in baseline_support if item.reference.sha256 == "f" * 64 and item.reference.byte_size == 2])
        == 1
    )
