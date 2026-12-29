"""Modern catalogue tests; mutations below are authored negative controls."""

import gzip
import json
from pathlib import Path

import pytest

from rivretrieve._internal.catalogues.source_series import decode_source_descriptions_parquet
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.us_usgs.catalogue_series import modern_source_descriptions
from rivretrieve._internal.providers.us_usgs.generate_catalogue import read_modern_metadata

CATALOGUE = Path("src/rivretrieve/_internal/providers/us_usgs/catalogue")


def test_modern_concrete_snapshot_retains_siblings_unknowns_and_selected_station_scope():
    descriptions = decode_source_descriptions_parquet(
        (CATALOGUE / "physical_facts.parquet").read_bytes(),
        (CATALOGUE / "source_series.parquet").read_bytes(),
        provider_id="us_usgs",
    )
    locations = json.loads((CATALOGUE / "monitoring_locations.json").read_text())
    assert len(locations) == 29625
    assert len(descriptions.descriptions) == 64406
    assert len({id(fact) for item in descriptions.descriptions for fact in item.facts}) == 8
    assert {item.station_id for item in descriptions.descriptions} <= locations.keys()
    siblings = [
        item
        for item in descriptions.descriptions
        if item.station_id == "02196000" and item.product_id == "discharge_daily_mean"
    ]
    assert {item.variant for item in siblings} == {
        "0df18b246e8f48ec8e6547a92070e94a",
        "4d186669708e4dc18f84d271efb953a1",
    }
    assert all(item.identity.description is None for item in siblings)
    unknowns = [item for item in descriptions.descriptions if item.facts[0].statistic.value is None]
    assert len(unknowns) == 7
    assert all(item.facts[0].temporal_support.value is None for item in unknowns)
    assert (CATALOGUE / "source_series.parquet").stat().st_size < 10_000_000


@pytest.mark.recorded("research/usgs-modern-coverage")
def test_description_preserves_empty_and_null_without_parameter_prose(
    retained_evidence_root,
):
    page = json.loads(
        gzip.decompress(
            (retained_evidence_root / "research/usgs-modern-coverage" / "metadata-00060-0000.json.gz").read_bytes()
        )
    )
    properties = page["features"][0]["properties"]
    locations = {"10172640": "USGS-10172640"}
    for description in (None, "", "publisher text"):
        # Authored description variations on otherwise untouched publisher metadata.
        altered = {**properties, "web_description": description}
        result = modern_source_descriptions([altered], locations)
        assert result.descriptions[0].identity.description == description


@pytest.mark.recorded("research/usgs-modern-coverage")
def test_saved_pagination_rejects_incomplete_chain(retained_evidence_root, tmp_path):
    completion = json.loads(
        (retained_evidence_root / "research/usgs-modern-coverage" / "metadata-00060-completion.json").read_text()
    )
    completion["status"] = "incomplete"  # Authored negative control.
    (tmp_path / "metadata-00060-completion.json").write_text(json.dumps(completion))
    with pytest.raises(FatalContractError, match="complete unsorted"):
        read_modern_metadata(tmp_path)


def test_materialization_preserves_shared_immutable_physical_facts():
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.source_series import materialize_series
    from rivretrieve._internal.source_series import SeriesScope

    artifact = load_packaged_catalogue_artifact(CATALOGUE)
    series, _ = materialize_series(artifact, scope=SeriesScope(station_ids=("02196000",)))
    siblings = [item for item in series if item.product_id == "discharge_daily_mean"]
    assert len(siblings) == 2
    assert siblings[0].facts[0] is siblings[1].facts[0]
    assert artifact.source_descriptions is not None
    description = next(
        item for item in artifact.source_descriptions.descriptions if item.series_id == siblings[0].series_id
    )
    assert siblings[0].facts[0] is description.facts[0]


def test_modern_observation_provenance_retains_only_wdfn_runtime_acquisition():
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    artifact = load_packaged_catalogue_artifact(CATALOGUE)
    evidence = artifact.acquisition_provenance
    assert evidence is not None
    acquisitions = evidence.acquisitions
    identifiers = set(acquisitions["acquisition_id"].to_list())
    assert "modern_observation_request" in identifiers
    assert "observation_request" not in identifiers
    fact_names = set(evidence.facts["name"].to_list())
    assert "source.observation.modern_values_qualifiers_and_timestamps" in fact_names
    assert "source.observation.nwis_values_qualifiers_and_timestamps" not in fact_names


def test_explicit_historical_sibling_retains_identity_and_physical_cache_facts():
    from rivretrieve._internal.providers.us_usgs.catalogue_series import retain_source_descriptions

    def feature(identifier):
        return {
            "id": identifier,
            "monitoring_location_id": "USGS-001",
            "parameter_code": "00060",
            "computation_period_identifier": "Daily",
            "statistic_id": "00003",
            "unit_of_measure": "ft^3/s",
            "computation_identifier": "Mean",
            "web_description": None,
            "sublocation_identifier": None,
        }

    locations = {"001": "USGS-001"}
    current = modern_source_descriptions([feature("current")], locations)
    historical = modern_source_descriptions([feature("old"), feature("unselected")], locations)
    old = historical.descriptions[0]
    result = retain_source_descriptions(current, historical, ("old",), locations)
    retained = next(item for item in result.descriptions if item.variant == "old")
    assert {item.variant for item in result.descriptions} == {"current", "old"}
    assert retained.series_id == old.series_id
    assert retained.facts == old.facts
    assert retained.identity.published_id == old.identity.published_id
    assert retained == old
    assert next(item for item in result.descriptions if item.variant == "current") == current.descriptions[0]
    for ids in (("missing",), ("old", "old")):
        with pytest.raises(ValueError):
            retain_source_descriptions(current, historical, ids, locations)
    with pytest.raises(ValueError):
        retain_source_descriptions(current, current, ("current",), locations)
    with pytest.raises(ValueError):
        retain_source_descriptions(current, historical, ("old",), {})


def test_modern_station_universe_includes_continuous_nonstream_and_unlocated():
    from datetime import UTC, datetime

    import polars as pl
    import polars.testing as plt

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_stations

    def location(number, geometry, state="55"):
        return {
            "type": "Feature",
            "id": f"USGS-{number}",
            "geometry": geometry,
            "properties": {
                "agency_code": "USGS",
                "monitoring_location_number": number,
                "monitoring_location_name": f"Canal {number}",
                "state_code": state,
                "country_code": "US",
            },
        }

    locations = [
        location("001", {"type": "Point", "coordinates": [-89.0, 43.0]}),
        location("002", None),
        location("003", None, "72"),
    ]
    native, stations = build_modern_stations(
        locations,
        {"USGS-001", "USGS-002", "USGS-003"},
        retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)),
        baseline_locations={},
    )
    expected = pl.DataFrame(
        {
            "provider_id": ["us_usgs", "us_usgs"],
            "station_id": ["001", "002"],
            "latitude": [43.0, None],
            "longitude": [-89.0, None],
            "crs": ["EPSG:4326", "unknown"],
        }
    )
    plt.assert_frame_equal(stations, expected)
    assert native.data["monitoring_location_name"].to_list() == ["Canal 001", "Canal 002"]


def test_modern_station_universe_refuses_missing_or_conflicting_identity():
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_stations

    instant = RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC))
    with pytest.raises(FatalContractError, match="missing"):
        build_modern_stations([], {"USGS-001"}, retrieved_at=instant, baseline_locations={})
    feature = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": None,
        "properties": {
            "agency_code": "OTHER",
            "monitoring_location_number": "001",
            "monitoring_location_name": "Name",
            "state_code": "55",
            "country_code": "US",
        },
    }
    with pytest.raises(FatalContractError, match="identity"):
        build_modern_stations([feature], {"USGS-001"}, retrieved_at=instant, baseline_locations={})


def test_modern_catalogue_builds_all_six_products_without_legacy_availability():
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_catalogue

    location = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": None,
        "properties": {
            "agency_code": "USGS",
            "monitoring_location_number": "001",
            "monitoring_location_name": "Reservoir",
            "state_code": "55",
            "country_code": "US",
        },
    }
    features = []
    for index, (parameter, period, statistic) in enumerate(
        [
            ("00060", "Daily", "00003"),
            ("00060", "Points", "00011"),
            ("00065", "Daily", "00003"),
            ("00065", "Daily", "00001"),
            ("00065", "Daily", "00002"),
            ("00065", "Points", "00011"),
        ]
    ):
        features.append(
            {
                "id": str(index),
                "monitoring_location_id": "USGS-001",
                "parameter_code": parameter,
                "computation_period_identifier": period,
                "statistic_id": statistic,
                "unit_of_measure": "ft^3/s" if parameter == "00060" else "ft",
                "computation_identifier": {"00003": "Mean", "00001": "Max", "00002": "Min", "00011": "Instantaneous"}[
                    statistic
                ],
                "web_description": None,
                "sublocation_identifier": None,
            }
        )
    catalogue = build_modern_catalogue(
        features, [location], retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)), baseline_locations={}
    )
    assert catalogue.stations["station_id"].to_list() == ["001"]
    assert catalogue.station_products.height == 6
    assert set(catalogue.station_products["availability"].to_list()) == {"available"}
    assert len(catalogue.source_descriptions.descriptions) == 6
    assert catalogue.station_products["published_record_start_date"].null_count() == 6


def test_location_recordings_validate_exact_batch_and_bytes(tmp_path):
    import hashlib

    from rivretrieve._internal.providers.us_usgs.generate_catalogue import read_monitoring_locations

    feature = {"type": "Feature", "id": "USGS-001", "properties": {}, "geometry": None}
    body = json.dumps({"type": "FeatureCollection", "features": [feature], "numberReturned": 1, "links": []}).encode()
    url = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/items?f=json&id=USGS-001&limit=1"
    receipt = {
        "url": url,
        "final_url": url,
        "status": 200,
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "retrieved_at": "2026-11-01T00:00:00Z",
    }
    (tmp_path / "body.gz").write_bytes(gzip.compress(body))
    (tmp_path / "receipt.json").write_text(json.dumps(receipt))
    manifest = [{"body": "body.gz", "receipt": "receipt.json"}]
    path = tmp_path / "locations.json"
    path.write_text(json.dumps(manifest))
    assert read_monitoring_locations(path)[0] == [feature]
    receipt["url"] = receipt["final_url"] = url.replace("USGS-001", "USGS-missing")
    (tmp_path / "receipt.json").write_text(json.dumps(receipt))
    with pytest.raises(FatalContractError, match="identities"):
        read_monitoring_locations(path)
    receipt["url"] = receipt["final_url"] = url
    (tmp_path / "receipt.json").write_text(json.dumps(receipt))
    (tmp_path / "body.gz").write_bytes(gzip.compress(body + b" "))
    with pytest.raises(FatalContractError, match="receipt"):
        read_monitoring_locations(path)


def test_modern_catalogue_keeps_continuous_only_and_retained_canadian_series():
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_catalogue

    def feature(identifier, number, period, statistic, computation):
        return {
            "id": identifier,
            "monitoring_location_id": f"USGS-{number}",
            "parameter_code": "00060",
            "computation_period_identifier": period,
            "statistic_id": statistic,
            "computation_identifier": computation,
            "unit_of_measure": "ft^3/s",
            "web_description": None,
            "sublocation_identifier": None,
        }

    def location(number, state):
        return {
            "type": "Feature",
            "id": f"USGS-{number}",
            "geometry": None,
            "properties": {
                "agency_code": "USGS",
                "monitoring_location_number": number,
                "monitoring_location_name": number,
                "state_code": state,
                "country_code": "US",
            },
        }

    current = [feature("continuous", "001", "Points", "00011", "Instantaneous")]
    historical = [feature("retained", "002", "Daily", "00003", "Mean")]
    result = build_modern_catalogue(
        current,
        [location("001", "55"), location("002", "ON")],
        retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)),
        historical_features=historical,
        retained_series_ids=("retained",),
        retained_locations=("USGS-002",),
        baseline_locations={},
    )
    assert result.stations["station_id"].to_list() == ["001", "002"]
    available = result.station_products.filter(__import__("polars").col("availability") == "available")
    assert set(available.select("station_id", "product_id").iter_rows()) == {
        ("001", "discharge_instantaneous"),
        ("002", "discharge_daily_mean"),
    }
    assert {item.identity.published_id for item in result.source_descriptions.descriptions} == {
        "continuous",
        "retained",
    }


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Point", "coordinates": [181, 45]},
        {"type": "Point", "coordinates": ["west", 45]},
    ],
)
def test_modern_location_rejects_invalid_published_geometry(geometry):
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_stations

    feature = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": geometry,
        "properties": {
            "agency_code": "USGS",
            "monitoring_location_number": "001",
            "monitoring_location_name": "Canal",
            "state_code": "55",
            "country_code": "US",
        },
    }
    with pytest.raises(FatalContractError, match="coordinates"):
        build_modern_stations(
            [feature], {"USGS-001"}, retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)), baseline_locations={}
        )


@pytest.mark.parametrize("next_suffix", ["&offset=1", "&offset=0", "&offset=1&state_code=55"])
def test_location_recordings_follow_exact_publisher_chain_to_terminal_page(tmp_path, next_suffix):
    import hashlib

    from rivretrieve._internal.providers.us_usgs.generate_catalogue import read_monitoring_locations

    first = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/items?f=json&id=USGS-001%2CUSGS-002&limit=2"
    second = first + next_suffix
    selection = []
    for index, (url, identifier, links) in enumerate(
        [
            (first, "USGS-001", [{"rel": "next", "href": second}]),
            (second, "USGS-002", [{"rel": "next", "href": first + "&offset=2"}]),
            (first + "&offset=2", None, []),
        ]
    ):
        feature = {"type": "Feature", "id": identifier, "properties": {}, "geometry": None}
        page_features = [] if identifier is None else [feature]
        raw = json.dumps(
            {
                "type": "FeatureCollection",
                "features": page_features,
                "numberReturned": len(page_features),
                "links": links,
            }
        ).encode()
        body, receipt = f"page-{index}.gz", f"page-{index}.receipt.json"
        (tmp_path / body).write_bytes(gzip.compress(raw))
        (tmp_path / receipt).write_text(
            json.dumps(
                {
                    "url": url,
                    "final_url": url,
                    "status": 200,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "bytes": len(raw),
                    "retrieved_at": "2026-11-01T00:00:00Z",
                }
            )
        )
        selection.append({"body": body, "receipt": receipt})
    manifest = tmp_path / "locations.json"
    manifest.write_text(json.dumps(selection))
    if next_suffix != "&offset=1":
        with pytest.raises(FatalContractError, match="changes identity|fails to advance"):
            read_monitoring_locations(manifest)
        return
    assert [item["id"] for item in read_monitoring_locations(manifest)[0]] == ["USGS-001", "USGS-002"]
    manifest.write_text(json.dumps(selection[:1]))
    with pytest.raises(FatalContractError, match="incomplete"):
        read_monitoring_locations(manifest)
    manifest.write_text(json.dumps(selection[::-1]))
    with pytest.raises(FatalContractError, match="offset|chain"):
        read_monitoring_locations(manifest)


@pytest.mark.parametrize(
    "country,state,included", [("CA", "94", False), ("CA", "01", False), ("JP", "00", False), ("US", "55", True)]
)
def test_modern_station_scope_uses_country_before_state(country, state, included):
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_stations

    location = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": None,
        "properties": {
            "agency_code": "USGS",
            "monitoring_location_number": "001",
            "country_code": country,
            "state_code": state,
        },
    }
    _, stations = build_modern_stations(
        [location], {"USGS-001"}, retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)), baseline_locations={}
    )
    assert stations["station_id"].to_list() == (["001"] if included else [])


@pytest.mark.parametrize("country,state", [(None, "55"), ("", "55"), (55, "55"), ("US", None), ("US", "unknown")])
def test_modern_station_scope_refuses_unresolved_geography(country, state):
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_stations

    location = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": None,
        "properties": {
            "agency_code": "USGS",
            "monitoring_location_number": "001",
            "country_code": country,
            "state_code": state,
        },
    }
    with pytest.raises(FatalContractError):
        build_modern_stations(
            [location], {"USGS-001"}, retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)), baseline_locations={}
        )


@pytest.mark.parametrize("baseline,expected", [({"001": "CA574-001"}, ["USGS-001"]), ({}, ["001"])])
def test_modern_collision_drops_non_usgs_and_preserves_baseline_collision_id(baseline, expected):
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import (
        build_modern_catalogue,
        build_modern_stations,
    )

    features = [
        {
            "type": "Feature",
            "id": agency + "-001",
            "geometry": None,
            "properties": {
                "agency_code": agency,
                "monitoring_location_number": "001",
                "country_code": "US",
                "state_code": "06",
                "monitoring_location_name": f"{agency} Gauge",
                "drainage_area": 10.0,
                "altitude": 100.0,
                "vertical_datum": "NAVD88",
            },
        }
        for agency in ("USGS", "CA574")
    ]
    native, stations = build_modern_stations(
        features,
        {f["id"] for f in features},
        retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)),
        baseline_locations=baseline,
    )
    assert stations["station_id"].to_list() == expected
    assert native.data["agency_code"].to_list() == ["USGS"]
    assert native.data["id"].to_list() == ["USGS-001"]
    assert native.data["drainage_area"].to_list() == [10.0]
    assert native.data["altitude"].to_list() == [100.0]
    assert native.data["vertical_datum"].to_list() == ["NAVD88"]

    series = [
        {
            "id": "daily",
            "monitoring_location_id": "CA574-001",
            "parameter_code": "00060",
            "computation_period_identifier": "Daily",
            "statistic_id": "00003",
            "computation_identifier": "Mean",
            "unit_of_measure": "ft^3/s",
            "begin": "2000-01-01T00:00:00Z",
            "end": "2001-01-01T00:00:00Z",
        },
        {
            "id": "stage",
            "monitoring_location_id": "USGS-001",
            "parameter_code": "00065",
            "computation_period_identifier": "Points",
            "statistic_id": "00011",
            "computation_identifier": "Instantaneous",
            "unit_of_measure": "ft",
            "begin": "2000-01-01T00:00:00Z",
            "end": "2001-01-01T00:00:00Z",
        },
    ]
    for item in series:
        item.update(web_description=None, sublocation_identifier=None)
    catalogue = build_modern_catalogue(
        series, features, baseline_locations=baseline, retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC))
    )
    assert {(item.station_id, item.product_id) for item in catalogue.source_descriptions.descriptions} == {
        (expected[0], "stage_instantaneous"),
    }
    assert dict(native.data.select("station_id", "monitoring_location_id").iter_rows()) == {expected[0]: "USGS-001"}


def test_baseline_station_without_supported_series_remains_registered():
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_catalogue

    location = {
        "type": "Feature",
        "id": "USGS-001",
        "geometry": None,
        "properties": {
            "agency_code": "USGS",
            "monitoring_location_number": "001",
            "country_code": "US",
            "state_code": "55",
        },
    }
    result = build_modern_catalogue(
        [],
        [location],
        baseline_locations={"001": "USGS-001"},
        retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC)),
    )
    assert result.stations["station_id"].to_list() == ["001"]
    assert result.station_products.height == 6
    assert result.station_products["availability"].to_list() == ["unavailable"] * 6
    with pytest.raises(FatalContractError, match="missing"):
        build_modern_catalogue(
            [], [], baseline_locations={"001": "USGS-001"}, retrieved_at=RetrievedAt(datetime(2026, 11, 1, tzinfo=UTC))
        )


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize(
    "mutation",
    [
        None,
        "filtered",
        "sorted",
        "cycle",
        "count",
        "last_url",
        "pages",
        "unknown",
        "active_claim",
        "sort_claim",
        "unterminated",
    ],
)
def test_metadata_completion_uses_verified_request_scope(tmp_path, historical, mutation):
    import hashlib

    for parameter in ("00060", "00065"):
        first = f"https://api.waterdata.usgs.gov/ogcapi/v1/collections/time-series-metadata/items?f=json&parameter_code={parameter}&limit=10000"
        second = first + "&cursor=next"
        if mutation == "filtered":
            second += "&active=true"
        if mutation == "sorted":
            second += "&sortby=id"
        if mutation == "cycle":
            second = first
        for index, url in enumerate((first, second)):
            page = {
                "type": "FeatureCollection",
                "features": [],
                "numberReturned": 0,
                "links": [{"rel": "next", "href": second}] if index == 0 or mutation == "unterminated" else [],
            }
            raw = json.dumps(page).encode()
            stem = f"metadata-{parameter}-{index:04d}"
            (tmp_path / f"{stem}.json.gz").write_bytes(gzip.compress(raw))
            (tmp_path / f"{stem}.receipt.json").write_text(
                json.dumps(
                    {
                        "url": url,
                        "final_url": url,
                        "status": 200,
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    }
                )
            )
        completion = {"status": "complete", "pages": 2, "features": 0}
        if historical:
            completion.update(
                parameter_code=parameter, active_filter=None, sorting=False, last_url=second, reason="terminated"
            )
        if mutation == "count":
            completion["features"] = 1
        if mutation == "last_url":
            completion["last_url"] = first
        if mutation == "pages":
            completion["pages"] = True
        if mutation == "unknown":
            completion["unexpected"] = "value"
        if mutation == "active_claim":
            completion["active_filter"] = True
        if mutation == "sort_claim":
            completion["sorting"] = True
        (tmp_path / f"metadata-{parameter}-completion.json").write_text(json.dumps(completion))
    if mutation:
        with pytest.raises(FatalContractError):
            read_modern_metadata(tmp_path)
    else:
        features, receipts = read_modern_metadata(tmp_path)
        assert features == []
        assert len(receipts) == 4


@pytest.mark.parametrize("computation,expected", [("Unknown", "stage_instantaneous"), ("Max At Event Time", None)])
def test_published_event_maximum_is_not_instantaneous(computation, expected):
    from rivretrieve._internal.providers.us_usgs.catalogue_series import modern_product

    properties = {
        "parameter_code": "00065",
        "computation_period_identifier": "Points",
        "statistic_id": None,
        "computation_identifier": computation,
    }
    assert modern_product(properties) == expected
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt
    from rivretrieve._internal.providers.us_usgs.generate_catalogue import build_modern_catalogue

    if expected is None:
        catalogue = build_modern_catalogue(
            [{**properties, "id": "event", "monitoring_location_id": "USGS-001"}],
            [],
            baseline_locations={},
            retrieved_at=RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC)),
        )
        assert catalogue.stations.is_empty()
        assert catalogue.source_descriptions.descriptions == ()
    malformed = dict(properties)
    del malformed["statistic_id"]
    with pytest.raises(ValueError):
        modern_product(malformed)
    properties["computation_identifier"] = "Unreviewed computation"
    with pytest.raises(ValueError):
        modern_product(properties)


def _write_native_only_handoff(tmp_path: Path, *, retention_doc: dict[str, object]) -> tuple[Path, Path]:
    import hashlib

    from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt, RetainedInputReference

    evidence_root = tmp_path / "evidence"
    handoff = evidence_root / "maintenance/catalogue/us_usgs"
    handoff.mkdir(parents=True)
    baseline_bytes = json.dumps({"001": "USGS-001"}).encode("utf-8")
    (handoff / "baseline-monitoring-locations.json").write_bytes(baseline_bytes)
    (handoff / "retention.json").write_text(json.dumps(retention_doc), encoding="utf-8")
    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision="1" * 40,
        declaration_revision="1" * 40,
        archive_code_revision="2" * 40,
        inputs=(
            RetainedInputReference(
                archive_repository="https://github.com/RivRetrieve/verification-evidence",
                archive_revision="2" * 40,
                collection_id="usgs-baseline-test",
                manifest_sha256="3" * 64,
                artifact_id="baseline-locations",
                role="derived_input",
                consumer_path="maintenance/catalogue/us_usgs/baseline-monitoring-locations.json",
                sha256=hashlib.sha256(baseline_bytes).hexdigest(),
                byte_size=len(baseline_bytes),
            ),
        ),
        declaration_inputs=(),
        support_inputs=(),
    )
    receipt_path = tmp_path / "input-receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    return evidence_root, receipt_path


def test_native_only_cli_prepares_native_table_without_preadopted_native_or_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    import polars as pl

    from rivretrieve._internal.providers.us_usgs import catalogue_build, generate_catalogue

    evidence_root, receipt_path = _write_native_only_handoff(
        tmp_path,
        retention_doc={
            "schema_version": 2,
            "historical_sources": [
                {"consumer_directory": "maintenance/catalogue/us_usgs/retained-metadata", "series_ids": ["retained-1"]}
            ],
            "retained_station_ids": ["USGS-002"],
        },
    )
    current_feature = {
        "id": "current-1",
        "monitoring_location_id": "USGS-001",
        "parameter_code": "00060",
        "computation_period_identifier": "Daily",
        "statistic_id": "00003",
        "computation_identifier": "Mean",
        "unit_of_measure": "ft^3/s",
        "web_description": None,
        "sublocation_identifier": None,
    }
    historical_feature = {
        **current_feature,
        "id": "retained-1",
        "monitoring_location_id": "USGS-002",
    }
    location_features = [
        {
            "type": "Feature",
            "id": "USGS-001",
            "geometry": {"type": "Point", "coordinates": [-89.0, 43.0]},
            "properties": {
                "agency_code": "USGS",
                "monitoring_location_number": "001",
                "monitoring_location_name": "Alpha",
                "country_code": "US",
                "state_code": "55",
            },
        },
        {
            "type": "Feature",
            "id": "USGS-002",
            "geometry": None,
            "properties": {
                "agency_code": "USGS",
                "monitoring_location_number": "002",
                "monitoring_location_name": "Beta",
                "country_code": "CA",
                "state_code": "ON",
            },
        },
    ]

    def fake_read_modern_metadata(path: Path):
        if path.name == "retained-metadata":
            return [historical_feature], []
        return [current_feature], [{"retrieved_at": "2026-11-02T10:00:00+00:00"}]

    monkeypatch.setattr(catalogue_build, "read_modern_metadata", fake_read_modern_metadata)
    monkeypatch.setattr(generate_catalogue, "read_modern_metadata", fake_read_modern_metadata)
    monkeypatch.setattr(
        catalogue_build,
        "read_monitoring_locations",
        lambda _path: (location_features, [{"retrieved_at": "2026-11-03T12:30:00+00:00"}]),
    )

    out_dir = tmp_path / "native-out"
    assert (
        generate_catalogue.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )
    native_df = pl.read_parquet(out_dir / "native.parquet")
    assert native_df["station_id"].to_list() == ["001", "002"]
    assert native_df["retrieved_at"].unique().to_list() == [datetime(2026, 11, 3, 12, 30, tzinfo=UTC)]


def test_native_only_cli_rejects_invalid_retention_before_reading_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rivretrieve._internal.providers.us_usgs import catalogue_build, generate_catalogue

    evidence_root, receipt_path = _write_native_only_handoff(
        tmp_path,
        retention_doc={"schema_version": 1, "historical_sources": [], "retained_station_ids": []},
    )
    called: list[str] = []

    def forbidden(_path: Path):
        called.append("read")
        raise AssertionError("sources must not be read when retention manifest is invalid")

    monkeypatch.setattr(catalogue_build, "read_modern_metadata", forbidden)
    monkeypatch.setattr(catalogue_build, "read_monitoring_locations", forbidden)

    with pytest.raises(FatalContractError):
        generate_catalogue.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(tmp_path / "native-out"),
            ]
        )
    assert called == []
