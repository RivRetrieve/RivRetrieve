"""Pre-split public artifacts must not acquire new publication-service identities."""

import json
import shutil
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery, export_bundle
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.store import ObservationStoreRefusedError, StoreRoot, validation
from rivretrieve._internal.store.accumulation import StoreUpdate, accumulate
from tests.store.test_integrity import _resign

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_ARTIFACT_ARCHIVE = Path("tests/test_data/french_combined_artifacts.tar.xz")
_BUNDLES = (
    "combined-station-selection.bundle",
    "empty-selection.bundle",
    "unrestricted-empty-selection.bundle",
    "context-only-empty-selection.bundle",
    "hydroportail-selection.bundle",
    "hubeau-daily-selection.bundle",
    "hydroportail-result-receipts-False.bundle",
    "hydroportail-result-receipts-True.bundle",
    "hubeau-daily-result-receipts-False.bundle",
    "hubeau-daily-result-receipts-True.bundle",
)


@pytest.fixture(scope="module")
def artifacts(retained_evidence_root, tmp_path_factory):
    import tarfile

    root = tmp_path_factory.mktemp("combined-french-artifacts")
    with tarfile.open(retained_evidence_root / _ARTIFACT_ARCHIVE) as archive:
        archive.extractall(root, filter="data")
    return root


def _files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _no_values(*args, **kwargs):
    pytest.fail("stale publication identity reached observation values")


@pytest.mark.parametrize("name", _BUNDLES)
@pytest.mark.derived("tests/test_data/french_combined_artifacts.tar.xz")
def test_combined_bundle_refused_before_values(name, monkeypatch, artifacts):
    path = artifacts / name
    content = path.read_bytes()
    monkeypatch.setattr(export_bundle.pl, "read_parquet", _no_values)
    with pytest.raises(ValueError, match="Unsupported source-series bundle format version"):
        rr.from_bundle(content)
    assert path.read_bytes() == content


@pytest.mark.parametrize("operation", ("status", "reuse", "refresh"))
@pytest.mark.derived("tests/test_data/french_combined_artifacts.tar.xz")
def test_combined_store_refused_before_values_or_network(operation, tmp_path, monkeypatch, artifacts):
    cache = tmp_path / "cache"
    shutil.copytree(artifacts / "store", cache / "fr_hubeau/store")
    before = _files(cache)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache))
    monkeypatch.setattr(validation, "_open_parquet", _no_values)

    class NoNetwork:
        def send(self, request):
            pytest.fail("stale publication identity reached source transport")

    monkeypatch.setattr(discovery, "HttpClient", NoNetwork)
    with pytest.raises(ObservationStoreRefusedError, match="unsupported format revision 7"):
        if operation == "status":
            rr.cache_status("fr_hubeau")
        else:
            selection = rr.find(
                provider="fr_hubeau",
                station="1011000101",
                quantity="discharge",
                frequency="P1D",
                statistic="mean",
            )
            rr.fetch(selection, start="2025-01-03", end="2025-01-03", cache=operation, on_issue="ignore")
    assert _files(cache) == before


@pytest.mark.derived("tests/test_data/french_combined_artifacts.tar.xz")
def test_fixture_bytes_match_baseline_attestation(artifacts):
    import hashlib

    attestation = json.loads((artifacts / "attestation.json").read_text())
    for name in (*_BUNDLES, "capture.py", "capture_unrestricted_empty.py", "capture_context_only_empty.py"):
        content = (artifacts / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == attestation["files"][name]["sha256"]
    for name, content in _files(artifacts / "store").items():
        assert hashlib.sha256(content).hexdigest() == attestation["files"]["cache/fr_hubeau/store/" + name]["sha256"]


@pytest.mark.recorded("tests/test_data/fr_hubeau_size2500/fr_hubeau_1011000101_QmnJ_padded.recording.json")
def test_service_specific_daily_store_and_bundles_round_trip(retained_evidence_root, tmp_path, monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    from polars.testing import assert_frame_equal

    from rivretrieve._internal.recordings import ReplayTransport

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))
    recording = (
        retained_evidence_root / "tests/test_data/fr_hubeau_size2500/fr_hubeau_1011000101_QmnJ_padded.recording.json"
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport((recording,)))
    selection = rr.find(
        provider="fr_hubeau",
        station="1011000101",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    result = rr.fetch(selection, start="2025-01-03", end="2025-01-03", cache="reuse", on_issue="raise")
    assert result.data.height > 0
    manifest = json.loads((tmp_path / "fr_hubeau/store/manifest.json").read_text())
    assert manifest["format_version"] == 11
    assert manifest["publication_service"] == "hubeau"
    assert rr.cache_status("fr_hubeau").exists
    for value in (selection, result):
        content = rr.to_bundle(value)
        with ZipFile(BytesIO(content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        assert manifest["version"] == 5
        assert manifest["publication_service"] == "hubeau"
        restored = rr.from_bundle(content)
        assert_frame_equal(rr.series(restored), rr.series(value))
    assert_frame_equal(rr.from_bundle(rr.to_bundle(result)).data, result.data)

    class NoNetwork:
        def send(self, request):
            pytest.fail("service-specific covered store unexpectedly reached network")

    monkeypatch.setattr(discovery, "HttpClient", NoNetwork)
    concrete = rr.pick(selection, series_id=result.data["series_id"][0], on_issue="ignore")
    repeated = rr.fetch(concrete, start="2025-01-03", end="2025-01-03", cache="reuse", on_issue="raise")
    assert_frame_equal(repeated.data, result.data)


@pytest.mark.derived("tests/test_data/french_combined_artifacts.tar.xz")
def test_context_only_empty_bundle_has_no_direct_french_identity(artifacts):
    from io import BytesIO
    from zipfile import ZipFile

    with ZipFile(BytesIO((artifacts / "context-only-empty-selection.bundle").read_bytes())) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["scope"]["provider_ids"] == []
    assert all(item["provider_id"] != "fr_hubeau" for item in manifest["series"])
    assert all(item["provider_id"] != "fr_hubeau" for item in manifest["locations"])
    assert all("fr_hubeau" not in item["scope"]["provider_ids"] for item in manifest["inventories"])
    assert any(item["header"]["provider_id"] == "fr_hubeau" for item in manifest["catalogue_evidence"])


@pytest.fixture(scope="module")
def _current_carrier_bundle_cache():
    cache: dict[str, tuple[object, bytes, object]] = {}

    def get_carrier(carrier: str):
        cached = cache.get(carrier)
        if cached is not None:
            return cached
        from dataclasses import replace

        import polars as pl

        from rivretrieve._internal.observations import (
            ObservationDataSchema,
            ObservationProvenance,
            ObservationResult,
            Receipts,
        )

        # Author valid current carriers, not rewritten historical exports.
        selection = rr.find(
            provider="fr_hubeau", station="1011000101", quantity="discharge", frequency="P1D", statistic="mean"
        )
        if carrier == "context-only-selection":
            value = rr.find(provider="fr_hubeau", station="1011000101", quantity="temperature", statistic="max")
            assert value.scope.provider_ids == ("fr_hubeau",)
            assert not value.series
            assert not value.known_series
            assert "fr_hubeau" in value.catalogue_provenance_sha256
        elif carrier == "empty-selection":
            value = replace(selection, known_series=(), inventories=(), locations=())
        elif carrier == "result":
            value = ObservationResult(
                data=pl.DataFrame(schema=ObservationDataSchema.polars_schema),
                provenance=ObservationProvenance(source="synthetic", provider_id=ProviderId("fr_hubeau")),
                receipts=Receipts(provider_id=ProviderId("fr_hubeau"), entries=()),
                scope=selection.scope,
            )
        else:
            value = selection
        content = rr.to_bundle(value, include_provenance=(carrier == "context-only-selection"))
        restored = rr.from_bundle(content)
        entry = (value, content, restored)
        cache[carrier] = entry
        return entry

    return get_carrier


@pytest.mark.usefixtures("reuse_packaged_catalogues")
@pytest.mark.parametrize("carrier", ("selection", "empty-selection", "context-only-selection", "result"))
@pytest.mark.parametrize("service", (None, "retired-combined-service"))
def test_current_bundle_refuses_retired_publication_service_before_values(
    carrier, service, monkeypatch, _current_carrier_bundle_cache
):
    from io import BytesIO
    from zipfile import ZipFile

    from polars.testing import assert_frame_equal

    value, content, restored = _current_carrier_bundle_cache(carrier)
    assert restored.scope == value.scope
    assert_frame_equal(rr.series(restored), rr.series(value))
    if carrier == "result":
        assert_frame_equal(restored.data, value.data)

    with ZipFile(BytesIO(content)) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(members["manifest.json"])
    assert manifest["version"] == 6
    assert manifest["publication_service"] == "hubeau"
    if service is None:
        del manifest["publication_service"]
    else:
        manifest["publication_service"] = service
    members["manifest.json"] = json.dumps(manifest).encode()
    destination = BytesIO()
    with ZipFile(destination, "w") as archive:
        for name, member in members.items():
            archive.writestr(name, member)
    monkeypatch.setattr(export_bundle.pl, "read_parquet", _no_values)
    with pytest.raises(ValueError, match="Unsupported publication_service identity"):
        rr.from_bundle(destination.getvalue())


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_current_context_only_empty_bundle_round_trip():
    selection = rr.find(provider="fr_hubeau", station="1011000101", quantity="temperature", statistic="max")
    assert selection.scope.provider_ids == ("fr_hubeau",)
    assert not selection.series
    assert not selection.known_series
    assert "fr_hubeau" in selection.catalogue_provenance_sha256
    archival = rr.to_bundle(selection, include_provenance=True)
    restored = rr.from_bundle(archival)
    assert restored.scope == selection.scope
    assert restored.known_series == selection.known_series
    assert restored.catalogue_provenance_sha256 == selection.catalogue_provenance_sha256
    assert rr.bundle_provenance(archival)["fr_hubeau"].header == rr.provenance("fr_hubeau").header


@pytest.mark.usefixtures("reuse_packaged_catalogues")
@pytest.mark.parametrize("operation", ("status", "reuse", "refresh"))
def test_current_store_revision_still_refuses_retired_publication_service(operation, tmp_path, monkeypatch):
    # Author a current generation, then change only its publication identity.
    # Re-sign this synthetic carrier so the semantic gate, not byte integrity, refuses.
    cache = tmp_path / "cache"
    target = cache / "fr_hubeau/store"
    accumulate(StoreRoot(target), ProviderId("fr_hubeau"), StoreUpdate((), (), (), ()))
    path = target / "manifest.json"
    manifest = json.loads(path.read_text())
    del manifest["publication_service"]
    path.write_text(json.dumps(manifest))
    _resign(target)
    before = _files(cache)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache))
    monkeypatch.setattr(validation, "_open_parquet", _no_values)

    class NoNetwork:
        def send(self, request):
            pytest.fail("retired publication identity reached source transport")

    monkeypatch.setattr(discovery, "HttpClient", NoNetwork)
    with pytest.raises(ObservationStoreRefusedError, match="publication.service") as caught:
        if operation == "status":
            rr.cache_status("fr_hubeau")
        else:
            selection = rr.find(
                provider="fr_hubeau", station="1011000101", quantity="discharge", frequency="P1D", statistic="mean"
            )
            rr.fetch(selection, start="2025-01-03", end="2025-01-03", cache=operation, on_issue="ignore")
    assert caught.value.refusal.kind is validation.StoreRefusalKind.INCOMPATIBLE
    assert caught.value.refusal.defect == "publication_service:expected hubeau"
    assert _files(cache) == before
