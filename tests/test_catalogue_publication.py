"""Unit tests for shared offline catalogue publication, verified JSON, input, and metadata helpers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError


def _write_verified_json_catalogue(
    directory: Path,
    filename: str,
    payload: bytes,
    *,
    digest_override: str | None = None,
    duplicate_entry: bool = False,
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(payload)
    digest = digest_override if digest_override is not None else hashlib.sha256(payload).hexdigest()
    entry = {"contentUrl": filename, "sha256": digest}
    distribution = [entry, dict(entry)] if duplicate_entry else [entry]
    (directory / "croissant.json").write_text(json.dumps({"distribution": distribution}), encoding="utf-8")


def test_load_verified_catalogue_json_accepts_valid_file(tmp_path: Path) -> None:
    payload = b'{"S1": [1, 2]}'
    _write_verified_json_catalogue(tmp_path, "station_codes.json", payload)

    assert load_verified_catalogue_json(tmp_path, "station_codes.json", label="test") == {"S1": [1, 2]}


@pytest.mark.parametrize(
    ("setup", "match"),
    [
        ("missing_descriptor", "croissant.json"),
        ("missing_entry", "digest"),
        ("duplicate_entry", "digest"),
        ("empty_digest", "digest"),
        ("missing_target", "unreadable"),
        ("checksum_mismatch", "checksum mismatch"),
        ("malformed_json", "invalid JSON"),
        ("non_object", "non-empty JSON object"),
        ("empty_object", "non-empty JSON object"),
    ],
)
def test_load_verified_catalogue_json_rejects_invalid_inputs(tmp_path: Path, setup: str, match: str) -> None:
    if setup == "missing_descriptor":
        (tmp_path / "station_codes.json").write_bytes(b'{"S1": 1}')
    elif setup == "missing_entry":
        (tmp_path / "station_codes.json").write_bytes(b'{"S1": 1}')
        (tmp_path / "croissant.json").write_text(json.dumps({"distribution": []}), encoding="utf-8")
    elif setup == "duplicate_entry":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b'{"S1": 1}', duplicate_entry=True)
    elif setup == "empty_digest":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b'{"S1": 1}', digest_override="")
    elif setup == "missing_target":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b'{"S1": 1}')
        (tmp_path / "station_codes.json").unlink()
    elif setup == "checksum_mismatch":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b'{"S1": 1}', digest_override="0" * 64)
    elif setup == "malformed_json":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b"{not-json")
    elif setup == "non_object":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b"[1, 2]")
    elif setup == "empty_object":
        _write_verified_json_catalogue(tmp_path, "station_codes.json", b"{}")

    with pytest.raises(FatalContractError, match=match):
        load_verified_catalogue_json(tmp_path, "station_codes.json", label="test")


def test_build_catalogue_metadata_includes_extra_files_in_single_pass() -> None:
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from tests.test_catalogue_build_provenance import _publication_build, _publication_components

    provenance, origins, files, native, fields = _publication_components()
    extra_bytes = b'{"001":[42]}\n'
    metadata = build_catalogue_metadata(
        provenance,
        origins,
        files,
        build_inputs=_publication_build(),
        native_table=native,
        metadata_fields=fields,
        extra_files={"station_codes.json": extra_bytes},
    )

    assert "station_codes.json" not in metadata
    descriptor = json.loads(metadata["croissant.json"])
    by_url = {item["contentUrl"]: item for item in descriptor["distribution"]}
    assert "station_codes.json" in by_url
    assert by_url["station_codes.json"]["sha256"] == hashlib.sha256(extra_bytes).hexdigest()


@pytest.mark.parametrize("colliding_name", ["provider.json", "provenance.json", "croissant.json"])
def test_build_catalogue_metadata_rejects_extra_files_collision(colliding_name: str) -> None:
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from tests.test_catalogue_build_provenance import _publication_build, _publication_components

    provenance, origins, files, native, fields = _publication_components()

    with pytest.raises(FatalContractError, match="collide"):
        build_catalogue_metadata(
            provenance,
            origins,
            files,
            build_inputs=_publication_build(),
            native_table=native,
            metadata_fields=fields,
            extra_files={colliding_name: b"{}"},
        )


def test_build_catalogue_metadata_projects_native_source_facts_automatically() -> None:
    import polars as pl

    from rivretrieve._internal.catalogues.evidence import EVIDENCE_FILENAMES, EvidenceHeader
    from rivretrieve._internal.catalogues.evidence_encoding import parse_catalogue_evidence, reconstruct_provenance
    from rivretrieve._internal.catalogues.native import NativeTable
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from rivretrieve._internal.catalogues.station_metadata import MetadataField
    from tests.test_catalogue_build_provenance import _publication_build, _publication_components

    provenance, origins, files, native, _ = _publication_components()
    native = NativeTable(native.data.with_columns(pl.lit("River One").alias("river_name")))
    fields = (MetadataField("water_body_name", "river_name", source_facts=("native.latitude",)),)
    metadata = build_catalogue_metadata(
        provenance,
        origins,
        files,
        build_inputs=_publication_build(),
        native_table=native,
        metadata_fields=fields,
    )
    reconstructed = reconstruct_provenance(
        parse_catalogue_evidence(
            EvidenceHeader.model_validate_json(metadata["provenance.json"]),
            {name: metadata[name] for name in EVIDENCE_FILENAMES.values()},
        )
    )
    meta_binding = next(b for b in reconstructed.fact_bindings if b.fact_group.startswith("metadata."))
    assert meta_binding.transformation is not None
    assert meta_binding.transformation.executable is not None
    assert meta_binding.transformation.executable.repository_path == (
        "src/rivretrieve/_internal/catalogues/station_metadata.py"
    )
    assert meta_binding.transformation.executable.symbol == "build_station_metadata"
    assert [ref.fact for ref in meta_binding.transformation.external_inputs] == ["native.latitude"]


def test_build_catalogue_metadata_rejects_missing_native_column_with_source_facts() -> None:
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from rivretrieve._internal.catalogues.station_metadata import MetadataField
    from tests.test_catalogue_build_provenance import _publication_build, _publication_components

    provenance, origins, files, native, _ = _publication_components()
    fields = (MetadataField("water_body_name", "absent_col", source_facts=("native.latitude",)),)

    with pytest.raises(FatalContractError, match="explicit station metadata projection"):
        build_catalogue_metadata(
            provenance,
            origins,
            files,
            build_inputs=_publication_build(),
            native_table=native,
            metadata_fields=fields,
        )


def test_publish_catalogue_dir_writes_all_files_and_stays_atomic_on_error(tmp_path: Path) -> None:
    from io import BytesIO

    import polars as pl

    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from tests.test_catalogue_build_provenance import _publication_build, _publication_components

    provenance, origins, files, native, fields = _publication_components()
    provider_info = json.loads(files["provider.json"])
    products = pl.read_parquet(BytesIO(files["products.parquet"]))
    stations = pl.read_parquet(BytesIO(files["stations.parquet"]))
    station_products = pl.read_parquet(BytesIO(files["station_products.parquet"]))
    extra_bytes = b'{"001":[7]}\n'

    failing_out = tmp_path / "should-not-exist"

    def _fail_verify(_metadata: object) -> None:
        raise FatalContractError("verify failed")

    with pytest.raises(FatalContractError, match="verify failed"):
        publish_catalogue_dir(
            failing_out,
            provider_info=provider_info,
            products=products,
            stations=stations,
            station_products=station_products,
            provenance=provenance,
            origins=origins,
            build_inputs=_publication_build(),
            native_table=native,
            metadata_fields=fields,
            extra_files={"station_codes.json": extra_bytes},
            verify_metadata=_fail_verify,
        )
    assert not failing_out.exists()

    out = tmp_path / "published"
    metadata = publish_catalogue_dir(
        out,
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        provenance=provenance,
        origins=origins,
        build_inputs=_publication_build(),
        native_table=native,
        metadata_fields=fields,
        extra_files={"station_codes.json": extra_bytes},
    )
    assert (out / "station_codes.json").read_bytes() == extra_bytes
    assert (out / "croissant.json").read_bytes() == metadata["croissant.json"]
    assert load_verified_catalogue_json(out, "station_codes.json", label="test") == {"001": [7]}


def test_guard_catalogue_output_dir_enforces_boundaries(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir

    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    valid_out = tmp_path / "out-new"
    assert guard_catalogue_output_dir(valid_out, evidence_root) == valid_out.resolve()

    repo_root = tmp_path / "repo"
    (repo_root / ".git").mkdir(parents=True)
    with pytest.raises(FatalContractError, match="outside source checkouts"):
        guard_catalogue_output_dir(repo_root / "nested", evidence_root)

    with pytest.raises(FatalContractError, match="separate from retained inputs"):
        guard_catalogue_output_dir(evidence_root / "inside", evidence_root)

    with pytest.raises(FatalContractError, match="separate from retained inputs"):
        guard_catalogue_output_dir(tmp_path, evidence_root)

    existing_empty = tmp_path / "empty-dir"
    existing_empty.mkdir()
    with pytest.raises(FatalContractError, match="new path separate from retained inputs"):
        guard_catalogue_output_dir(existing_empty, evidence_root)
    assert guard_catalogue_output_dir(existing_empty, evidence_root, allow_empty_existing=True) == (
        existing_empty.resolve()
    )

    existing_file = tmp_path / "existing-file"
    existing_file.write_text("x", encoding="utf-8")
    with pytest.raises(FatalContractError, match="new path separate from retained inputs"):
        guard_catalogue_output_dir(existing_file, evidence_root, allow_empty_existing=True)

    (existing_empty / "child.txt").write_text("y", encoding="utf-8")
    with pytest.raises(FatalContractError, match="new path separate from retained inputs"):
        guard_catalogue_output_dir(existing_empty, evidence_root, allow_empty_existing=True)


def _terminal_receipt(body: bytes, *, url: str = "https://example.org/item", content_type: str = "text/html") -> dict:
    return {
        "fresh_acquisition": True,
        "stopped": "terminal_response",
        "document": {"url": url, "kind": "station"},
        "hops": [
            {
                "hop": 0,
                "status": 200,
                "requested_url": url,
                "executed_url": url,
                "body_file": "hop-0.body",
                "sha256": hashlib.sha256(body).hexdigest(),
                "byte_size": len(body),
                "headers": {"Content-Type": content_type},
                "body_received_at": "2026-09-21T10:00:00+00:00",
            }
        ],
    }


def test_verify_terminal_http_receipt_accepts_html_and_json() -> None:
    from rivretrieve._internal.catalogues.inputs import verify_terminal_http_receipt

    html_body = b"<html>ok</html>"
    html_receipt = json.dumps(_terminal_receipt(html_body, content_type="text/html; charset=utf-8")).encode("utf-8")
    receipt, received_at, content_type = verify_terminal_http_receipt(
        html_receipt,
        html_body,
        source_url="https://example.org/item",
        media_type_prefix="text/html",
        require_utf8_body=True,
    )
    assert receipt["stopped"] == "terminal_response"
    assert received_at.tzinfo is not None
    assert content_type == "text/html; charset=utf-8"

    json_body = b'{"ok": true}'
    json_doc = _terminal_receipt(json_body, content_type="application/json; charset=utf-8")
    receipt_json, _, media_type = verify_terminal_http_receipt(
        json.dumps(json_doc).encode("utf-8"),
        json_body,
        source_url="https://example.org/item",
        media_type_exact="application/json",
        expected_document={"url": "https://example.org/item", "kind": "station"},
        expected_body_file="hop-0.body",
        reject_duplicate_keys=True,
    )
    assert receipt_json["document"] == {"url": "https://example.org/item", "kind": "station"}
    assert media_type == "application/json; charset=utf-8"


@pytest.mark.parametrize(
    "mutation",
    [
        "bad_fresh",
        "bad_stopped",
        "two_hops",
        "bad_status",
        "bad_url",
        "bad_sha",
        "bad_size",
        "bad_media_type",
        "naive_timestamp",
        "bad_body_file",
        "bad_document",
        "duplicate_key",
        "invalid_utf8",
    ],
)
def test_verify_terminal_http_receipt_rejects_violations(mutation: str) -> None:
    from rivretrieve._internal.catalogues.inputs import verify_terminal_http_receipt

    body = b"\xff\xfe" if mutation == "invalid_utf8" else b'{"ok": true}'
    doc = _terminal_receipt(body, content_type="application/json")
    if mutation == "bad_fresh":
        doc["fresh_acquisition"] = False
    elif mutation == "bad_stopped":
        doc["stopped"] = "redirect"
    elif mutation == "two_hops":
        doc["hops"].append(dict(doc["hops"][0]))
    elif mutation == "bad_status":
        doc["hops"][0]["status"] = 404
    elif mutation == "bad_url":
        doc["hops"][0]["executed_url"] = "https://other.example/item"
    elif mutation == "bad_sha":
        doc["hops"][0]["sha256"] = "0" * 64
    elif mutation == "bad_size":
        doc["hops"][0]["byte_size"] = len(body) + 1
    elif mutation == "bad_media_type":
        doc["hops"][0]["headers"] = {"Content-Type": "text/plain"}
    elif mutation == "naive_timestamp":
        doc["hops"][0]["body_received_at"] = "2026-09-21T10:00:00"
    elif mutation == "bad_body_file":
        doc["hops"][0]["body_file"] = "hop-1.body"
    elif mutation == "bad_document":
        doc["document"] = {"url": "https://example.org/other"}
    raw = b'{"a": 1, "a": 2}' if mutation == "duplicate_key" else json.dumps(doc).encode("utf-8")

    with pytest.raises(FatalContractError, match="acquisition identity"):
        verify_terminal_http_receipt(
            raw,
            body,
            source_url="https://example.org/item",
            media_type_exact="application/json",
            expected_document={"url": "https://example.org/item", "kind": "station"},
            expected_body_file="hop-0.body",
            reject_duplicate_keys=True,
            require_utf8_body=(mutation == "invalid_utf8"),
        )


def test_merge_scoped_metadata_combines_partitions_and_backfills_no_metadata() -> None:
    from datetime import UTC, datetime

    import polars as pl

    from rivretrieve._internal.catalogue_origins import Field, NativeColumn
    from rivretrieve._internal.catalogues.native import NativeTable
    from rivretrieve._internal.catalogues.station_metadata import (
        MetadataField,
        build_station_metadata,
        merge_scoped_metadata,
    )

    stations = pl.DataFrame({"provider_id": ["p", "p"], "station_id": ["S1", "S2"]})
    ts = datetime(2026, 1, 1, tzinfo=UTC)
    part_a = NativeTable(pl.DataFrame({"sid": ["S1"], "station_name": ["Alpha"], "retrieved_at": [ts]}))
    part_b = NativeTable(pl.DataFrame({"sid": ["S1", "S2"], "river": ["River A", "River B"], "retrieved_at": [ts, ts]}))
    frame_a = build_station_metadata(
        "p",
        part_a,
        stations.filter(pl.col("station_id") == "S1"),
        Field(NativeColumn("sid")),
        (MetadataField("station_name", "station_name", source_scope="a"),),
    )
    frame_b = build_station_metadata(
        "p",
        part_b,
        stations,
        Field(NativeColumn("sid")),
        (MetadataField("water_body_name", "river", source_scope="b"),),
    )
    merged = merge_scoped_metadata("p", stations, (frame_a, frame_b))
    s1_roles = dict(merged.filter(pl.col("station_id") == "S1").select("attribute_role", "state").iter_rows())
    s2_roles = dict(merged.filter(pl.col("station_id") == "S2").select("attribute_role", "state").iter_rows())
    assert s1_roles == {
        "station_name": "value",
        "water_body_name": "value",
        "drainage_area": "no_metadata",
        "elevation": "no_metadata",
    }
    assert s2_roles == {
        "station_name": "no_metadata",
        "water_body_name": "value",
        "drainage_area": "no_metadata",
        "elevation": "no_metadata",
    }

    out_of_scope_stations = pl.DataFrame({"provider_id": ["p"], "station_id": ["S1"]})
    with pytest.raises(FatalContractError):
        merge_scoped_metadata("p", out_of_scope_stations, (frame_b,))


def test_product_row_explicit_and_validation_contracts() -> None:
    from rivretrieve._internal.catalogues.products import product_row

    row = product_row(
        "br_ana",
        "discharge_daily_mean_bruto",
        "HidroSerieVazao/v1:Vazao_01..31",
        observed_property="discharge",
        unit="m3/s",
        frequency="P1D",
        statistic="mean",
        period_type="daily",
    )
    assert row == {
        "provider_id": "br_ana",
        "product_id": "discharge_daily_mean_bruto",
        "observed_property": "discharge",
        "frequency": "P1D",
        "statistic": "mean",
        "period_type": "daily",
        "period_anchor": "unknown",
        "unit": "m3/s",
        "native_id": "HidroSerieVazao/v1:Vazao_01..31",
    }

    with pytest.raises(FatalContractError):
        product_row("p", "prod", "nid")
