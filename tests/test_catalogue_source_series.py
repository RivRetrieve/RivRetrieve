from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.catalogues.artifact import CorruptCatalogArtifactError, load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.source_series import InventoryCompleteness, SeriesScope, admission


def test_old_catalogue_refused_before_parquet_interpretation(tmp_path: Path):
    (tmp_path / "provider.json").write_text("{}")
    for name in ("products", "stations", "station_products"):
        (tmp_path / f"{name}.parquet").write_bytes(b"not parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="format.*rebuild"):
        load_packaged_catalogue_artifact(tmp_path)


BASE = Path("src/rivretrieve/_internal/providers")


@pytest.mark.parametrize("provider", [p.parent.parent.name for p in BASE.glob("*/catalogue/provider.json")])
def test_packaged_descriptions_are_closed_and_supported_inventory_is_not_exhaustive(provider):
    artifact = load_packaged_catalogue_artifact(BASE / provider / "catalogue")
    assert artifact.source_descriptions is not None
    if artifact.stations.is_empty():
        return
    station = artifact.stations["station_id"][0]
    series, inventory = catalogue_series(artifact, scope=SeriesScope(station_ids=(station,)))
    assert all(item.station_id == station for item in series)
    assert all(item.completeness == InventoryCompleteness.INCOMPLETE for item in inventory)
    assert len({item.series_id for item in series}) == len(series)


def test_nve_catalogue_preserves_versions_and_per_resolution_statistic():
    artifact = load_packaged_catalogue_artifact(BASE / "no_nve/catalogue")
    series, inventory = catalogue_series(
        artifact, scope=SeriesScope(station_ids=("1.46.0",), product_ids=("stage_daily_mean",))
    )
    facts = {item.identity.published_id: item.facts[0] for item in series}
    assert facts["1"].statistic.value == "mean"
    assert facts["2"].statistic.value == "instantaneous"
    assert all(admission(item).status == "supported" for item in facts.values())
    assert inventory[0].completeness == InventoryCompleteness.INCOMPLETE


def test_swiss_native_units_and_references_remain_independent():
    artifact = load_packaged_catalogue_artifact(BASE / "ch_foen/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("2018",)))
    facts = {item.product_id: item.facts[0] for item in series}
    assert facts["discharge_10min_mean"].source_unit.value == "m3/s"
    assert facts["stage_10min_mean"].source_unit.value == "m ü.M."
    assert facts["stage_10min_mean"].vertical_reference.value == "above_sea_level"
    assert facts["stage_10min_mean"].vertical_datum.value is None
    assert facts["discharge_recent"].frequency.value is None


def test_ana_daily_alternatives_both_remain_quantity_matches():
    artifact = load_packaged_catalogue_artifact(BASE / "br_ana/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("15400000",)))
    daily = [s for s in series if s.facts[0].quantity.value == "discharge" and s.facts[0].frequency.value == "P1D"]
    assert {s.variant for s in daily} == {"bruto", "consistido"}
    assert all(s.facts[0].statistic.value == "mean" for s in daily)
    assert all(s.facts[0].day_definition.value is None for s in daily)


def test_scoped_materialization_constructs_only_selected_coordinates(monkeypatch):
    import rivretrieve._internal.catalogues.source_series as materializer

    artifact = load_packaged_catalogue_artifact(BASE / "no_nve/catalogue")
    original = materializer.SourceSeries
    constructed = []

    def trace_construction(**kwargs):
        constructed.append((kwargs["station_id"], kwargs["product_id"]))
        return original(**kwargs)

    monkeypatch.setattr(materializer, "SourceSeries", trace_construction)
    selected, _ = materializer.catalogue_series(
        artifact, scope=SeriesScope(station_ids=("1.46.0",), product_ids=("stage_daily_mean",))
    )
    assert constructed == [("1.46.0", "stage_daily_mean")] * 2
    assert {series.identity.published_id for series in selected} == {"1", "2"}


@pytest.mark.parametrize(
    "provider",
    [
        "ar_ina",
        "ar_snih",
        "at_ehyd",
        "be_wal",
        "bg_nimh",
        "no_nve",
        "br_ana",
        "ch_foen",
        "ca_eccc",
        "pl_imgw",
        "uk_nrfa",
        "usgs_nwis",
        "co_ideam",
        "de_bayern",
        "de_niwis",
        "de_pegelonline",
        "de_rlp",
        "ee_est",
        "es_aca",
        "es_cedex",
        "ie_opw",
        "il_iwa",
        "is_imo",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "it_sir",
        "lv_lvgmc",
        "nl_rws",
        "se_smhi",
    ],
)
def test_catalogue_fact_identity_includes_exact_facts_and_evidence(provider):
    from rivretrieve._internal.source_series import stable_id

    artifact = load_packaged_catalogue_artifact(BASE / provider / "catalogue")
    assert artifact.source_descriptions is not None
    for description in artifact.source_descriptions.descriptions:
        for facts in description.facts:
            assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))


def test_physical_predicates_do_not_rewrite_acquired_catalogue_inventory():
    from rivretrieve._internal.source_series import PhysicalPredicate

    artifact = load_packaged_catalogue_artifact(BASE / "no_nve/catalogue")
    routing = SeriesScope(station_ids=("1.46.0",), product_ids=("stage_daily_mean",))
    _, broad = catalogue_series(artifact, scope=routing)
    _, precise = catalogue_series(
        artifact,
        scope=routing.model_copy(
            update={
                "predicates": (PhysicalPredicate(field="statistic", value="mean"),),
            }
        ),
    )
    assert precise == broad


@pytest.mark.derived("research/usgs-modern-coverage/legacy-catalogue/series_claims.parquet")
def test_modern_usgs_identities_survive_public_discovery_and_bundle_without_legacy_aliases(
    retained_evidence_root: Path,
):
    import rivretrieve as rr

    selection = rr.find(
        provider="usgs_nwis", station="02196000", quantity="discharge", frequency="P1D", statistic="mean"
    )
    restored = rr.from_bundle(rr.to_bundle(selection))
    assert restored.known_series == selection.known_series
    assert {item.identity.published_id for item in restored.series} == {
        "0df18b246e8f48ec8e6547a92070e94a",
        "4d186669708e4dc18f84d271efb953a1",
    }
    assert all(item.identity.description is None for item in restored.series)
    assert all(item.identity.namespace == "USGS.WaterData.time_series_id" for item in restored.series)
    assert restored.inventories == selection.inventories
    # Physical predicates select series without narrowing the acquired inventory.
    retained_claims = [
        claim
        for inventory in restored.inventories
        for claim in inventory.catalogue_claims
        if claim.station_id == "02196000" and claim.product_id == "discharge_daily_mean"
    ]
    assert {
        (claim.identity.namespace, claim.identity.published_id, claim.identity.description) for claim in retained_claims
    } == {("NWIS.ts_id", "126801", ""), ("NWIS.ts_id", "126805", "[(2)]")}
    legacy = pl.read_parquet(
        retained_evidence_root / "research/usgs-modern-coverage/legacy-catalogue/series_claims.parquet"
    )
    claims = legacy.filter((pl.col("station_id") == "02196000") & (pl.col("product_id") == "discharge_daily_mean"))
    assert set(claims.select("published_id", "description").iter_rows()) == {("126801", ""), ("126805", "[(2)]")}
    assert set(claims["namespace"]) == {"NWIS.ts_id"}


def test_catalogue_claim_coordinate_names_are_validated_at_artifact_boundary():
    import polars as pl

    from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components

    artifact = load_packaged_catalogue_artifact(BASE / "usgs_nwis/catalogue")
    # The loaded artifact validates the claim before the single authored corruption.
    claims = artifact.catalogue_claims.head(1).with_columns(
        pl.lit(
            [{"name": "", "value": "00060"}], dtype=pl.List(pl.Struct({"name": pl.String, "value": pl.String}))
        ).alias("native_coordinates")
    )
    with pytest.raises(CorruptCatalogArtifactError, match="coordinate names"):
        packaged_catalogue_artifact_from_components(
            artifact.provider_info,
            artifact.products,
            artifact.stations,
            artifact.station_products,
            acquisition_provenance=artifact.acquisition_provenance,
            source_descriptions=artifact.source_descriptions,
            catalogue_claims=claims,
            withheld_rows_already_applied=True,
        )


@pytest.mark.derived("research/usgs-modern-coverage/legacy-catalogue/series_claims.parquet")
def test_changed_catalogue_claims_change_snapshot_identity_at_same_check_date(retained_evidence_root: Path):
    from dataclasses import replace

    import polars as pl

    artifact = load_packaged_catalogue_artifact(BASE / "usgs_nwis/catalogue")
    # Exercise generic independent-claim inventory identity using archived source bytes,
    # not by attaching old numeric claims to modern publisher series IDs.
    artifact = replace(
        artifact,
        catalogue_claims=pl.read_parquet(
            retained_evidence_root / "research/usgs-modern-coverage/legacy-catalogue/series_claims.parquet"
        ),
    )
    scope = SeriesScope(station_ids=("02196000",), product_ids=("discharge_daily_mean",))
    _, original = catalogue_series(artifact, scope=scope)
    changed = replace(artifact, catalogue_claims=artifact.catalogue_claims.filter(pl.col("published_id") != "126805"))
    _, reduced = catalogue_series(changed, scope=scope)
    assert original[0].catalogue_check_date == reduced[0].catalogue_check_date
    assert original[0].members == reduced[0].members == ()
    assert original[0].snapshot_id != reduced[0].snapshot_id


def test_usgs_instantaneous_support_does_not_establish_sampling_frequency():
    artifact = load_packaged_catalogue_artifact(BASE / "usgs_nwis/catalogue")
    series, _ = catalogue_series(
        artifact, scope=SeriesScope(station_ids=("09380000",), product_ids=("discharge_instantaneous",))
    )
    assert len(series) == 1
    assert artifact.products.filter(pl.col("product_id") == "discharge_instantaneous")["frequency"].item() == "unknown"
    assert series[0].facts[0].frequency.value is None
    assert series[0].facts[0].frequency.state.value == "source_silent"
    assert series[0].facts[0].temporal_support.value == "instantaneous"


@pytest.mark.parametrize("series_id", [None, "", "published-series"])
@pytest.mark.parametrize("station", ["station", 'station"\\é'])
def test_materialization_preserves_generated_and_explicit_series_identity(series_id, station):
    import hashlib
    import json
    from datetime import date

    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
    from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, SourceSeries

    description = SourceDescription(
        product_id="product",
        station_id=station,
        series_id=series_id,
        identity=SourceIdentity(namespace="native", published_id="published", origin="catalogue", evidence=("source",)),
        facts=(PhysicalFacts(facts_id="facts"),),
    )
    artifact = PackagedCatalogArtifact(
        provider_info={"provider_id": "provider"},
        products=pl.DataFrame(),
        stations=pl.DataFrame(),
        station_products=pl.DataFrame(
            {
                "station_id": [station],
                "product_id": ["product"],
                "availability": ["available"],
                "last_catalogue_check": [date(2026, 1, 1)],
            }
        ),
        source_descriptions=SourceDescriptions(provider_id="provider", descriptions=(description,)),
    )
    series, inventories = catalogue_series(artifact)
    generated = hashlib.sha256(
        json.dumps(["provider", station, "native", "published"], ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    expected_id = series_id or generated
    assert series[0].series_id == expected_id
    assert SourceSeries.model_validate(series[0].model_dump()) == series[0]
    assert inventories[0].members == (expected_id,)
    expected_snapshot = hashlib.sha256(
        json.dumps(
            ["provider", station, "product", "2026-01-01", expected_id], ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    assert inventories[0].snapshot_id == expected_snapshot


def test_ee_est_packaged_series_meaning_preserves_utc_vs_daily_silence_and_gauge_zero():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "ee_est/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("SJA8821000",)))
    by_product = {item.product_id: item.facts[0] for item in series}
    assert len(by_product) == 18

    assert by_product["discharge_daily_mean"].frequency.value == "P1D"
    assert by_product["discharge_daily_mean"].statistic.value == "mean"
    assert by_product["discharge_daily_mean"].temporal_support.value == "interval"
    assert by_product["discharge_daily_mean"].time_zone.value is None
    assert by_product["discharge_daily_mean"].day_definition.value is None
    assert by_product["discharge_daily_mean"].clipping_axis is ClippingAxis.CALENDAR_DATE
    assert by_product["discharge_daily_mean"].label_time == "00:00"

    assert by_product["stage_daily_mean"].vertical_reference.value == "gauge_zero"
    assert by_product["stage_daily_mean"].vertical_datum.value is None

    assert by_product["stage_hourly_mean"].frequency.value == "PT1H"
    assert by_product["stage_hourly_mean"].source_unit.value == "cm"
    assert by_product["stage_hourly_mean"].time_zone.value == "+00:00"
    assert by_product["stage_hourly_mean"].vertical_reference.value == "gauge_zero"
    assert by_product["stage_hourly_mean"].vertical_datum.value is None
    assert by_product["stage_hourly_mean"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_product["stage_hourly_mean"].label_time is None


def test_be_wal_packaged_series_meaning_preserves_cet_interval_start_vertical_ref_and_complete_silence():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "be_wal/catalogue")

    # Station 3643 HYON publishes standard discharge and gauge-zero stage;
    # 7102 LIEGE publishes absolute stage and water temperature.
    series_3643, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("3643",)))
    by_3643 = {item.product_id: item.facts[0] for item in series_3643}
    series_7102, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("7102",)))
    by_7102 = {item.product_id: item.facts[0] for item in series_7102}

    assert by_3643["discharge_daily_mean"].frequency.value == "P1D"
    assert by_3643["discharge_daily_mean"].statistic.value == "mean"
    assert by_3643["discharge_daily_mean"].temporal_support.value == "interval"
    assert by_3643["discharge_daily_mean"].timestamp_anchor.value == "start"
    assert by_3643["discharge_daily_mean"].time_zone.value == "+01:00"
    assert by_3643["discharge_daily_mean"].day_definition.value == "+01:00"
    assert by_3643["discharge_daily_mean"].clipping_axis is ClippingAxis.CALENDAR_DATE
    assert by_3643["discharge_daily_mean"].label_time == "00:00"

    assert by_3643["stage_hourly_mean"].vertical_reference.value == "gauge_zero"
    assert by_3643["stage_hourly_mean"].vertical_datum.value is None
    assert by_3643["stage_hourly_mean"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_3643["stage_hourly_mean"].label_time is None

    assert by_7102["stage_absolute_monthly_mean"].vertical_reference.value == "above_sea_level"
    assert by_7102["stage_absolute_monthly_mean"].vertical_datum.value is None
    assert by_7102["stage_absolute_monthly_mean"].frequency.value == "P1M"
    assert by_7102["stage_absolute_monthly_mean"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_7102["stage_absolute_monthly_mean"].label_time == "00:00"

    assert by_7102["stage_absolute_complete"].frequency.value is None
    assert by_7102["stage_absolute_complete"].statistic.value is None
    assert by_7102["stage_absolute_complete"].temporal_support.value is None
    assert by_7102["stage_absolute_complete"].timestamp_anchor.value is None
    assert by_7102["stage_absolute_complete"].time_zone.value == "+01:00"
    assert by_7102["stage_absolute_complete"].vertical_reference.value == "above_sea_level"
    assert by_7102["stage_absolute_complete"].label_time is None


def test_ie_opw_packaged_series_meaning_preserves_utc_daily_instantaneous_and_mixed_od_stage():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "ie_opw/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("01041",)))
    by_product = {item.product_id: item.facts[0] for item in series}
    assert len(by_product) == 12

    assert by_product["discharge_daily_mean"].frequency.value == "P1D"
    assert by_product["discharge_daily_mean"].statistic.value == "mean"
    assert by_product["discharge_daily_mean"].temporal_support.value == "calendar_day"
    assert by_product["discharge_daily_mean"].day_definition.value == "+00:00"
    assert by_product["discharge_daily_mean"].timestamp_anchor.value == "start"
    assert by_product["discharge_daily_mean"].time_zone.value == "+00:00"
    assert by_product["discharge_daily_mean"].clipping_axis is ClippingAxis.CALENDAR_DATE
    assert by_product["discharge_daily_mean"].label_time == "00:00"
    assert by_product["discharge_daily_mean"].vertical_reference.value is None

    assert by_product["stage_daily_mean"].vertical_reference.value == "above_sea_level"
    assert by_product["stage_daily_mean"].vertical_datum.value is None

    assert by_product["stage_instantaneous"].frequency.value is None
    assert by_product["stage_instantaneous"].statistic.value == "instantaneous"
    assert by_product["stage_instantaneous"].temporal_support.value == "instantaneous"
    assert by_product["stage_instantaneous"].day_definition.value is None
    assert by_product["stage_instantaneous"].timestamp_anchor.value == "measurement_time"
    assert by_product["stage_instantaneous"].time_zone.value == "+00:00"
    assert by_product["stage_instantaneous"].vertical_reference.value == "above_sea_level"
    assert by_product["stage_instantaneous"].vertical_datum.value is None
    assert by_product["stage_instantaneous"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_product["stage_instantaneous"].label_time is None


def test_it_arpae_packaged_series_meaning_preserves_eve_rt_fidupo_and_temperature():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "it_arpae/catalogue")
    s_11255, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("11255",)))
    by_11255 = {item.product_id: item.facts[0] for item in s_11255}
    assert set(by_11255) == {"discharge_daily_mean", "discharge_daily_mean_realtime", "stage_daily_noon"}

    for pid in ("discharge_daily_mean", "discharge_daily_mean_realtime"):
        assert by_11255[pid].frequency.value == "P1D"
        assert by_11255[pid].statistic.value == "mean"
        assert by_11255[pid].temporal_support.value == "interval"
        assert by_11255[pid].timestamp_anchor.value == "end"
        assert by_11255[pid].time_zone.value == "+00:00"
        assert by_11255[pid].day_definition.value is None
        assert by_11255[pid].source_unit.value == "M**3/S"
        assert by_11255[pid].clipping_axis is ClippingAxis.CALENDAR_DATE
        assert by_11255[pid].label_time == "00:00"

    assert by_11255["stage_daily_noon"].frequency.value == "P1D"
    assert by_11255["stage_daily_noon"].statistic.value == "instantaneous"
    assert by_11255["stage_daily_noon"].temporal_support.value == "instantaneous"
    assert by_11255["stage_daily_noon"].timestamp_anchor.value == "measurement_time"
    assert by_11255["stage_daily_noon"].time_zone.value == "+00:00"
    assert by_11255["stage_daily_noon"].source_unit.value == "M"
    assert by_11255["stage_daily_noon"].vertical_reference.value == "gauge_zero"
    assert by_11255["stage_daily_noon"].vertical_datum.value is None
    assert by_11255["stage_daily_noon"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_11255["stage_daily_noon"].label_time is None

    s_3028, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("3028",)))
    by_3028 = {item.product_id: item.facts[0] for item in s_3028}
    assert set(by_3028) == {
        "discharge_subdaily_realtime",
        "stage_subdaily_telemetry",
        "water_temperature_subdaily_realtime",
    }

    assert by_3028["stage_subdaily_telemetry"].frequency.value is None
    assert by_3028["stage_subdaily_telemetry"].statistic.value == "instantaneous"
    assert by_3028["stage_subdaily_telemetry"].temporal_support.value == "instantaneous"
    assert by_3028["stage_subdaily_telemetry"].timestamp_anchor.value == "measurement_time"
    assert by_3028["stage_subdaily_telemetry"].vertical_reference.value == "gauge_zero"
    assert by_3028["stage_subdaily_telemetry"].source_unit.value == "M"

    assert by_3028["discharge_subdaily_realtime"].frequency.value is None
    assert by_3028["discharge_subdaily_realtime"].statistic.value == "instantaneous"
    assert by_3028["discharge_subdaily_realtime"].temporal_support.value == "instantaneous"
    assert by_3028["discharge_subdaily_realtime"].timestamp_anchor.value == "measurement_time"
    assert by_3028["discharge_subdaily_realtime"].source_unit.value == "M**3/S"

    wt = by_3028["water_temperature_subdaily_realtime"]
    assert wt.frequency.value is None
    assert wt.statistic.value == "instantaneous"
    assert wt.temporal_support.value == "instantaneous"
    assert wt.timestamp_anchor.value == "measurement_time"
    assert wt.source_unit.value == "K"
    assert wt.normalized_unit == "K"
    assert wt.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP


def test_ar_snih_packaged_series_meaning_preserves_utc_and_gauge_zero():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "ar_snih/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("10604",)))
    by_product = {item.product_id: item.facts[0] for item in series}
    assert "stage" in by_product and "discharge_daily_mean" in by_product and "water_temperature" in by_product
    assert by_product["stage"].vertical_reference.value == "gauge_zero"
    assert by_product["stage"].time_zone.value == "UTC"
    assert by_product["stage"].clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert by_product["discharge_daily_mean"].source_unit.value == "m3/seg"
    assert by_product["discharge_daily_mean"].normalized_unit == "m3/s"
    assert by_product["discharge_daily_mean"].frequency.value == "P1D"
    assert by_product["discharge_daily_mean"].timestamp_anchor.value is None
    assert by_product["water_temperature"].source_unit.value == "ºC"
    assert by_product["water_temperature"].normalized_unit == "degC"


def test_bg_nimh_packaged_series_meaning_preserves_sofia_instantaneous_and_gauge_zero():
    from rivretrieve._internal.source_series import ClippingAxis

    artifact = load_packaged_catalogue_artifact(BASE / "bg_nimh/catalogue")
    series, _ = catalogue_series(artifact, scope=SeriesScope(station_ids=("16850",)))
    by_product = {item.product_id: item.facts[0] for item in series}
    assert set(by_product) == {"discharge_daily_instantaneous", "stage_daily_instantaneous"}

    for product_id, facts in by_product.items():
        assert facts.frequency.value == "P1D"
        assert facts.statistic.value == "instantaneous"
        assert facts.temporal_support.value == "instantaneous"
        assert facts.day_definition.value is None
        assert facts.timestamp_anchor.value == "measurement_time"
        assert facts.time_zone.value == "Europe/Sofia"
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.label_time == "08:00"
        assert facts.vertical_datum.value is None
        if product_id == "stage_daily_instantaneous":
            assert facts.source_unit.value == "cm"
            assert facts.normalized_unit == "cm"
            assert facts.vertical_reference.value == "gauge_zero"
        else:
            assert facts.source_unit.value == "m3/s"
            assert facts.normalized_unit == "m3/s"
            assert facts.vertical_reference.value is None
