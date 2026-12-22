"""Synthetic FOEN source structure and exposure contracts, without retained bodies."""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.ch_foen.station_metadata import (
    parse_station_directory,
    parse_station_page,
    project_station_metadata,
)


def directory_row(station="001", name=" Gauge &amp; name ", water=""):
    return (
        f'<tr class="station-row discharge_{station}" data-key="{station}" data-name="{name}" '
        f'data-hydro-body="{water}"><td><a href="/en/seen-und-fluesse/stations/{station}">Display title</a></td></tr>'
    )


def station_page(
    station="001", fields="<dt>Station altitude</dt><dd> 1,234.0 m a.s.l.</dd><dt>Catchment size</dt><dd>0 km2</dd>"
):
    return (
        f"<h1>General site heading</h1><h1><span>Display title</span><small>{station}</small></h1>"
        f"<div><h2>Station information</h2></div><div><dl>{fields}"
        "<dt>Station coordinates</dt><dd>Excluded</dd></dl></div>"
        "<h3>Data availability</h3><dl><dt>Station altitude</dt><dd>Unrelated</dd></dl>"
    ).encode()


FIELDS = (
    StationMetadataField(
        "data-name",
        "String",
        core_column="station_name",
        source_scope="station_directory",
        source_facts=("source.directory",),
    ),
    StationMetadataField(
        "data-hydro-body",
        "String",
        core_column="water_body_name",
        source_scope="station_directory",
        source_facts=("source.directory",),
    ),
    StationMetadataField(
        "Catchment size",
        "String",
        core_column="drainage_area_km2",
        source_unit="km2",
        source_scope="station_page",
        source_facts=("source.pages",),
        parse_rule=QuantityParseRule(inline_suffix="km2"),
    ),
    StationMetadataField(
        "Station altitude",
        "String",
        core_column="elevation_m",
        source_unit="m",
        datum="LN02",
        datum_support=("source.reference",),
        source_scope="station_page",
        source_facts=("source.pages",),
        parse_rule=QuantityParseRule(inline_suffix="m a.s.l."),
    ),
)


def test_directory_decodes_attributes_and_agrees_across_repeated_measurements():
    row = directory_row()
    assert parse_station_directory((row + row.replace("discharge_", "temperature_")).encode()) == {
        "001": {"data-name": " Gauge & name ", "data-hydro-body": ""},
    }
    with pytest.raises(FatalContractError, match="disagree"):
        parse_station_directory((row + directory_row(water="Other water")).encode())


@pytest.mark.parametrize(
    "source",
    [
        directory_row().replace('data-key="001"', 'data-key=""'),
        directory_row().replace('data-name=" Gauge &amp; name "', ""),
        directory_row().replace('data-name=" Gauge &amp; name "', "data-name"),
        directory_row().replace('data-key="001"', 'data-key="001" data-key="002"'),
        directory_row().replace("/stations/001", "/stations/002"),
    ],
)
def test_directory_rejects_missing_or_contradictory_source_identity(source):
    with pytest.raises(FatalContractError):
        parse_station_directory(source.encode())


def test_station_page_keeps_entire_decoded_text_and_excludes_other_sections():
    body = station_page(
        fields=(
            "<dt>Station altitude</dt><dd> 0&nbsp;m a.s.l. </dd>"
            "<dt>Catchment size</dt><dd></dd>"
            "<dt>Mean catchment altitude</dt><dd>637 m a.s.l.</dd>"
            "<dt>Glacial area</dt><dd>11.000%</dd>"
        )
    )
    assert parse_station_page(body, "001") == {
        "Station altitude": " 0\u00a0m a.s.l. ",
        "Catchment size": "",
        "Mean catchment altitude": "637 m a.s.l.",
        "Glacial area": "11.000%",
    }
    assert parse_station_page(station_page(fields=""), "001") == {}


@pytest.mark.parametrize(
    "body",
    [
        station_page(station="other"),
        station_page().replace(b"<small>001</small>", b"<small>001</small><small>001</small>"),
        station_page().replace(b"<h2>Station information</h2>", b"<h2>Other information</h2>"),
        station_page(fields="<dt>Station altitude</dt><dd><span>1 m</span></dd>"),
        station_page(fields="<dt>Station altitude</dt><dd>1<br>m</dd>"),
        station_page(fields="<dt>Station altitude</dt><dd>1 m</dd><dt>Station altitude</dt><dd>2 m</dd>"),
        station_page(fields="<dt>Station altitude</dt><span></span><dd>1 m</dd>"),
        b"\xff",
    ],
)
def test_station_page_rejects_invalid_identity_or_ambiguous_scalar_structure(body):
    with pytest.raises(FatalContractError):
        parse_station_page(body, "001")


def test_projection_keeps_unmatched_gauges_and_distinguishes_absent_from_blank_fields():
    stations = pl.DataFrame({"station_id": ["001", "002"], "latitude": [1.0, None], "longitude": [2.0, None]})
    before = stations.clone()
    metadata, catalog = project_station_metadata(
        stations,
        directory_row().encode(),
        {
            "001": station_page(fields="<dt>Station altitude</dt><dd></dd>"),
        },
        FIELDS,
    )
    rows = {row["station_id"]: row for row in metadata.iter_rows(named=True)}
    assert rows["002"]["source_scopes"] == []
    assert rows["002"]["station_name"] is None
    assert rows["002"]["water_body_name"] is None
    assert rows["002"]["drainage_area_km2"] is None
    assert rows["002"]["elevation_m"] is None
    assert rows["001"]["source_scopes"] == ["station_directory", "station_page"]
    assert rows["001"]["Catchment size"] is None
    assert rows["001"]["Station altitude"] == ""
    assert rows["001"]["elevation_m"] is None
    assert rows["001"]["elevation_datum"] == "LN02"
    assert rows["001"]["data-hydro-body"] == ""
    assert rows["001"]["water_body_name"] is None
    alt_entry = next(entry for entry in catalog if entry["source_field"] == "Station altitude")
    assert alt_entry["source_scope"] == "station_page"
    assert alt_entry["source_unit"] == "m"
    assert alt_entry["datum"] == "LN02"
    assert_frame_equal(stations, before)


def test_projection_keeps_directory_metadata_when_no_optional_page_was_selected():
    metadata, _ = project_station_metadata(pl.DataFrame({"station_id": ["001"]}), directory_row().encode(), {}, FIELDS)
    row = metadata.row(0, named=True)
    assert row["station_name"] == " Gauge & name "
    assert row["Catchment size"] is None
    assert row["Station altitude"] is None
    assert row["source_scopes"] == ["station_directory"]


@pytest.mark.parametrize("pages", [{"001": station_page(), "outside": station_page("outside")}])
def test_projection_rejects_pages_outside_the_directory_linked_scope(pages):
    with pytest.raises(FatalContractError, match="scope"):
        project_station_metadata(pl.DataFrame({"station_id": ["001"]}), directory_row().encode(), pages, FIELDS)


@pytest.fixture
def source_inputs(tmp_path):
    import hashlib
    import json
    from datetime import UTC, datetime

    from rivretrieve._internal.acquisition_provenance import (
        RecordingReference,
        RetainedInputReceipt,
        RetainedInputReference,
    )

    page_url = "https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations/001"
    directory_url = "https://www.hydrodaten.admin.ch/en/stations-and-data"
    document = {"provider": "ch_foen", "id": "foen-station-001", "station_id": "001", "url": page_url}

    def receipt(body, url, document):
        return json.dumps(
            {
                "document": document,
                "fresh_acquisition": True,
                "stopped": "terminal_response",
                "hops": [
                    {
                        "hop": 0,
                        "requested_url": url,
                        "executed_url": url,
                        "status": 200,
                        "headers": {"Content-Type": "text/html; charset=utf-8"},
                        "body_received_at": "2026-01-01T00:00:00Z",
                        "body_file": "hop-0.body",
                        "sha256": hashlib.sha256(body).hexdigest(),
                        "byte_size": len(body),
                    }
                ],
            }
        ).encode()

    directory = directory_row().encode()
    page = station_page()
    manifest = json.dumps([document]).encode()
    manifest_sha = hashlib.sha256(manifest).hexdigest()
    bodies = {
        "directory/body": directory,
        "directory/receipt.json": receipt(directory, directory_url, {}),
        "pages/foen-station-001/body": page,
        "pages/foen-station-001/receipt.json": receipt(page, page_url, document),
        "pages/documents.json": manifest,
        "pages/acquisition-run.json": json.dumps({"manifest_sha256": manifest_sha}).encode(),
    }
    references = []
    for path, body in bodies.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        references.append(
            RetainedInputReference(
                consumer_path=path,
                archive_repository="https://github.com/RivRetrieve/verification-evidence",
                archive_revision="a" * 40,
                collection_id="synthetic-foen",
                manifest_sha256="b" * 64,
                artifact_id=path.replace("/", "-"),
                sha256=hashlib.sha256(body).hexdigest(),
                byte_size=len(body),
                role="publisher_original",
            )
        )
    selected = RetainedInputReceipt(
        schema_version=3,
        archive_code_revision="c" * 40,
        code_revision="d" * 40,
        declaration_revision="d" * 40,
        inputs=tuple(references),
    )
    directory_reference = RecordingReference(
        recording_id="directory",
        repository_path="directory/body",
        source_url=directory_url,
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        media_type="text/html; charset=utf-8",
        sha256=hashlib.sha256(directory).hexdigest(),
    )
    return tmp_path, {
        "directory_reference": directory_reference,
        "input_receipt": selected,
        "page_root": "pages",
        "manifest_sha256": manifest_sha,
    }


def test_reader_keeps_original_receipt_filename_and_binds_independent_members(source_inputs):
    from rivretrieve._internal.acquisition_provenance import ArchiveMemberReference, RetainedInputUse
    from rivretrieve._internal.providers.ch_foen.station_metadata import (
        read_station_metadata_sources,
        verify_adopted_station_metadata,
    )

    root, arguments = source_inputs
    sources = read_station_metadata_sources(root, **arguments)
    assert sources.station_pages["001"] == station_page()
    assert sources.page_recordings[0].recording_id == "foen-station-001"
    assert sources.page_recordings[0].repository_path == "pages/foen-station-001/body"
    assert sources.page_recordings[0].source_url.endswith("/stations/001")
    assert not (root / "pages/001").exists()
    assert not (root / "pages/foen-station-001/hop-0.body").exists()
    adopted = tuple(
        RetainedInputUse(
            reference=ArchiveMemberReference.model_validate(item.model_dump(exclude={"consumer_path"})),
            usage="original",
            facts=(
                ("source.station.foen_directory_identity_and_names",)
                if item.consumer_path.startswith("directory/")
                else ("source.station.foen_reference_altitude_and_catchment",)
            ),
        )
        for item in arguments["input_receipt"].inputs
    )
    verify_adopted_station_metadata(sources, adopted)
    with pytest.raises(FatalContractError, match="adopted archive members"):
        verify_adopted_station_metadata(sources, adopted[:-1])


@pytest.mark.parametrize("change_receipt", [False, True])
def test_source_mutation_cannot_hide_behind_self_consistent_receipt_or_previous_read(source_inputs, change_receipt):
    import hashlib
    import json

    from rivretrieve._internal.providers.ch_foen.station_metadata import read_station_metadata_sources

    root, arguments = source_inputs
    read_station_metadata_sources(root, **arguments)
    body = station_page(fields="<dt>Station altitude</dt><dd>Changed value</dd>")
    (root / "pages/foen-station-001/body").write_bytes(body)
    if change_receipt:
        receipt = json.loads((root / "pages/foen-station-001/receipt.json").read_bytes())
        receipt["hops"][0].update(sha256=hashlib.sha256(body).hexdigest(), byte_size=len(body))
        (root / "pages/foen-station-001/receipt.json").write_text(json.dumps(receipt))
    with pytest.raises(FatalContractError, match="resolved archive identity"):
        read_station_metadata_sources(root, **arguments)


def test_reader_requires_each_consumed_member_in_selected_inputs(source_inputs):
    from rivretrieve._internal.providers.ch_foen.station_metadata import read_station_metadata_sources

    root, arguments = source_inputs
    arguments["input_receipt"] = arguments["input_receipt"].model_copy(
        update={"inputs": arguments["input_receipt"].inputs[:-1]}
    )
    with pytest.raises(FatalContractError, match="absent from the selected archive inputs"):
        read_station_metadata_sources(root, **arguments)


@pytest.mark.parametrize("following", ["", "<dt>Catchment size</dt><dd>0 km2</dd>"])
def test_adopted_label_without_its_value_is_not_metadata_absence(following):
    body = (
        f"<h1><small>001</small></h1><h2>Station information</h2><dl><dt>Station altitude</dt>{following}</dl>"
    ).encode()
    with pytest.raises(FatalContractError, match="immediate value"):
        parse_station_page(body, "001")


def test_official_metadata_keeps_api_names_and_existing_directory_claims_separate():
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
    from rivretrieve._internal.providers.ch_foen.station_metadata import project_official_station_metadata

    native = stamp_native_table(
        pl.DataFrame(
            {
                "no": ["001", "002"],
                "name": ["API spelling", ""],
                "riverName": [None, "Historical river"],
                "catchmentName": ["Aare", "Rhone"],
                "status": ["Aufgebaut", "Aufgehoben"],
                "adminName": ["Bern", "Valais"],
                "adminLevel": ["Kanton", "Kanton"],
                "coverageFrom": ["1970-01-01T00:00:00Z", "1950-01-01T00:00:00Z"],
                "coverageTo": ["2026-10-22T00:00:00Z", "2001-12-31T00:00:00Z"],
                "elevation": [552.0, 420.5],
            },
            schema={
                "no": pl.String,
                "name": pl.String,
                "riverName": pl.String,
                "catchmentName": pl.String,
                "status": pl.String,
                "adminName": pl.String,
                "adminLevel": pl.String,
                "coverageFrom": pl.String,
                "coverageTo": pl.String,
                "elevation": pl.Float64,
            },
        ),
        RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"provider_id": ["ch_foen", "ch_foen"], "station_id": ["001", "002"]})
    page_001 = station_page(
        fields=(
            "<dt>Station altitude</dt><dd>552 m a.s.l.</dd>"
            "<dt>Catchment size</dt><dd>0 km2</dd>"
            "<dt>Mean catchment altitude</dt><dd>637 m a.s.l.</dd>"
            "<dt>Glacial area</dt><dd>11.000%</dd>"
        )
    )
    result, catalog = project_official_station_metadata(native, stations, directory_row().encode(), {"001": page_001})
    rows = {row["station_id"]: row for row in result.iter_rows(named=True)}
    assert rows["001"]["name"] == "API spelling"
    assert rows["001"]["riverName"] is None
    assert rows["001"]["data-name"] == " Gauge & name "
    assert rows["001"]["station_name"] is None
    assert rows["001"]["elevation_m"] == pytest.approx(552.0)
    assert rows["001"]["elevation_datum"] == "LN02"
    assert rows["001"]["elevation"] == pytest.approx(552.0)
    assert rows["001"]["Mean catchment altitude"] == "637 m a.s.l."
    assert rows["001"]["Glacial area"] == "11.000%"
    assert rows["001"]["catchmentName"] == "Aare"
    assert rows["001"]["status"] == "Aufgebaut"
    assert rows["001"]["source_scopes"] == ["station_api", "station_directory", "station_page"]
    assert rows["002"]["name"] == ""
    assert rows["002"]["riverName"] == "Historical river"
    assert rows["002"]["station_name"] is None
    assert rows["002"]["water_body_name"] == "Historical river"
    assert rows["002"]["elevation_m"] == pytest.approx(420.5)
    assert rows["002"]["elevation_datum"] is None
    assert rows["002"]["status"] == "Aufgehoben"
    assert rows["002"]["source_scopes"] == ["station_api"]
    api_entries = {e["source_field"]: e for e in catalog if e["source_scope"] == "station_api"}
    assert set(api_entries) == {
        "name",
        "riverName",
        "catchmentName",
        "status",
        "adminName",
        "adminLevel",
        "coverageFrom",
        "coverageTo",
        "elevation",
    }
    assert all(e["description"] and e["reference_url"] for e in api_entries.values())
    page_entries = {e["source_field"]: e for e in catalog if e["source_scope"] == "station_page"}
    assert set(page_entries) == {"Catchment size", "Station altitude", "Mean catchment altitude", "Glacial area"}
