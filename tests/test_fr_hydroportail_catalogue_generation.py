import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import decode_inventory, read_inventory

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("maintenance/catalogue/fr_hydroportail/evidence")


def station_body():
    return [
        {
            "bookmarkCode": "SITE",
            "entityType": "site",
            "coordinates": {"x": 99, "y": 55},
            "stations": [
                {
                    "bookmarkCode": "FULL000001",
                    "entityType": "station",
                    "label": "Native label",
                    "entityStatus": "closed",
                    "isEntityAccessLimited": False,
                    "coordinates": {"x": 1.1234567, "y": None},
                }
            ],
        }
    ]


def decode(body):
    return decode_inventory(json.dumps(body).encode(), RetrievedAt(datetime(2026, 9, 21, tzinfo=UTC)))


def test_native_station_coordinates_never_use_site_coordinates():
    row = decode(station_body()).data.row(0, named=True)
    assert row["bookmarkCode"] == "FULL000001"
    assert row["site_code"] == "SITE"
    assert row["x"] == 1.1234567
    assert row["y"] is None
    assert row["entityStatus"] == "closed"


def test_population_is_not_frozen():
    body = station_body()
    second = json.loads(json.dumps(body[0]))
    second["bookmarkCode"] = "ANOTHER_SITE"
    second["stations"][0]["bookmarkCode"] = "ANOTHER_FULL_CODE"
    assert decode(body + [second]).data.height == 2


def test_duplicate_full_identity_refused():
    body = station_body()
    body[0]["stations"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        decode(body)


@pytest.mark.parametrize("value", [True, float("nan"), 181, "1.2"])
def test_invalid_coordinate_refused(value):
    body = station_body()
    body[0]["stations"][0]["coordinates"]["x"] = value
    with pytest.raises(ValueError, match="coordinate"):
        decode(body)


@pytest.mark.governing("maintenance/catalogue/fr_hydroportail/evidence")
def test_retained_capture_identity(retained_evidence_root):
    native, receipt = read_inventory(
        retained_evidence_root / EVIDENCE / "national-tests.body",
        retained_evidence_root / EVIDENCE / "national-tests.receipt.json",
    )
    assert native.data.height > 0
    assert receipt["params"]["hydro_entities_search[test]"] == "1"


@pytest.mark.parametrize(
    ("field", "value"), [("entityStatus", "guessed"), ("label", None), ("isEntityAccessLimited", "false")]
)
def test_invalid_native_metadata_refused(field, value):
    body = station_body()
    body[0]["stations"][0][field] = value
    with pytest.raises(ValueError, match="metadata"):
        decode(body)


@pytest.mark.derived("maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz")
@pytest.mark.governing("maintenance/catalogue/fr_hydroportail/evidence")
def test_history_projection_keeps_only_native_scopes(retained_evidence_root):
    import lzma

    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import (
        decode_availability,
        project_availability,
    )

    history = decode_availability(
        lzma.decompress(
            (
                retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
            ).read_bytes()
        )
    )
    native, _ = read_inventory(
        retained_evidence_root / EVIDENCE / "national-tests.body",
        retained_evidence_root / EVIDENCE / "national-tests.receipt.json",
    )
    pairs = project_availability(tuple(native.data["bookmarkCode"].to_list()), history)
    expected_witnesses = {
        (p.code_station, p.product_id) for p in history.pairs if p.basis == "historical_positive_witness"
    }
    assert {(p.station_id, p.product_id) for p in pairs if p.status == "available"} == expected_witnesses
    old = {(p.code_station, p.product_id): p for p in history.pairs}
    for pair in pairs:
        prior = old.get((pair.station_id, pair.product_id))
        assert pair.acquisitions == (
            tuple(a for a in prior.acquisitions if a.role == "historical_check") if prior else ()
        )
        assert all(a.role == "historical_check" for a in pair.acquisitions)
        if not pair.acquisitions:
            assert pair.status == "history_unchecked"
            assert pair.witness_points is None


@pytest.mark.parametrize("mutation", ["missing_x", "blank_station", "blank_site"])
def test_missing_required_native_identity_or_coordinate_is_not_null(mutation):
    body = station_body()
    if mutation == "missing_x":
        del body[0]["stations"][0]["coordinates"]["x"]
    elif mutation == "blank_station":
        body[0]["stations"][0]["bookmarkCode"] = "   "
    else:
        body[0]["bookmarkCode"] = "   "
    with pytest.raises(ValueError):
        decode(body)


@pytest.mark.governing("maintenance/catalogue/fr_hydroportail/evidence")
def test_source_capture_receipt_tamper_refused(retained_evidence_root, tmp_path):
    receipt = json.loads((retained_evidence_root / EVIDENCE / "national-tests.receipt.json").read_bytes())
    receipt["bytes"] += 1
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="identity mismatch"):
        read_inventory(retained_evidence_root / EVIDENCE / "national-tests.body", path)


@pytest.mark.usefixtures("reuse_packaged_catalogues")
@pytest.mark.parametrize("quantity", ["discharge", "stage"])
def test_packaged_catalogue_exposes_independent_source_variants(quantity):
    import rivretrieve as rr
    from rivretrieve._internal.source_series import stable_id

    selection = rr.find(provider="fr_hydroportail", station="Y251002001", quantity=quantity, statistic="instantaneous")
    expected = {"raw", "validated", "pre_validated_and_validated", "most_valid"}
    assert set(rr.series(selection)["variant"]) == expected
    namespace = "fr_hydroportail/Q" if quantity == "discharge" else "fr_hydroportail/H"
    for variant in expected:
        selected = rr.pick(selection, variant=variant)
        assert len(selected.series) == 1
        source = selected.series[0]
        assert source.identity.published_id == variant
        assert source.series_id == stable_id("fr_hydroportail", "Y251002001", namespace, variant)
    assert len({item.series_id for item in selection.series}) == 4


@pytest.mark.derived("maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz")
def test_catalogue_availability_witnesses_remain_raw_scoped(
    retained_evidence_root,
):
    import lzma

    import polars as pl

    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import decode_availability

    root = ROOT
    packaged = root / "src/rivretrieve/_internal/providers/fr_hydroportail/catalogue"
    pairs = pl.read_parquet(packaged / "station_products.parquet")
    ledger = decode_availability(
        lzma.decompress(
            (
                retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
            ).read_bytes()
        )
    )
    witnessed = {(p.code_station, p.product_id) for p in ledger.pairs if p.basis == "historical_positive_witness"}
    available = pairs.filter(pl.col("availability") == "available")
    assert set(available.select("station_id", "product_id").iter_rows()) == witnessed
    assert all("raw" in reason for reason in pairs["availability_reason"])
    assert set(pairs["availability"]) == {"available", "unknown"}

    import rivretrieve as rr

    for station, product in sorted(witnessed)[:2]:
        selection = rr.find(
            provider="fr_hydroportail",
            station=station,
            quantity="discharge" if product.startswith("discharge") else "stage",
        )
        for variant in ("validated", "pre_validated_and_validated", "most_valid"):
            selected = rr.pick(selection, variant=variant)
            assert len(selected.series) == 1
            # Catalogue membership does not establish bounded observation coverage.
            assert all(inventory.window is None for inventory in selected.inventories)
            assert all(inventory.completeness == "incomplete" for inventory in selected.inventories)


def test_build_catalogue_verifies_retained_parquet_bytes_without_reserializing(tmp_path: Path) -> None:
    import hashlib
    from io import BytesIO

    import polars as pl

    from rivretrieve._internal.acquisition_provenance import (
        EvidenceReference,
        MaterialIdentity,
        NativeTableIdentity,
        RecordingReference,
    )
    from rivretrieve._internal.catalogues.native import NativeTable, read_native_table
    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import (
        AvailabilitySummary,
        HistoricalAvailability,
        build_catalogue,
    )
    from rivretrieve._internal.providers.fr_hydroportail.origins import STATION_CATALOGUE_ORIGINS

    native = decode(station_body())
    parquet_path = tmp_path / "native.parquet"
    native.data.write_parquet(parquet_path, compression="uncompressed")
    raw_bytes = parquet_path.read_bytes()

    reencoded = BytesIO()
    native.data.write_parquet(reencoded)
    assert raw_bytes != reencoded.getvalue()

    loaded = read_native_table(parquet_path)
    identity = NativeTableIdentity(
        repository_path="src/rivretrieve/_internal/providers/fr_hydroportail/catalogue/native.parquet",
        revision="eb2b4fcb3a38875329225b7dbe5f949216c01599",
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
        byte_size=len(raw_bytes),
    )
    historical = HistoricalAvailability(
        native_table=MaterialIdentity(
            filename="native.parquet",
            sha256="0" * 64,
            byte_count=1,
        ),
        pairs=(),
        research_head="0" * 40,
        schema_version=1,
        scope="test",
        summary=AvailabilitySummary(available=0, by_status={}, pairs=0, stations=0, unknown=0),
    )
    receipt = {
        "url": "https://hydro.eaufrance.fr/rechercher/ajax/entites-hydrometriques",
        "params": {"hydro_entities_search[test]": "1"},
        "retrieved_at": "2026-09-21T09:12:38.642307+00:00",
        "content_type": "application/json",
        "bytes": 123,
        "sha256": "1" * 64,
    }
    documents = tuple(
        EvidenceReference(
            evidence_id=name,
            description=description,
            recording=RecordingReference(
                recording_id=name,
                repository_path=f"maintenance/catalogue/fr_hydroportail/evidence/{name}.body",
                source_url=f"https://hydro.eaufrance.fr/{name}",
                retrieved_at=datetime(2026, 9, 21, tzinfo=UTC),
                media_type="text/javascript" if name.endswith(".js") else "text/html",
                sha256="2" * 64,
            ),
        )
        for name, description in (
            ("about", "About HydroPortail"),
            ("legal", "HydroPortail legal notice"),
            ("chunk-8529.fdb00780.js", "GeoJSON coordinate semantics"),
        )
    )

    generated = build_catalogue(
        loaded,
        STATION_CATALOGUE_ORIGINS,
        historical,
        receipt,
        documents,
        identity,
        native_bytes=raw_bytes,
    )
    assert generated.stations.height == 1
    assert generated.acquisition_provenance.native_table == identity

    with pytest.raises(ValueError, match="native table differs from committed acquisition identity"):
        build_catalogue(
            loaded,
            STATION_CATALOGUE_ORIGINS,
            historical,
            receipt,
            documents,
            identity,
            native_bytes=raw_bytes + b"tampered",
        )

    mutated = NativeTable(loaded.data.with_columns(pl.lit("OTHER").alias("label")))
    with pytest.raises(ValueError, match="native table differs from committed acquisition identity"):
        build_catalogue(
            mutated,
            STATION_CATALOGUE_ORIGINS,
            historical,
            receipt,
            documents,
            identity,
            native_bytes=raw_bytes,
        )

    wrong_dtype = NativeTable(loaded.data.with_columns(pl.col("x").cast(pl.Float32)))
    with pytest.raises(ValueError, match="native table differs from committed acquisition identity"):
        build_catalogue(
            wrong_dtype,
            STATION_CATALOGUE_ORIGINS,
            historical,
            receipt,
            documents,
            identity,
            native_bytes=raw_bytes,
        )

    with pytest.raises(TypeError):
        build_catalogue(  # type: ignore[missing-argument]
            loaded,
            STATION_CATALOGUE_ORIGINS,
            historical,
            receipt,
            documents,
            identity,
        )


def _instantaneous_pair() -> dict[str, object]:
    return {
        "code_station": "EXAMPLE",
        "product_id": "discharge_instantaneous",
        "availability": "available",
        "basis": "publisher_count",
        "status": "available",
        "published_count_or_new_witness_points": 1,
        "acquisitions": [
            {
                "http_status": 200,
                "material": {"filename": "example.body", "byte_count": 1, "sha256": "a" * 64},
                "media_type": "application/json",
                "method": "http_request",
                "reference": "example.receipt.json",
                "requested_from": [
                    "https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr?"
                    "code_entite=EXAMPLE&size=1&fields=code_station&grandeur_hydro=Q"
                ],
                "retrieved_at_start": "2026-01-01T00:00:00+00:00",
                "role": "publisher_count",
            }
        ],
    }


def test_historical_query_rejects_an_extra_source_filter() -> None:
    import copy

    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import parse_historical_pair_availability

    pair = _instantaneous_pair()
    parse_historical_pair_availability(pair)
    row = copy.deepcopy(pair)
    row["basis"] = "historical_positive_witness"
    acquisitions = row["acquisitions"]
    assert isinstance(acquisitions, list)
    historical = copy.deepcopy(acquisitions[0])
    historical["role"] = "historical_check"
    historical["requested_from"] = [
        "https://hydro.eaufrance.fr/stationhydro/ajax/EXAMPLE/series?"
        "hydro_series[startAt]=01/01/2026&hydro_series[endAt]=01/01/2026&"
        "hydro_series[variableType]=simple_and_interpolated_and_hourly_variable&"
        "hydro_series[simpleAndInterpolatedAndHourlyVariable]=Q&hydro_series[statusData]=raw"
    ]
    acquisitions.append(historical)
    parse_historical_pair_availability(row)
    acquisitions[1]["requested_from"][0] += "&extra_filter=changed"
    with pytest.raises(ValueError, match="unexpected historical request parameters"):
        parse_historical_pair_availability(row)


def test_hydroportail_decoder_skips_hubeau_rows_while_validating_global_summary() -> None:
    import copy

    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import decode_availability

    inst = _instantaneous_pair()
    hubeau_row = {
        "code_station": "HUBEAU01",
        "product_id": "discharge_daily_mean",
        "availability": "unknown",
        "basis": "publisher_count",
        "status": "empty_no_data_published",
        "published_count_or_new_witness_points": 0,
        "acquisitions": [],
    }
    document = {
        "native_table": {"filename": "native.parquet", "byte_count": 1, "sha256": "b" * 64},
        "pairs": [inst, hubeau_row],
        "research_head": "c" * 40,
        "schema_version": 1,
        "scope": "synthetic",
        "summary": {
            "available": 1,
            "by_status": {"available": 1, "empty_no_data_published": 1},
            "pairs": 2,
            "stations": 2,
            "unknown": 1,
        },
    }
    decoded = decode_availability(json.dumps(document))
    assert len(decoded.pairs) == 1
    assert decoded.pairs[0].product_id == "discharge_instantaneous"
    assert decoded.summary.pairs == 1
    assert decoded.summary.stations == 1
    assert decoded.summary.available == 1
    assert decoded.summary.unknown == 0
    assert dict(decoded.summary.by_status) == {"available": 1}

    bad_summary = copy.deepcopy(document)
    bad_summary["summary"]["unknown"] = 0
    with pytest.raises(ValueError, match="availability ledger accounting mismatch"):
        decode_availability(json.dumps(bad_summary))


@pytest.mark.derived("maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz")
def test_reviewed_ledger_retains_hydroportail_status_partition(retained_evidence_root: Path) -> None:
    import lzma

    from rivretrieve._internal.providers.fr_hydroportail.generate_catalogue import PRODUCTS, decode_availability

    ledger = decode_availability(
        lzma.decompress(
            (
                retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
            ).read_bytes()
        )
    )
    assert ledger.summary.by_status == {
        "available": 5683,
        "empty_in_both_history_windows": 524,
        "history_check_failed": 97,
        "recent_window_empty_history_unchecked": 6604,
    }
    assert ledger.summary.pairs == 12908
    assert {pair.product_id for pair in ledger.pairs} == set(PRODUCTS)
    failed = next(
        pair
        for pair in ledger.pairs
        if pair.code_station == "J783301020" and pair.product_id == "discharge_instantaneous"
    )
    assert failed.status == "history_check_failed"
    assert failed.basis == "replacement_window_failure_prior_empty_claim_unverified"
    assert [acquisition.http_status for acquisition in failed.acquisitions] == [200, 500, 200]
    assert failed.availability == "unknown"
