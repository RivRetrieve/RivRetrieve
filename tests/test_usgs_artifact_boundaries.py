"""Authored compatibility controls; these are not publisher recordings."""

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest

from rivretrieve._internal import export_bundle
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.us_usgs.plugin import _load_monitoring_locations
from rivretrieve._internal.publication_identity import publication_identity_fields
from rivretrieve._internal.selection import _Selection
from rivretrieve._internal.source_series import SeriesScope
from rivretrieve._internal.store.accumulation import StoreUpdate, accumulate
from rivretrieve._internal.store.validation import StoreRoot, validate_store


@pytest.mark.parametrize(
    "providers,expected",
    [
        ((), {}),
        (("no_nve", "fr_hydroportail"), {}),
        (("us_usgs",), {}),
        (("fr_hubeau",), {"publication_service": "hubeau"}),
        (("us_usgs", "fr_hubeau", "us_usgs"), {"publication_service": "hubeau"}),
    ],
)
def test_independent_identity_fields(providers, expected):
    assert publication_identity_fields(iter(providers)) == expected


@pytest.mark.parametrize("providers", [("us_usgs",), ("fr_hubeau",), ("us_usgs", "fr_hubeau")])
def test_empty_selection_bundle_round_trip(providers):
    selection = _Selection(scope=SeriesScope(provider_ids=providers))
    content = export_bundle.encode_bundle(selection)
    with ZipFile(BytesIO(content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    for field, value in publication_identity_fields(providers).items():
        assert manifest[field] == value
    assert "usgs_publication_service" not in manifest
    assert export_bundle.decode_bundle(content) == selection


@pytest.mark.parametrize("provider", ["us_usgs", "fr_hubeau", "no_nve"])
def test_new_empty_store_declares_only_its_service(provider, tmp_path):
    store = StoreRoot(tmp_path / "store")
    accumulate(store, ProviderId(provider), StoreUpdate((), (), (), ()))
    raw = json.loads((store / "manifest.json").read_text())
    fields = {k: v for k, v in raw.items() if k.endswith("publication_service")}
    assert fields == publication_identity_fields((provider,))
    assert validate_store(store, ProviderId(provider)).manifest.provider_id == provider


@pytest.mark.parametrize("mutation", ["missing_hash", "wrong_hash", "wrong_shape", "wrong_station"])
def test_monitoring_location_composition_refuses_corrupt_identity_map(tmp_path, mutation):
    content = b'{"07374000":"USGS-07374000"}'
    if mutation == "wrong_shape":
        content = b"[]"
    elif mutation == "wrong_station":
        content = b'{"07374000":"USGS-00000000"}'
    digest = hashlib.sha256(content).hexdigest() if mutation != "wrong_hash" else "0" * 64
    distribution = [] if mutation == "missing_hash" else [{"contentUrl": "monitoring_locations.json", "sha256": digest}]
    (tmp_path / "monitoring_locations.json").write_bytes(content)
    (tmp_path / "croissant.json").write_text(json.dumps({"distribution": distribution}))
    with pytest.raises(FatalContractError, match="monitoring-location"):
        _load_monitoring_locations(tmp_path)
    assert (tmp_path / "monitoring_locations.json").read_bytes() == content
