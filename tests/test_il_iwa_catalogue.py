"""Unit tests for the Israel Water Authority (``il_iwa``) offline catalogue builder and origins."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import EvidenceState


def _ckan_payload(records: list[dict[str, object]], fields: list[dict[str, str]] | None = None) -> bytes:
    if fields is None:
        keys = list(records[0].keys()) if records else []
        fields = [{"id": key, "type": "text"} for key in keys]
    return json.dumps(
        {"success": True, "result": {"total": len(records), "fields": fields, "records": records}},
        ensure_ascii=False,
    ).encode("utf-8")


def _sample_provenance():
    from rivretrieve._internal.providers.il_iwa.origins import build_acquisition_provenance

    rec_station = RecordingReference(
        recording_id="il-iwa-cat-hydro-station-all",
        repository_path="maintenance/catalogue/il_iwa/official/web/il-iwa-cat-hydro-station-all.body",
        source_url="https://data.gov.il/api/3/action/datastore_search?resource_id=a0522b41-00ad-4367-a00a-2d97b050ec1d",
        retrieved_at=datetime(2026, 12, 18, 7, 50, tzinfo=UTC),
        media_type="application/json",
        sha256="a" * 64,
    )
    rec_terms = RecordingReference(
        recording_id="il-iwa-terms-he-human-capture",
        repository_path="maintenance/catalogue/il_iwa/official/access_web/il-iwa-terms-he-human-capture.body",
        source_url="https://data.gov.il/he/terms-of-use",
        retrieved_at=datetime(2026, 12, 17, 21, 15, 55, tzinfo=UTC),
        media_type="text/plain",
        sha256="b" * 64,
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="il-iwa-catalogue-2026-12-18",
            method="http_campaign",
            instant_type="retrieval",
            description="Israel Water Authority CKAN hydro_station and membership capture",
            requested_from=(rec_station.source_url,),
            retrieved_at_start=rec_station.retrieved_at,
            recording_ids=(rec_station.recording_id,),
        ),
        AcquisitionRecord(
            acquisition_id="il-iwa-terms-2026-12-17",
            method="http_request",
            instant_type="retrieval",
            description="Human mobile browser capture of data.gov.il Hebrew terms-of-use page",
            requested_from=(rec_terms.source_url,),
            retrieved_at_start=rec_terms.retrieved_at,
            recording_ids=(rec_terms.recording_id,),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="stations_and_membership",
            source_id="il_iwa",
            acquisition_id="il-iwa-catalogue-2026-12-18",
            facts=(
                "source.station.hydro_station_registry",
                "source.station.itm_coordinates",
                "source.product.ckan_packages",
                "source.product.series_meaning_witnesses",
                "source.station_product.level_discharge_membership",
                "source.station_product.hidrograph_membership",
                "source.station_product.maxdischarge_membership",
            ),
        ),
        FactBinding(
            fact_group="terms_legal",
            source_id="il_iwa",
            acquisition_id="il-iwa-terms-2026-12-17",
            facts=("source.provider.terms", "source.provider.citation"),
        ),
    )
    statements = (
        SourceStatement(
            kind="terms",
            recording_id="il-iwa-terms-he-human-capture",
            fact="source.provider.terms",
            verification_status="verified_public_recording",
            exact_text="רישיון זה מעניק לך רישיון עולמי, ללא תמלוגים, בלתי מוגבל בזמן ולא בלעדי לשימוש במידע בכפוף לתנאים שלהלן.",
        ),
        SourceStatement(
            kind="citation",
            recording_id="il-iwa-terms-he-human-capture",
            fact="source.provider.citation",
            verification_status="verified_public_recording",
            exact_text="בשימוש במידע, עליך לציין את מקור המידע.",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/il_iwa/official/native.parquet",
            revision="0" * 40,
            sha256="c" * 64,
            byte_size=1234,
        ),
        (rec_station, rec_terms),
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )


def _sample_native_table():
    from rivretrieve._internal.providers.il_iwa.generate_catalogue import station_native_table

    hydro_bytes = _ckan_payload(
        [
            {
                "זיהוי תחנה": 2105,
                "שם עברית": "כזיב - גשר הזיו",
                "שם אנגלית": "KEZIV - HAZIV BRIDGE",
                "תאריך הקמה": "01/10/1966",
                "שטח היקוות (קמ''ר)": 130,
                "שטח משותף": "לא",
                "נ.צ. X (רוחב)": 210315,
                "נ.צ. Y (רוחב)": 772922,
                "מספר קבוצה": 2106,
                "תחום התנקזות של נחל ראשי": "כזיב",
                "סטטוס תחנה נוכחי": "פעילה",
            },
            {
                "זיהוי תחנה": 17141,
                "שם עברית": "נטוף - ע''י גשר הכביש",
                "שם אנגלית": "NATUF - NEAR ROAD BRIDGE",
                "תאריך הקמה": "01/10/1980",
                "שטח היקוות (קמ''ר)": None,
                "שטח משותף": "",
                "נ.צ. X (רוחב)": None,
                "נ.צ. Y (רוחב)": None,
                "מספר קבוצה": None,
                "תחום התנקזות של נחל ראשי": "ירקון",
                "סטטוס תחנה נוכחי": "לא פעילה",
            },
            {
                "זיהוי תחנה": 30110,
                "שם עברית": "בניאס - שמורת טבע",
                "שם אנגלית": "BANYAS-THE NATURE RESERVE",
                "תאריך הקמה": "01/10/1969",
                "שטח היקוות (קמ''ר)": 99999,
                "שטח משותף": "לא",
                "נ.צ. X (רוחב)": 264800,
                "נ.צ. Y (רוחב)": 794900,
                "מספר קבוצה": None,
                "תחום התנקזות של נחל ראשי": "חרמון",
                "סטטוס תחנה נוכחי": "פעילה",
            },
            {
                "זיהוי תחנה": 23103,
                "שם עברית": "הרועה - הר הנגב 6",
                "שם אנגלית": "HARO'A - HAR HANEGEV 6",
                "תאריך הקמה": "01/10/1965",
                "שטח היקוות (קמ''ר)": 0,
                "שטח משותף": "לא",
                "נ.צ. X (רוחב)": 178500,
                "נ.צ. Y (רוחב)": 533200,
                "מספר קבוצה": None,
                "תחום התנקזות של נחל ראשי": "בשור",
                "סטטוס תחנה נוכחי": "לא פעילה",
            },
        ]
    )
    # Two level_discharge pages: one standard spelling (with all-null row for 17141) and one 1960-1980 spelling
    ld_pages = (
        _ckan_payload(
            [
                {"זיהוי תחנה הידרומטרית": 2105, "ספיקה יומית ממוצעת (מ''ק/שניה)": 1.25},
                {"זיהוי תחנה הידרומטרית": 17141, "ספיקה יומית ממוצעת (מ''ק/שניה)": None},
            ]
        ),
        _ckan_payload(
            [
                {"זיהוי תחנה הידרומטרית": 30110, "ספיקה יומית ממוצעת (מטר קוב/שניה)": 2.4},
            ]
        ),
    )
    # Hidrograph page: 2105 has both Q and stage; 30110 has Q with null stage; 999999 is an orphan absent from hydro_station
    hg_pages = (
        _ckan_payload(
            [
                {"זיהוי תחנה": 2105, "ספיקה (מ''ק/שנייה)": 4.5, "רום המים (מ')": 1.1},
                {"זיהוי תחנה": 30110, "ספיקה (מ''ק/שנייה)": 3.0, "רום המים (מ')": None},
                {"זיהוי תחנה": 999999, "ספיקה (מ''ק/שנייה)": 9.9, "רום המים (מ')": None},
            ]
        ),
    )
    # maxdischarge_yearlyvolume: 2105 has both Q & stage; 23103 has Q with null stage
    mx_bytes = _ckan_payload(
        [
            {"זיהוי תחנה": 2105, "ספיקה מקסימלית (מ''ק/שניה)": 24.12, "רום המים (מ')": 2.3},
            {"זיהוי תחנה": 23103, "ספיקה מקסימלית (מ''ק/שניה)": 1.125, "רום המים (מ')": None},
        ]
    )
    return station_native_table(
        hydro_bytes,
        level_discharge_pages=ld_pages,
        hidrograph_pages=hg_pages,
        maxdischarge_bytes=mx_bytes,
        retrieved_at=RetrievedAt(datetime(2026, 12, 18, 7, 50, tzinfo=UTC)),
    )


def test_build_catalogue_reprojects_itm_handles_missing_coords_and_membership() -> None:
    from rivretrieve._internal.providers.il_iwa.generate_catalogue import (
        PRODUCT_SPECS,
        build_catalogue,
    )
    from rivretrieve._internal.providers.il_iwa.origins import STATION_CATALOGUE_ORIGINS

    native = _sample_native_table()
    assert native.data.height == 4
    provenance = _sample_provenance()
    generated = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 18),
        provenance=provenance,
    )

    # 1. Coordinates & CRS: Keziv Bridge 2105 ITM -> WGS84; 17141 missing coords -> crs="unknown"
    stations = {row["station_id"]: row for row in generated.stations.iter_rows(named=True)}
    assert set(stations) == {"2105", "17141", "30110", "23103"}
    assert stations["2105"]["crs"] == "EPSG:4326"
    assert stations["2105"]["longitude"] == pytest.approx(35.107, abs=0.01)
    assert stations["2105"]["latitude"] == pytest.approx(33.051, abs=0.01)
    assert stations["17141"]["crs"] == "unknown"
    assert stations["17141"]["latitude"] is None
    assert stations["17141"]["longitude"] is None

    # 2. Five products projected deterministically from Step 3 PhysicalFacts via product_row
    from rivretrieve._internal.providers.il_iwa.series import SPECS_BY_PRODUCT_ID, physical_facts
    from rivretrieve._internal.source_series import admission

    assert generated.products.height == 5 == len(PRODUCT_SPECS)
    products_by_id = {row["product_id"]: row for row in generated.products.iter_rows(named=True)}
    assert products_by_id["level_discharge_daily_discharge"] == {
        "provider_id": "il_iwa",
        "product_id": "level_discharge_daily_discharge",
        "observed_property": "discharge",
        "frequency": "P1D",
        "statistic": "mean",
        "period_type": "unknown",
        "period_anchor": "unknown",
        "unit": "m3/s",
        "native_id": "level_discharge:ספיקה יומית ממוצעת",
    }
    assert products_by_id["hidrograph_event_discharge"] == {
        "provider_id": "il_iwa",
        "product_id": "hidrograph_event_discharge",
        "observed_property": "discharge",
        "frequency": "unknown",
        "statistic": "instantaneous",
        "period_type": "instant",
        "period_anchor": "measurement_time",
        "unit": "m3/s",
        "native_id": "hidrograph:ספיקה",
    }
    assert products_by_id["hidrograph_event_stage"] == {
        "provider_id": "il_iwa",
        "product_id": "hidrograph_event_stage",
        "observed_property": "stage",
        "frequency": "unknown",
        "statistic": "instantaneous",
        "period_type": "instant",
        "period_anchor": "measurement_time",
        "unit": "m",
        "native_id": "hidrograph:רום המים",
    }
    assert products_by_id["maxdischarge_annual_peak_discharge"] == {
        "provider_id": "il_iwa",
        "product_id": "maxdischarge_annual_peak_discharge",
        "observed_property": "discharge",
        "frequency": "P1Y",
        "statistic": "max",
        "period_type": "unknown",
        "period_anchor": "start",
        "unit": "m3/s",
        "native_id": "maxdischarge_yearlyvolume:ספיקה מקסימלית",
    }
    assert products_by_id["maxdischarge_annual_peak_stage"] == {
        "provider_id": "il_iwa",
        "product_id": "maxdischarge_annual_peak_stage",
        "observed_property": "stage",
        "frequency": "P1Y",
        "statistic": "unknown",
        "period_type": "unknown",
        "period_anchor": "start",
        "unit": "m",
        "native_id": "maxdischarge_yearlyvolume:רום המים",
    }

    # 3. Source descriptions carry verified Step 3 PhysicalFacts & supported admission
    assert len(generated.source_descriptions.descriptions) == 5
    for desc in generated.source_descriptions.descriptions:
        assert desc.variant is None
        assert len(desc.facts) == 1
        pf = desc.facts[0]
        assert pf == physical_facts(SPECS_BY_PRODUCT_ID[desc.product_id])
        assert admission(pf).status == "supported"
        assert pf.time_zone.state is EvidenceState.SOURCE_SILENT
        assert pf.day_definition.state is EvidenceState.SOURCE_SILENT
        assert pf.vertical_reference.state is EvidenceState.SOURCE_SILENT
        assert pf.vertical_datum.state is EvidenceState.SOURCE_SILENT

    # 4. Strict non-null station_products availability (4 stations x 5 products = 20 rows)
    assert generated.station_products.height == 20
    sp = {(row["station_id"], row["product_id"]): row for row in generated.station_products.iter_rows(named=True)}
    assert sp[("2105", "level_discharge_daily_discharge")]["availability"] == "available"
    assert sp[("17141", "level_discharge_daily_discharge")]["availability"] == "unknown"  # all-null row
    assert sp[("30110", "level_discharge_daily_discharge")]["availability"] == "available"  # 1960-1980 spelling
    assert sp[("2105", "hidrograph_event_discharge")]["availability"] == "available"
    assert sp[("2105", "hidrograph_event_stage")]["availability"] == "available"
    assert sp[("30110", "hidrograph_event_discharge")]["availability"] == "available"
    assert sp[("30110", "hidrograph_event_stage")]["availability"] == "unknown"
    assert sp[("2105", "maxdischarge_annual_peak_discharge")]["availability"] == "available"
    assert sp[("2105", "maxdischarge_annual_peak_stage")]["availability"] == "available"
    assert sp[("23103", "maxdischarge_annual_peak_discharge")]["availability"] == "available"
    assert sp[("23103", "maxdischarge_annual_peak_stage")]["availability"] == "unknown"
    for row in sp.values():
        assert row["published_record_start_date"] is None
        assert row["published_record_end_date"] is None
        assert row["availability"] != "unavailable"

    # 5. Provider info: live-only (bulk_observations="none"), license=None (mixed regimes), verbatim Hebrew citation
    assert generated.provider_info["bulk_observations"] == "none"
    assert generated.provider_info["license"] is None
    assert generated.provider_info["citation"] == "בשימוש במידע, עליך לציין את מקור המידע."


def test_station_metadata_maps_v4_core_extra_fields_and_preserves_99999_and_0() -> None:
    from rivretrieve._internal.providers.il_iwa.generate_catalogue import build_catalogue
    from rivretrieve._internal.providers.il_iwa.origins import STATION_CATALOGUE_ORIGINS, STATION_METADATA_FIELDS

    native = _sample_native_table()
    generated = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 18),
        provenance=_sample_provenance(),
    )
    projected, catalog = build_station_metadata_v4(
        "il_iwa",
        native,
        generated.stations,
        STATION_CATALOGUE_ORIGINS["station_id"],
        STATION_METADATA_FIELDS,
    )

    assert projected.height == 4
    rows = {row["station_id"]: row for row in projected.iter_rows(named=True)}
    assert rows["2105"]["station_name"] == "כזיב - גשר הזיו"
    assert rows["2105"]["water_body_name"] is None
    assert rows["2105"]["drainage_area_km2"] == 130.0
    assert rows["30110"]["drainage_area_km2"] == 99999.0
    assert rows["23103"]["drainage_area_km2"] == 0.0
    assert rows["17141"]["drainage_area_km2"] is None
    assert projected["water_body_name"].null_count() == 4
    assert projected["elevation_m"].null_count() == 4
    assert projected["elevation_datum"].null_count() == 4

    assert rows["2105"]["תחום התנקזות של נחל ראשי"] == "כזיב"
    assert rows["2105"]["שם אנגלית"] == "KEZIV - HAZIV BRIDGE"
    assert rows["2105"]["תאריך הקמה"] == "01/10/1966"
    assert rows["2105"]["שטח משותף"] == "לא"
    assert rows["2105"]["מספר קבוצה"] == "2106"
    assert rows["2105"]["סטטוס תחנה נוכחי"] == "פעילה"
    assert rows["17141"]["שטח משותף"] is None
    assert rows["17141"]["מספר קבוצה"] is None

    by_field = {entry["source_field"]: entry for entry in catalog}
    assert set(by_field) == {
        "שם עברית",
        "שטח היקוות (קמ''ר)",
        "תחום התנקזות של נחל ראשי",
        "שם אנגלית",
        "תאריך הקמה",
        "שטח משותף",
        "מספר קבוצה",
        "סטטוס תחנה נוכחי",
    }
    assert by_field["שם עברית"]["core_column"] == "station_name"
    assert by_field["שם עברית"]["in_extra"] is False
    assert by_field["שטח היקוות (קמ''ר)"]["core_column"] == "drainage_area_km2"
    assert by_field["שטח היקוות (קמ''ר)"]["source_unit"] == "km2"
    assert by_field["שטח היקוות (קמ''ר)"]["in_extra"] is False
    assert by_field["תחום התנקזות של נחל ראשי"]["core_column"] is None
    assert by_field["תחום התנקזות של נחל ראשי"]["in_extra"] is True
    assert by_field["שטח משותף"]["reference_url"] == "https://data.gov.il/api/3/action/package_show?id=hydro_station"
    assert "20%" in str(by_field["שטח משותף"]["description"])
    assert "18 December 2026" in str(by_field["סטטוס תחנה נוכחי"]["description"])
    assert by_field["מספר קבוצה"]["description"] is None
    assert by_field["תאריך הקמה"]["description"] is None


def test_parse_hydro_station_rejects_duplicate_station_ids() -> None:
    from rivretrieve._internal.providers.il_iwa.generate_catalogue import parse_hydro_station

    dup = _ckan_payload(
        [
            {"זיהוי תחנה": 2105, "שם עברית": "א", "שם אנגלית": "A", "נ.צ. X (רוחב)": 210315, "נ.צ. Y (רוחב)": 772922},
            {"זיהוי תחנה": 2105, "שם עברית": "ב", "שם אנגלית": "B", "נ.צ. X (רוחב)": 210315, "נ.צ. Y (רוחב)": 772922},
        ]
    )
    with pytest.raises(FatalContractError, match="Duplicate"):
        parse_hydro_station(dup)


def test_origins_forbid_license_statement_kind() -> None:
    from rivretrieve._internal.providers.il_iwa.origins import build_acquisition_provenance

    rec = RecordingReference(
        recording_id="r1",
        repository_path="maintenance/catalogue/il_iwa/official/web/r1.body",
        source_url="https://data.gov.il/he/terms-of-use",
        retrieved_at=datetime(2026, 12, 17, 21, 15, tzinfo=UTC),
        media_type="text/plain",
        sha256="a" * 64,
    )
    with pytest.raises(ValueError, match="license"):
        build_acquisition_provenance(
            NativeTableIdentity(
                location_kind="retained",
                repository_path="maintenance/catalogue/il_iwa/official/native.parquet",
                revision="0" * 40,
                sha256="c" * 64,
                byte_size=10,
            ),
            (rec,),
            acquisitions=(
                AcquisitionRecord(
                    acquisition_id="a1",
                    method="http_request",
                    instant_type="retrieval",
                    description="Test acquisition",
                    requested_from=(rec.source_url,),
                    retrieved_at_start=rec.retrieved_at,
                    recording_ids=(rec.recording_id,),
                ),
            ),
            source_bindings=(
                FactBinding(
                    fact_group="all_facts",
                    source_id="il_iwa",
                    acquisition_id="a1",
                    facts=(
                        "source.station.hydro_station_registry",
                        "source.station.itm_coordinates",
                        "source.product.ckan_packages",
                        "source.product.series_meaning_witnesses",
                        "source.station_product.level_discharge_membership",
                        "source.station_product.hidrograph_membership",
                        "source.station_product.maxdischarge_membership",
                        "source.provider.terms",
                        "source.provider.citation",
                    ),
                ),
            ),
            statements=(
                SourceStatement(
                    kind="license",
                    recording_id="r1",
                    fact="source.provider.terms",
                    verification_status="verified_public_recording",
                    exact_text="Creative Commons Attribution",
                ),
            ),
        )
