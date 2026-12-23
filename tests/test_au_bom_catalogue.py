"""Synthetic unit tests for au_bom's catalogue-building logic."""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.au_bom.generate_catalogue import (
    build_products,
    river_gauge_native_table,
    station_native_table,
    timeseries_list_associations,
)
from rivretrieve._internal.providers.au_bom.origins import GEOREFSYSTEM_TO_EPSG_CONVERSION, NativeColumn


def _station_doc(rows: list[list[str]]) -> list[list[str]]:
    header = [
        "station_no",
        "station_name",
        "station_longname",
        "station_latitude",
        "station_longitude",
        "station_georefsystem",
        "site_no",
        "DATA_OWNER",
        "DATA_OWNER_NAME",
        "WDTF_REGULATION",
        "REGULATION_NAME",
    ]
    padded = [row + [""] * (len(header) - len(row)) for row in rows]
    return [header, *padded]


def test_station_native_table_dedupes_within_and_across_lists() -> None:
    discharge = _station_doc(
        [
            ["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"],
            # A duplicate row for the same station_no with slightly different text, as observed live.
            ["225213A", "ABERFELDY BEARDMORE", "Aberfeldy River at Beardmore", "-37.85387", "146.43303", "GDA94 2D"],
            [
                "225213A",
                "ABERFELDY BEARDMORES",
                "Aberfeldy River at Beardmores",
                "-37.853949",
                "146.433164",
                "GDA94 2D",
            ],
        ]
    )
    stage = _station_doc([["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"]])
    temperature = _station_doc([])

    docs = {
        "station_list_discharge": discharge,
        "station_list_stage": stage,
        "station_list_temperature": temperature,
    }
    table, ambiguous = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    assert table.data.height == 2
    assert ambiguous == ("225213A",)
    row = table.data.filter(pl.col("station_no") == "225213A").row(0, named=True)
    # Keeps the first-seen record (discharge list, first occurrence).
    assert row["station_name"] == "ABERFELDY BEARDMORE"


def test_station_native_table_raises_when_truly_empty() -> None:
    empty = _station_doc([])
    docs = {"station_list_discharge": empty, "station_list_stage": empty, "station_list_temperature": empty}
    with pytest.raises(FatalContractError):
        station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))


def test_river_gauge_native_table_scopes_to_witnessed_stations() -> None:
    discharge = _station_doc(
        [
            ["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"],
            ["999999", "Unwitnessed", "Unwitnessed Station", "-10.0", "130.0", "GDA94 2D"],
        ]
    )
    docs = {"station_list_discharge": discharge, "station_list_stage": discharge, "station_list_temperature": discharge}
    all_stations, _ = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    scoped = river_gauge_native_table(all_stations, {"410730"})
    assert scoped.data["station_no"].to_list() == ["410730"]


def test_river_gauge_native_table_raises_if_witnessed_station_is_missing() -> None:
    discharge = _station_doc([["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"]])
    docs = {"station_list_discharge": discharge, "station_list_stage": discharge, "station_list_temperature": discharge}
    all_stations, _ = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    with pytest.raises(FatalContractError):
        river_gauge_native_table(all_stations, {"410730", "does-not-exist"})


def test_timeseries_list_associations_rejects_unexpected_station() -> None:
    doc = [["ts_id", "station_no"], ["1573010", "410730"]]
    with pytest.raises(FatalContractError):
        timeseries_list_associations(doc, product_id="discharge_daily_mean_24hr", station_ids={"999999"})


def test_build_products_has_18_rows_matching_the_settled_scope() -> None:
    products = build_products()
    assert products.height == 18
    by_quantity = products.group_by("observed_property").len().sort("observed_property")
    assert by_quantity["len"].to_list() == [7, 6, 5]  # discharge, stage, water_temperature
    assert set(products["unit"].unique().to_list()) == {"m3/s", "m", "degC"}


def test_describe_catalogue_source_unit_is_boms_native_unit_not_the_canonical_one() -> None:
    """source_unit must be BoM's native unit (cumec/m/°C), not the already-converted canonical one (#965)."""
    from dataclasses import dataclass

    from rivretrieve._internal.providers.au_bom.catalogue_series import describe_catalogue

    @dataclass
    class _StubArtifact:
        products: pl.DataFrame

    descriptions = describe_catalogue(_StubArtifact(products=build_products()))
    source_units = {d.product_id: d.facts[0].source_unit.value for d in descriptions.descriptions}
    assert {source_units[p] for p in source_units if p.startswith("discharge")} == {"cumec"}
    assert {source_units[p] for p in source_units if p.startswith("stage")} == {"m"}
    assert {source_units[p] for p in source_units if p.startswith("water_temperature")} == {"°C"}


def test_georefsystem_to_epsg_conversion_maps_known_and_unknown_values() -> None:
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    native_column = NativeColumn("station_georefsystem")
    cases = {
        "WGS84": "EPSG:4326",
        "WGS84 (3D)": "EPSG:4326",
        "GDA94 2D": "EPSG:4283",
        "MGA Zone 54": "EPSG:4283",
        "AGD66": "EPSG:4202",
        "AMG Zone 58": "EPSG:4202",
        "---": "unknown",
        "something new": "unknown",
    }
    for value, expected in cases.items():
        assert conversion.apply("crs", native_column, {"station_georefsystem": value}) == expected


def test_georefsystem_conversion_rejects_other_canonical_columns() -> None:
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    with pytest.raises(ValueError, match="only defined for crs"):
        conversion.apply("latitude", NativeColumn("station_georefsystem"), {"station_georefsystem": "WGS84"})


def test_georefsystem_conversion_treats_a_missing_value_as_unknown_not_an_error() -> None:
    """Matches build_stations()'s own falsy guard (#965): a null station_georefsystem

    must not crash the origin certifier differently than build_stations() handles the
    exact same missing-field case; both now agree on "unknown".
    """
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    native_column = NativeColumn("station_georefsystem")
    assert conversion.apply("crs", native_column, {"station_georefsystem": None}) == "unknown"
    assert conversion.apply("crs", native_column, {"station_georefsystem": ""}) == "unknown"


def test_station_native_table_preserves_curated_owner_and_regulation_metadata() -> None:
    from rivretrieve._internal.catalogue_origins import Field
    from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
    from rivretrieve._internal.providers.au_bom.origins import STATION_METADATA_FIELDS

    discharge = _station_doc(
        [
            [
                "410730",
                "Cotter R.",
                "Cotter River at Gingera",
                "-35.588",
                "148.822",
                "WGS84 (3D)",
                "S410730",
                "w00068",
                "Icon Water",
                "unreg",
                "Unregulated",
            ],
            [
                "410731",
                "Gudgenby R.",
                "Gudgenby River at Tennent",
                "-35.571",
                "149.069",
                "GDA94 2D",
                "S410731",
                "",
                "",
                "",
                "",
            ],
        ]
    )
    empty = _station_doc([])
    docs = {
        "station_list_discharge": discharge,
        "station_list_stage": empty,
        "station_list_temperature": empty,
    }
    native, ambiguous = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    assert ambiguous == ()
    stations = pl.DataFrame({"provider_id": ["au_bom", "au_bom"], "station_id": ["410730", "410731"]})
    projected, catalog = build_station_metadata_v4(
        "au_bom", native, stations, Field(NativeColumn("station_no")), STATION_METADATA_FIELDS
    )
    assert {entry["source_field"] for entry in catalog} == {
        "station_name",
        "station_longname",
        "station_georefsystem",
        "site_no",
        "DATA_OWNER",
        "DATA_OWNER_NAME",
        "WDTF_REGULATION",
        "REGULATION_NAME",
    }
    rows = {row["station_id"]: row for row in projected.iter_rows(named=True)}
    assert rows["410730"]["station_name"] == "Cotter R."
    assert rows["410730"]["station_longname"] == "Cotter River at Gingera"
    assert rows["410730"]["station_georefsystem"] == "WGS84 (3D)"
    assert rows["410730"]["site_no"] == "S410730"
    assert rows["410730"]["DATA_OWNER"] == "w00068"
    assert rows["410730"]["DATA_OWNER_NAME"] == "Icon Water"
    assert rows["410730"]["WDTF_REGULATION"] == "unreg"
    assert rows["410730"]["REGULATION_NAME"] == "Unregulated"
    assert rows["410731"]["DATA_OWNER"] is None
    assert rows["410731"]["DATA_OWNER_NAME"] is None
    assert rows["410731"]["WDTF_REGULATION"] is None
    assert rows["410731"]["REGULATION_NAME"] is None


def test_read_catalogue_sources_uses_selection_native_revision_and_rejects_invalid(tmp_path) -> None:
    import hashlib
    import json

    from rivretrieve._internal.acquisition_provenance import (
        AuthoredDeclarationInput,
        CodeReference,
        RetainedInputReceipt,
        RetainedInputReference,
    )
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.providers.au_bom.generate_catalogue import (
        PRODUCT_DEFINITIONS,
        read_catalogue_sources,
    )

    evidence_root = tmp_path / "evidence"
    web_dir = evidence_root / "maintenance/catalogue/au_bom/official/web"
    web_dir.mkdir(parents=True)

    station_doc = _station_doc([["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84"]])
    empty_doc = _station_doc([])
    ts_doc = [["ts_id", "station_no"], ["1573010", "410730"]]
    empty_ts = [["ts_id", "station_no"]]
    license_text = "BoM open license"
    citation_text = "BoM citation text"

    bodies: dict[str, bytes] = {
        "station_list_discharge": json.dumps(station_doc).encode("utf-8"),
        "station_list_stage": json.dumps(empty_doc).encode("utf-8"),
        "station_list_temperature": json.dumps(empty_doc).encode("utf-8"),
        "terms_page": f"{license_text}\n{citation_text}".encode(),
    }
    for index, definition in enumerate(PRODUCT_DEFINITIONS):
        bodies[definition.timeseries_list_kind] = json.dumps(ts_doc if index == 0 else empty_ts).encode("utf-8")

    all_stations, _ = station_native_table(
        {
            "station_list_discharge": station_doc,
            "station_list_stage": empty_doc,
            "station_list_temperature": empty_doc,
        },
        retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)),
    )
    native = river_gauge_native_table(all_stations, {"410730"})
    native_rel = "maintenance/catalogue/au_bom/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()

    captures: list[dict[str, object]] = []
    recording_ids: list[str] = []
    body_files: list[tuple[str, bytes, str, str]] = [(native_rel, native_bytes, "derived_input", "native")]
    for kind, raw in bodies.items():
        rel = f"maintenance/catalogue/au_bom/official/web/{kind}.body"
        (evidence_root / rel).write_bytes(raw)
        rec_id = f"rec-{kind}"
        recording_ids.append(rec_id)
        body_files.append((rel, raw, "publisher_original", rec_id))
        captures.append(
            {
                "kind": kind,
                "body": rel,
                "recording": {
                    "recording_id": rec_id,
                    "repository_path": rel,
                    "source_url": f"https://www.bom.gov.au/{kind}",
                    "retrieved_at": "2026-11-02T00:00:00+00:00",
                    "media_type": "text/plain; charset=utf-8" if kind == "terms_page" else "application/json",
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
            }
        )

    selection_rel = "maintenance/catalogue/au_bom/official/catalogue.json"
    pinned_revision = "1" * 40

    def _write_selection_and_receipt(*, native_revision_value: object, include_key: bool, archive_rev: str):
        selection: dict[str, object] = {
            "schema_version": 1,
            "checked_on": "2026-11-02",
            "native_table": native_rel,
            "captures": captures,
            "publication_acquisitions": [
                {
                    "acquisition_id": "station_lists",
                    "method": "http_request",
                    "instant_type": "retrieval",
                    "description": "Synthetic BoM station and series lists",
                    "requested_from": ["https://www.bom.gov.au/station_list_discharge"],
                    "retrieved_at_start": "2026-11-02T00:00:00+00:00",
                    "recording_ids": [rec_id for rec_id in recording_ids if rec_id != "rec-terms_page"],
                },
                {
                    "acquisition_id": "terms_page",
                    "method": "http_request",
                    "instant_type": "retrieval",
                    "description": "Synthetic BoM terms page",
                    "requested_from": ["https://www.bom.gov.au/terms_page"],
                    "retrieved_at_start": "2026-11-02T00:00:00+00:00",
                    "recording_ids": ["rec-terms_page"],
                },
            ],
            "source_bindings": [
                {
                    "fact_group": "station_and_product_facts",
                    "facts": [
                        "source.station.station_list",
                        "source.station.georefsystem_documented",
                        "source.product.timeseries_list_units",
                        "source.product.parameter_type_list",
                        "source.station_product.timeseries_list_witnessed",
                    ],
                    "source_id": "au_bom",
                    "acquisition_id": "station_lists",
                },
                {
                    "fact_group": "terms_facts",
                    "facts": [
                        "source.provider.license",
                        "source.provider.citation",
                    ],
                    "source_id": "au_bom",
                    "acquisition_id": "terms_page",
                },
            ],
            "statements": [
                {
                    "kind": "license",
                    "exact_text": license_text,
                    "recording_id": "rec-terms_page",
                    "fact": "source.provider.license",
                },
                {
                    "kind": "citation",
                    "exact_text": citation_text,
                    "recording_id": "rec-terms_page",
                    "fact": "source.provider.citation",
                },
            ],
        }
        if include_key:
            selection["native_revision"] = native_revision_value
        sel_bytes = json.dumps(selection).encode("utf-8")
        (evidence_root / selection_rel).write_bytes(sel_bytes)
        return RetainedInputReceipt(
            schema_version=3,
            archive_code_revision=archive_rev,
            code_revision="c" * 40,
            declaration_revision=archive_rev,
            inputs=tuple(
                RetainedInputReference(
                    consumer_path=rel,
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision=archive_rev,
                    collection_id="au_bom-test-collection",
                    manifest_sha256="d" * 64,
                    artifact_id=art_id,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    byte_size=len(raw),
                    role=role,
                )
                for rel, raw, role, art_id in body_files
            ),
            declaration_inputs=(
                AuthoredDeclarationInput(
                    consumer_path=selection_rel,
                    declaration=CodeReference(
                        repository="https://github.com/RivRetrieve/verification-evidence",
                        revision=archive_rev,
                        repository_path=selection_rel,
                        symbol=None,
                    ),
                    sha256=hashlib.sha256(sel_bytes).hexdigest(),
                    byte_size=len(sel_bytes),
                ),
            ),
        )

    receipt_a = _write_selection_and_receipt(
        native_revision_value=pinned_revision, include_key=True, archive_rev="a" * 40
    )
    sources_a = read_catalogue_sources(evidence_root, input_receipt=receipt_a)
    assert sources_a.provenance.native_table is not None
    assert sources_a.provenance.native_table.revision == pinned_revision

    receipt_b = _write_selection_and_receipt(
        native_revision_value=pinned_revision, include_key=True, archive_rev="b" * 40
    )
    sources_b = read_catalogue_sources(evidence_root, input_receipt=receipt_b)
    assert sources_b.provenance.native_table is not None
    assert sources_b.provenance.native_table.revision == pinned_revision

    receipt_missing = _write_selection_and_receipt(native_revision_value=None, include_key=False, archive_rev="a" * 40)
    with pytest.raises(FatalContractError, match="native_revision"):
        read_catalogue_sources(evidence_root, input_receipt=receipt_missing)

    for bad_revision in (None, 123, "", "abc", "A" * 40, "g" * 40, "1" * 39, "1" * 41):
        receipt_bad = _write_selection_and_receipt(
            native_revision_value=bad_revision, include_key=True, archive_rev="a" * 40
        )
        with pytest.raises(FatalContractError, match="native_revision"):
            read_catalogue_sources(evidence_root, input_receipt=receipt_bad)
