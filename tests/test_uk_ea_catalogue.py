"""Offline tests for the Environment Agency Hydrology API (``uk_ea``) station catalogue."""

from __future__ import annotations

import copy
import hashlib
from datetime import UTC, date, datetime

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.source_series import ClippingAxis

LICENSE_TEXT = "OGL 3"
CITATION_TEXT = "© Environment Agency copyright and/or database right 2015. All rights reserved."
CORE = "http://environment.data.gov.uk/reference/def/core/"
STATIONS = "http://environment.data.gov.uk/hydrology/id/stations/"
MEASURES = "http://environment.data.gov.uk/hydrology/id/measures/"
RETRIEVED = RetrievedAt(datetime(2026, 12, 19, 15, 32, 6, tzinfo=UTC))


def _embedded(measure_id: str, parameter: str, period: int | None, statistic: str) -> dict[str, object]:
    return {
        "@id": MEASURES + measure_id,
        "parameter": parameter,
        "period": period,
        "valueStatistic": {"@id": CORE + statistic},
    }


def _record(
    station: str,
    measure_id: str,
    parameter: str,
    period: int | None,
    statistic: str,
    unit_name: str,
    observation: str = "Qualified",
) -> dict[str, object]:
    return {
        "@id": MEASURES + measure_id,
        "parameter": parameter,
        "period": period,
        "valueStatistic": {"@id": CORE + statistic, "label": statistic},
        "unitName": unit_name,
        "observationType": {"@id": CORE + observation, "label": observation},
        "station": {"@id": STATIONS + station},
    }


def _station(notation: str, measures: list[dict[str, object]], **fields: object) -> dict[str, object]:
    return {"@id": STATIONS + notation, "notation": notation, "measures": measures, **fields}


def _status(label: str) -> dict[str, object]:
    return {
        "@id": "http://environment.data.gov.uk/flood-monitoring/def/core/status" + label.replace(" ", ""),
        "label": label,
    }


def _payloads() -> tuple[dict[str, object], list[dict[str, object]]]:
    """A listing covering membership, identity, names and coordinates, with its inventories."""
    flow = [
        ("felsted-q15", 900, "instantaneous"),
        ("felsted-qmean", 86400, "mean"),
        ("felsted-qmin", 86400, "minimum"),
        ("felsted-qmax", 86400, "maximum"),
    ]
    stations = [
        _station(
            "bf679fd0",
            [_embedded(m, "flow", p, s) for m, p, s in flow]
            + [_embedded("felsted-h15", "level", 900, "instantaneous")],
            label="Felsted",
            riverName="River Chelmer",
            lat=51.85,
            long=0.44,
            catchmentArea=133.9,
            dateOpened="1932-10-01",
            stationGuid="bf679fd0",
            wiskiID="E21856",
            stationReference="E21856",
            RLOIid="6109",
            nrfaStationID="37020",
            status=[_status("Active")],
        ),
        _station(
            "loudsmill_2044",
            [_embedded("loudsmill-hmin", "level", 86400, "minimum")],
            label=["Beach's Mill", "Beach'S Mill"],
            riverName=["Afon Tanat", "River Tanat"],
            lat=50.7,
            long=-2.4,
            dateOpened="1998-01-01",
            dateClosed=["2015-01-31", "2024-03-14"],
            stationGuid=["loudsmill", "loudsmill-b"],
            wiskiID=["44201", "44202"],
            RLOIid=["3060", "3287"],
            colocatedStation=[{"@id": STATIONS + "raingauge"}, {"@id": STATIONS + "borehole"}],
            status=[_status("Closed")],
        ),
        _station(
            "cosford",
            [_embedded("cosford-t", "TEMPERATURE", 86400, "mean")],
            label="Cosford",
            stationGuid="cosford",
            wiskiID="2134",
            status=[_status("Level Suspended"), _status("Suspended")],
            statusReason="Data Temporarily Suspended",
            dataQualityMessage="High flows should be treated with caution.",
        ),
        _station("raingauge", [_embedded("rain-1", "rainfall", 900, "total")], label="Rain"),
        _station("borehole", [_embedded("gw-1", "level", None, "instantaneous")], label="Borehole"),
        _station("wq-site", [_embedded("wq-t", "TEMPERATURE", 900, "instantaneous")], label="Water quality"),
        _station("empty", None, label="No measures"),
    ]
    inventories = [
        {"items": [_record("bf679fd0", m, "flow", p, s, "m3/s") for m, p, s in flow], "meta": {"limit": 20000}},
        {
            "items": [
                _record("bf679fd0", "felsted-h15", "level", 900, "instantaneous", "m"),
                _record("loudsmill_2044", "loudsmill-hmin", "level", 86400, "minimum", "m"),
                _record("borehole", "gw-1", "level", None, "instantaneous", "mAOD"),
            ],
            "meta": {"limit": 20000},
        },
        {
            "items": [
                _record("cosford", "cosford-t", "TEMPERATURE", 86400, "mean", "°C"),
                _record("wq-site", "wq-t", "TEMPERATURE", 900, "instantaneous", "°C", "Measured"),
            ],
            "meta": {"limit": 20000},
        },
    ]
    return {"items": stations, "meta": {"limit": 20000}}, inventories


def _native(listing=None, inventories=None):
    from rivretrieve._internal.providers.uk_ea.generate_catalogue import station_native_table

    default_listing, default_inventories = _payloads()
    return station_native_table(
        default_listing if listing is None else listing,
        default_inventories if inventories is None else inventories,
        retrieved_at=RETRIEVED,
    )


def test_membership_is_every_station_with_an_in_scope_measure_whatever_its_status() -> None:
    native = _native().data

    # Rainfall, groundwater (mAOD), Measured temperature and measure-less stations are out.
    assert native["notation"].to_list() == ["bf679fd0", "cosford", "loudsmill_2044"]
    felsted = native.filter(pl.col("notation") == "bf679fd0").row(0, named=True)
    assert felsted["measure_discharge_daily_mean"] == MEASURES + "felsted-qmean"
    assert felsted["measure_stage_15min_instantaneous"] == MEASURES + "felsted-h15"
    assert felsted["measure_stage_daily_min"] is None
    cosford = native.filter(pl.col("notation") == "cosford").row(0, named=True)
    assert cosford["measure_water_temperature_daily_mean"] == MEASURES + "cosford-t"
    assert (cosford["lat"], cosford["long"]) == (None, None)


def _station_metadata(native=None):
    from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
    from rivretrieve._internal.providers.uk_ea.origins import STATION_CATALOGUE_ORIGINS, STATION_METADATA_FIELDS

    built, catalogue = _catalogue()
    table, fields = build_station_metadata_v4(
        "uk_ea",
        built if native is None else native,
        catalogue.stations,
        STATION_CATALOGUE_ORIGINS["station_id"],
        STATION_METADATA_FIELDS,
    )
    rows = {row["station_id"]: row for row in table.iter_rows(named=True)}
    return rows, {field["source_field"]: field for field in fields}


def test_measures_are_classified_from_inventory_fields_not_notation() -> None:
    listing, inventories = _payloads()
    # A notation that reads like flow, published as river level, is river level.
    listing["items"][2]["measures"] = [_embedded("cosford-flow-m-86400-m3s-qualified", "level", 900, "instantaneous")]
    inventories[1]["items"].append(
        _record("cosford", "cosford-flow-m-86400-m3s-qualified", "level", 900, "instantaneous", "m")
    )
    cosford = _native(listing, inventories).data.filter(pl.col("notation") == "cosford").row(0, named=True)
    assert cosford["measure_stage_15min_instantaneous"] == MEASURES + "cosford-flow-m-86400-m3s-qualified"
    assert cosford["measure_discharge_daily_mean"] is None


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda listing, inv: inv[0]["items"].pop(), "not classified by a retained inventory"),
        (lambda listing, inv: inv[1]["items"][0].update(period=3600), "disagrees with its inventory record"),
        (lambda listing, inv: inv[1]["items"][0].update(unitName="mm"), "unrecognised published fields"),
        (
            lambda listing, inv: inv[1]["items"][0].update(station={"@id": STATIONS + "cosford"}),
            "at another station",
        ),
        (
            lambda listing, inv: (
                listing["items"][0]["measures"].append(_embedded("felsted-h15-b", "level", 900, "instantaneous")),
                inv[1]["items"].append(_record("bf679fd0", "felsted-h15-b", "level", 900, "instantaneous", "m")),
            ),
            "lists two measures for product",
        ),
        (
            lambda listing, inv: inv[1]["items"][1].update(qualifier="Downstream Stage"),
            "carries a qualifier",
        ),
        (
            lambda listing, inv: inv[1]["items"][1].update(datumType={"@id": "rt:ASD"}),
            "carries a datumType",
        ),
        (lambda listing, inv: listing["items"][2]["measures"][0].pop("parameter"), "without a parameter"),
        (
            lambda listing, inv: listing["items"][2]["measures"][0].update(parameter="temperature"),
            "disagrees with its inventory record",
        ),
        (
            lambda listing, inv: (
                listing["items"][2]["measures"][0].update(parameter="temperature"),
                inv[2]["items"][0].update(parameter="temperature"),
            ),
            "unrecognised published fields",
        ),
        (lambda listing, inv: listing["items"].append(copy.deepcopy(listing["items"][0])), "repeats notation"),
        (lambda listing, inv: listing["meta"].update(limit=7), "may be truncated"),
        (lambda listing, inv: inv[2]["meta"].update(limit=2), "may be truncated"),
        (lambda listing, inv: listing["items"][0].update(lat=None), "only one coordinate"),
        (lambda listing, inv: listing["items"][0].update(riverName=[]), "unsupported riverName"),
        (lambda listing, inv: listing["items"][0].update(wiskiID=["E21856", None]), "unsupported wiskiID"),
        (lambda listing, inv: listing["items"][0].update(statusReason=["a", "b"]), "unsupported statusReason"),
        (lambda listing, inv: listing["items"][0].update(dateOpened="1932"), "unsupported dateOpened"),
        (lambda listing, inv: listing["items"][0].update(dateClosed="closed"), "unsupported dateClosed"),
        (lambda listing, inv: listing["items"][0].update(status=[{"@id": "x"}]), "unsupported status"),
        (lambda listing, inv: listing["items"][0].update(colocatedStation=["x"]), "unsupported colocatedStation"),
        (
            lambda listing, inv: listing["items"][0].update(colocatedStation=[{"@id": STATIONS + "unlisted"}]),
            "links to an unlisted station",
        ),
    ],
)
def test_unclassifiable_or_ambiguous_inputs_fail_the_build(mutate, message: str) -> None:
    listing, inventories = _payloads()
    mutate(listing, inventories)
    with pytest.raises(FatalContractError, match=message):
        _native(listing, inventories)


def _provenance():
    from rivretrieve._internal.providers.uk_ea.origins import build_acquisition_provenance

    def recording(name: str, url: str, body: bytes, retrieved_at: str) -> RecordingReference:
        return RecordingReference(
            recording_id=name,
            repository_path=f"maintenance/catalogue/uk_ea/official/web/{name}.body",
            source_url=url,
            retrieved_at=retrieved_at,
            media_type="application/json",
            sha256=hashlib.sha256(body).hexdigest(),
        )

    base = "https://environment.data.gov.uk/hydrology/"
    listing = recording(
        "uk-ea-stations-listing-full", base + "id/stations.json", b"listing", "2026-12-19T15:32:06+00:00"
    )
    inventory = recording(
        "uk-ea-measures-inventory-level", base + "id/measures.json", b"inventory", "2026-12-19T15:32:22+00:00"
    )
    reference = recording(
        "uk-ea-hydrology-reference", base + "doc/reference", b"reference", "2026-12-18T17:06:39+00:00"
    )
    attribution = recording(
        "uk-ea-dgu-hydrological-open-data",
        "https://www.data.gov.uk/dataset/hydrological-open-data",
        b"attribution",
        "2026-12-18T17:06:41+00:00",
    )
    faqs = "https://environment.data.gov.uk/support/faqs/275875350/"
    water_day = recording("uk-ea-dsp-faq-275875633", faqs + "275875633", b"water day", "2026-12-19T21:09:44+00:00")
    gmt = recording("uk-ea-dsp-faq-275875667", faqs + "275875667", b"gmt", "2026-12-19T21:10:06+00:00")
    selected = (listing, inventory, reference, attribution, water_day, gmt)

    def acquisition(item: RecordingReference) -> AcquisitionRecord:
        return AcquisitionRecord(
            acquisition_id=item.recording_id,
            method="http_request",
            instant_type="retrieval",
            description=f"Synthetic {item.recording_id}",
            requested_from=(item.source_url,),
            retrieved_at_start=item.retrieved_at,
            recording_ids=(item.recording_id,),
        )

    def bind(item: RecordingReference, *facts: str) -> FactBinding:
        return FactBinding(
            fact_group=item.recording_id, facts=facts, source_id="uk_ea", acquisition_id=item.recording_id
        )

    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/uk_ea/official/native.parquet",
            revision="0" * 40,
            sha256=hashlib.sha256(b"native").hexdigest(),
            byte_size=123,
        ),
        selected,
        acquisitions=tuple(acquisition(item) for item in selected),
        source_bindings=(
            bind(listing, "source.station.listing", "source.provider.license"),
            bind(inventory, "source.product.measure_inventories"),
            bind(
                reference,
                "source.station.crs_not_published",
                "source.station.catchment_area_definition",
                "source.station.metadata_definitions",
                "source.series.field_definitions",
            ),
            bind(attribution, "source.provider.citation", "source.series.dataset_gmt_note"),
            bind(water_day, "source.series.water_day"),
            bind(gmt, "source.series.recorded_in_gmt"),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text=LICENSE_TEXT,
                recording_id=listing.recording_id,
                fact="source.provider.license",
                verification_status="verified_public_recording",
            ),
            SourceStatement(
                kind="citation",
                exact_text=CITATION_TEXT,
                recording_id=attribution.recording_id,
                fact="source.provider.citation",
                verification_status="verified_public_recording",
            ),
        ),
    )


def _catalogue():
    from rivretrieve._internal.providers.uk_ea.generate_catalogue import build_catalogue
    from rivretrieve._internal.providers.uk_ea.origins import STATION_CATALOGUE_ORIGINS

    native = _native()
    return native, build_catalogue(
        native, STATION_CATALOGUE_ORIGINS, checked_on=date(2026, 12, 19), provenance=_provenance()
    )


def test_every_listed_station_product_is_unknown_without_record_dates() -> None:
    from rivretrieve._internal.providers.uk_ea.generate_catalogue import AVAILABILITY_REASON

    _, catalogue = _catalogue()
    pairs = catalogue.station_products
    assert sorted(pairs.select("station_id", "product_id").iter_rows()) == [
        ("bf679fd0", "discharge_15min_instantaneous"),
        ("bf679fd0", "discharge_daily_max"),
        ("bf679fd0", "discharge_daily_mean"),
        ("bf679fd0", "discharge_daily_min"),
        ("bf679fd0", "stage_15min_instantaneous"),
        ("cosford", "water_temperature_daily_mean"),
        ("loudsmill_2044", "stage_daily_min"),
    ]
    assert pairs["availability"].cast(pl.String).unique().to_list() == ["unknown"]
    assert pairs["availability_reason"].unique().to_list() == [AVAILABILITY_REASON]
    assert pairs["published_record_start_date"].null_count() == pairs.height
    assert pairs["published_record_end_date"].null_count() == pairs.height
    assert pairs["last_catalogue_check"].unique().to_list() == [date(2026, 12, 19)]


def test_stations_keep_published_identity_and_coordinates_with_unknown_crs() -> None:
    _, catalogue = _catalogue()
    assert catalogue.stations.to_dicts() == [
        {"provider_id": "uk_ea", "station_id": "bf679fd0", "latitude": 51.85, "longitude": 0.44, "crs": "unknown"},
        {"provider_id": "uk_ea", "station_id": "cosford", "latitude": None, "longitude": None, "crs": "unknown"},
        {"provider_id": "uk_ea", "station_id": "loudsmill_2044", "latitude": 50.7, "longitude": -2.4, "crs": "unknown"},
    ]


def test_products_carry_their_published_physical_facts() -> None:
    _, catalogue = _catalogue()
    products = catalogue.products
    assert products.height == 11
    facts = {
        row["product_id"]: (row["frequency"], row["statistic"], row["period_type"], row["period_anchor"])
        for row in products.iter_rows(named=True)
    }
    assert facts["discharge_15min_instantaneous"] == ("PT15M", "instantaneous", "instant", "unknown")
    assert facts["discharge_daily_mean"] == ("P1D", "mean", "interval", "start")
    assert facts["stage_daily_max"] == ("P1D", "max", "interval", "unknown")
    assert facts["water_temperature_daily_min"] == ("P1D", "min", "interval", "unknown")
    assert set(products.select("observed_property", "unit").unique().iter_rows()) == {
        ("discharge", "m3/s"),
        ("stage", "m"),
        ("water_temperature", "degC"),
    }
    row = products.filter(pl.col("product_id") == "discharge_daily_mean").row(0, named=True)
    assert row["native_id"] == "flow|86400|mean|m3/s|Qualified"
    assert products["native_id"].n_unique() == 11


def test_each_measure_carries_its_product_facts_and_clips_on_source_timestamps() -> None:
    from rivretrieve._internal.providers.uk_ea.series import physical_facts

    _, catalogue = _catalogue()
    for item in catalogue.source_descriptions.descriptions:
        assert item.facts == (physical_facts(item.product_id),)
        assert item.facts[0].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert item.variant is None


def test_each_listed_measure_is_its_own_source_series() -> None:
    _, catalogue = _catalogue()
    descriptions = {
        (item.station_id, item.product_id): (item.native_coordinate, item.identity.published_id)
        for item in catalogue.source_descriptions.descriptions
    }
    assert len(descriptions) == catalogue.station_products.height
    assert descriptions[("loudsmill_2044", "stage_daily_min")] == (
        MEASURES + "loudsmill-hmin",
        MEASURES + "loudsmill-hmin",
    )


def test_terms_come_only_from_verified_statements() -> None:
    _, catalogue = _catalogue()
    assert catalogue.provider_info["license"] == LICENSE_TEXT
    assert catalogue.provider_info["citation"] == CITATION_TEXT
    assert catalogue.provider_info["catalogue_version"] == "2026-12-19"
    assert catalogue.provider_info["bulk_observations"] == "none"


def test_last_catalogue_check_must_be_the_listing_retrieval_date() -> None:
    from rivretrieve._internal.providers.uk_ea.generate_catalogue import build_catalogue
    from rivretrieve._internal.providers.uk_ea.origins import STATION_CATALOGUE_ORIGINS

    with pytest.raises(FatalContractError, match="retrieval date"):
        build_catalogue(_native(), STATION_CATALOGUE_ORIGINS, checked_on=date(2026, 12, 20), provenance=_provenance())


def test_shared_columns_hold_a_name_only_where_exactly_one_is_published() -> None:
    rows, _ = _station_metadata()
    shared = {
        station: (row["station_name"], row["water_body_name"], row["drainage_area_km2"], row["elevation_m"])
        for station, row in rows.items()
    }
    assert shared == {
        "bf679fd0": ("Felsted", "River Chelmer", 133.9, None),
        "cosford": ("Cosford", None, None, None),
        "loudsmill_2044": (None, None, None, None),
    }


def test_agency_fields_keep_every_published_value_in_published_order() -> None:
    rows, _ = _station_metadata()
    agency_fields = (
        "label",
        "riverName",
        "dateOpened",
        "dateClosed",
        "stationGuid",
        "wiskiID",
        "stationReference",
        "RLOIid",
        "nrfaStationID",
        "colocatedStation",
        "status",
        "statusReason",
        "dataQualityMessage",
    )
    assert {station: tuple(row[field] for field in agency_fields) for station, row in rows.items()} == {
        "bf679fd0": (
            ["Felsted"],
            ["River Chelmer"],
            date(1932, 10, 1),
            None,
            ["bf679fd0"],
            ["E21856"],
            "E21856",
            ["6109"],
            "37020",
            None,
            ["Active"],
            None,
            None,
        ),
        "cosford": (
            ["Cosford"],
            None,
            None,
            None,
            ["cosford"],
            ["2134"],
            None,
            None,
            None,
            None,
            ["Level Suspended", "Suspended"],
            "Data Temporarily Suspended",
            "High flows should be treated with caution.",
        ),
        "loudsmill_2044": (
            ["Beach's Mill", "Beach'S Mill"],
            ["Afon Tanat", "River Tanat"],
            date(1998, 1, 1),
            [date(2015, 1, 31), date(2024, 3, 14)],
            ["loudsmill", "loudsmill-b"],
            ["44201", "44202"],
            None,
            ["3060", "3287"],
            None,
            ["raingauge", "borehole"],
            ["Closed"],
            None,
            None,
        ),
    }


def test_station_condition_fields_state_their_snapshot_date() -> None:
    from rivretrieve._internal.providers.uk_ea.origins import STATION_METADATA_NOTICE

    _, fields = _station_metadata()
    for name in ("status", "statusReason", "dataQualityMessage"):
        assert "19 December 2026" in fields[name]["description"]
    assert "19 December 2026" in STATION_METADATA_NOTICE
    assert all(field["description"] and field["reference_url"] for field in fields.values())


def test_declaration_is_live_without_credentials_and_recommends_one_request_in_flight() -> None:
    from rivretrieve._internal.providers.uk_ea.declaration import declaration

    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()
    (policy,) = declaration.service_policies
    assert policy.service_id == "uk_ea.hydrology"
    assert policy.host_origins == ("https://environment.data.gov.uk",)
    assert policy.operations == ("observations", "lookup", "catalogue_capture")
    assert policy.recommendations.max_in_flight == 1
    assert policy.recommendations.minimum_interval_seconds == 1.0
