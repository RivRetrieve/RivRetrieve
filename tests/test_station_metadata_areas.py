"""Drainage lookup : PackagedSourceMetadata × Selection → SourceAreaFrame."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _projected_column(entry: dict[str, object]) -> str:
    return str(entry["column"]) if entry["in_extra"] else str(entry["core_column"])


SOURCE_FIELDS = {
    "ar_ina": ("id", {}),
    "ar_snih": ("station_id", {"Area": "km²"}),
    "at_ehyd": ("hzbnr", {"orogr.Einzugsgebiet [km²]": "km²"}),
    "au_bom": ("station_no", {}),
    "ba_fhmzbih": ("metadata_station_no", {"metadata_CATCHMENT_SIZE": "km²"}),
    "be_wal": ("station_no", {"CATCHMENT_SIZE": "km2"}),
    "bg_nimh": ("station_id", {}),
    "br_ana": ("codigoestacao", {"Area_Drenagem": None}),
    "ca_eccc": ("STATION_NUMBER", {"DRAINAGE_AREA_GROSS": "km2", "DRAINAGE_AREA_EFFECT": "km2"}),
    "ch_foen": ("name", {}),
    "cl_dga": ("CODIGO ESTACION", {}),
    "co_ideam": ("Codigo", {}),
    "cz_chmi": ("objID", {"PLO_STA": "km²"}),
    "de_bayern": ("station_id", {"Einzugsgebiet": "km2"}),
    "de_niwis": ("station_id", {"ezgGroesse": "km²"}),
    "de_pegelonline": ("uuid", {}),
    "de_rlp": ("station_id", {}),
    "dk_vanda": ("stationId", {"catchmentAreaKm2": "km2"}),
    "ee_est": ("kkr_kood", {"area": "km2"}),
    "es_aca": ("COD_ESTACION_USR", {"Superfície de conca drenada": None}),
    "es_cedex": ("station_id", {"suprest": "km²", "suprcnc": "km²"}),
    "fi_syke": ("Paikka_Id", {}),
    "fr_hubeau": ("code_station", {"superficie_topo": None, "superficie_reelle": None}),
    "fr_hydroportail": ("bookmarkCode", {}),
    "ie_opw": ("station_no", {"CATCHMENT_SIZE": "km²"}),
    "il_iwa": ("station_id", {"שטח היקוות (קמ''ר)": "km2"}),
    "is_imo": ("station_no", {}),
    "it_arpae": ("station_id", {}),
    "it_bolzano": ("station_id", {}),
    "it_piemonte": ("station_id", {"superficie_bacino": "km2", "basin_surface": "km2"}),
    "it_sir": ("station_id", {"sup_kmq": "km2"}),
    "lt_lhmt": ("code", {}),
    "lv_lvgmc": ("STATION_ID", {}),
    "nl_rws": ("Code", {}),
    "no_nve": (
        "stationId",
        {
            "drainageBasinArea": "km2",
            "drainageBasinAreaNorway": "km2",
            "transferAreaIn": "km2",
            "transferAreaOut": "km2",
            "lakeArea": "km2",
            "regulationArea": "km2",
            "remainingArea": "km2",
            "areaReservoirs": "km2",
            "reservoirAreaIn": "km2",
            "reservoirAreaOut": "km2",
        },
    ),
    "pl_imgw": ("gauge_id", {"area": "square kilometre"}),
    "se_smhi": ("station_id", {"catchmentSize": "km2"}),
    "si_arso": ("sifra", {"ZALEDJE - F (km2)": "km2", "F (km2)": "km2"}),
    "th_thaiwater": ("station.id", {}),
    "usgs_nwis": ("station_id", {"drainage_area": "sq mi", "contributing_drainage_area": "sq mi"}),
    "uk_ea": ("notation", {"catchmentArea": "km2"}),
    "uk_nrfa": ("station_id", {"catchment-area": "km²"}),
}


def test_canadian_example_and_product_deduplication() -> None:
    gauges = rr.find(provider="ca_eccc", station="02GA010", quantity="discharge", frequency="P1D", statistic="mean")
    gauge = rr.pick(gauges, station="02GA010")
    meta = rr.metadata(gauge, extra=True)
    assert meta.height == 1
    assert meta["drainage_area_km2"].to_list() == [1035.0]
    assert meta["DRAINAGE_AREA_EFFECT"].to_list() == [None]
    fields = rr.metadata_fields(gauge).filter(pl.col("column").is_in(["DRAINAGE_AREA_EFFECT", "DRAINAGE_AREA_GROSS"]))
    assert dict(fields.select("column", "source_unit").iter_rows()) == {
        "DRAINAGE_AREA_EFFECT": "km2",
        "DRAINAGE_AREA_GROSS": "km2",
    }
    assert dict(fields.select("column", "core_column").iter_rows()) == {
        "DRAINAGE_AREA_EFFECT": None,
        "DRAINAGE_AREA_GROSS": "drainage_area_km2",
    }
    all_products = rr.find(provider="ca_eccc", station="02GA010")
    assert len(all_products.series) > 1
    assert_frame_equal(rr.metadata(all_products, extra=True), meta)


def test_all_selected_gauges_remain_visible_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.station_metadata import CORE_METADATA_SCHEMA

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Drainage lookup must not use network or credentials")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(discovery, "_resolve_credentials", forbidden)
    monkeypatch.setattr(discovery, "dotenv_values", forbidden)
    selection = rr.find()
    before = rr.as_frame(selection)
    summary = rr.metadata(selection)
    assert summary.schema == CORE_METADATA_SCHEMA
    keys = ["provider_id", "station_id"]
    assert_frame_equal(summary.select(keys).sort(keys), before.select(keys).unique().sort(keys))
    assert set(summary["provider_id"]) == set(BUILTIN_PROVIDER_IDS)
    assert_frame_equal(rr.as_frame(selection), before)
    overlapping = before.select(keys).unique().group_by("station_id").len().filter(pl.col("len") > 1)
    assert overlapping.height > 0
    by_provider = rr.metadata_by_provider(selection)
    assert set(by_provider) == set(BUILTIN_PROVIDER_IDS)
    assert sum(frame.height for frame in by_provider.values()) == summary.height
    all_fields = rr.metadata_fields()
    for provider in ("ar_ina", "cl_dga", "co_ideam", "lt_lhmt", "pe_senamhi", "th_thaiwater"):
        absent = summary.filter(pl.col("provider_id") == provider)
        assert absent["drainage_area_km2"].null_count() == absent.height
        prov_fields = all_fields.filter(pl.col("provider_id") == provider)
        assert "drainage_area_km2" not in prov_fields["core_column"].drop_nulls().to_list()
    nve_extra_areas = all_fields.filter(
        (pl.col("provider_id") == "no_nve") & pl.col("source_field").is_in(["lakeArea", "regulationArea"])
    )
    assert nve_extra_areas.height == 2
    assert nve_extra_areas["core_column"].is_null().all()
    assert "annualRunoff" not in all_fields["source_field"]
    assert "heightHypso50" not in all_fields["source_field"]

    syke_fields = all_fields.filter(pl.col("provider_id") == "fi_syke")
    assert "water_body_name" not in syke_fields["core_column"].drop_nulls().to_list()
    assert {"VesalNimi", "PaaVesalNimi", "JarviNimi", "Tila_Id"} <= set(syke_fields["source_field"])
    assert "Omschrijving" in set(all_fields.filter(pl.col("provider_id") == "nl_rws")["source_field"])
    assert {"stationOwnerName", "operatorName", "stationUid"} <= set(
        all_fields.filter(pl.col("provider_id") == "dk_vanda")["source_field"]
    )
    assert {"benchmark", "nhmp", "hydrometric-area", "opened"} <= set(
        all_fields.filter(pl.col("provider_id") == "uk_nrfa")["source_field"]
    )
    assert "station_id" not in set(all_fields.filter(pl.col("provider_id") == "ie_opw")["source_field"])


@pytest.mark.parametrize(
    "provider",
    [
        pytest.param(
            provider,
            marks=pytest.mark.derived(
                "maintenance/catalogue/ar_ina/official"
                if provider == "ar_ina"
                else "maintenance/catalogue/ar_snih/official/native.parquet"
                if provider == "ar_snih"
                else "maintenance/catalogue/at_ehyd/official"
                if provider == "at_ehyd"
                else "maintenance/catalogue/au_bom/official"
                if provider == "au_bom"
                else "maintenance/catalogue/be_wal/official"
                if provider == "be_wal"
                else "maintenance/catalogue/bg_nimh/official"
                if provider == "bg_nimh"
                else "maintenance/catalogue/usgs_nwis"
                if provider == "usgs_nwis"
                else "maintenance/catalogue/cl_dga/official/native.parquet"
                if provider == "cl_dga"
                else "maintenance/catalogue/co_ideam/official/native.parquet"
                if provider == "co_ideam"
                else "maintenance/catalogue/de_bayern/official"
                if provider == "de_bayern"
                else "maintenance/catalogue/de_niwis/official/native.parquet"
                if provider == "de_niwis"
                else "maintenance/catalogue/de_pegelonline/official/native.parquet"
                if provider == "de_pegelonline"
                else "maintenance/catalogue/de_rlp/official/native.parquet"
                if provider == "de_rlp"
                else "maintenance/catalogue/dk_vanda/official"
                if provider == "dk_vanda"
                else "maintenance/catalogue/ee_est/official"
                if provider == "ee_est"
                else "maintenance/catalogue/es_aca/official"
                if provider == "es_aca"
                else "maintenance/catalogue/es_cedex/official/native.parquet"
                if provider == "es_cedex"
                else "maintenance/catalogue/fi_syke/official"
                if provider == "fi_syke"
                else "maintenance/catalogue/ie_opw/official"
                if provider == "ie_opw"
                else "maintenance/catalogue/il_iwa/official/native.parquet"
                if provider == "il_iwa"
                else "maintenance/catalogue/is_imo/official"
                if provider == "is_imo"
                else "maintenance/catalogue/it_arpae/official"
                if provider == "it_arpae"
                else "maintenance/catalogue/it_bolzano/official"
                if provider == "it_bolzano"
                else "maintenance/catalogue/it_piemonte/official"
                if provider == "it_piemonte"
                else "maintenance/catalogue/it_sir/official/native.parquet"
                if provider == "it_sir"
                else "maintenance/catalogue/lv_lvgmc/official/native.parquet"
                if provider == "lv_lvgmc"
                else "maintenance/catalogue/nl_rws/official"
                if provider == "nl_rws"
                else "maintenance/catalogue/se_smhi/official/native.parquet"
                if provider == "se_smhi"
                else "maintenance/catalogue/si_arso/official/native.parquet"
                if provider == "si_arso"
                else "maintenance/catalogue/uk_ea/official/native.parquet"
                if provider == "uk_ea"
                else f"src/rivretrieve/_internal/providers/{provider}/catalogue/native.parquet"
            ),
        )
        for provider in BUILTIN_PROVIDER_IDS
    ],
)
def test_projection_preserves_every_native_scalar(provider: str, retained_evidence_root: Path) -> None:
    repository = Path(__file__).parents[1]
    catalogue = repository / "src/rivretrieve/_internal/providers" / provider / "catalogue"
    native_path = (
        retained_evidence_root / "maintenance/catalogue/at_ehyd/official/native.parquet"
        if provider == "at_ehyd"
        else retained_evidence_root / "maintenance/catalogue/au_bom/official/native.parquet"
        if provider == "au_bom"
        else retained_evidence_root / "maintenance/catalogue/be_wal/official/native.parquet"
        if provider == "be_wal"
        else retained_evidence_root / "maintenance/catalogue/bg_nimh/official/native.parquet"
        if provider == "bg_nimh"
        else retained_evidence_root / "maintenance/catalogue/usgs_nwis/modern-native.parquet"
        if provider == "usgs_nwis"
        else retained_evidence_root / "maintenance/catalogue/ar_ina/official/native.parquet"
        if provider == "ar_ina"
        else retained_evidence_root / "maintenance/catalogue/ar_snih/official/native.parquet"
        if provider == "ar_snih"
        else retained_evidence_root / "maintenance/catalogue/cl_dga/official/native.parquet"
        if provider == "cl_dga"
        else retained_evidence_root / "maintenance/catalogue/co_ideam/official/native.parquet"
        if provider == "co_ideam"
        else retained_evidence_root / "maintenance/catalogue/de_bayern/official/native.parquet"
        if provider == "de_bayern"
        else retained_evidence_root / "maintenance/catalogue/de_niwis/official/native.parquet"
        if provider == "de_niwis"
        else retained_evidence_root / "maintenance/catalogue/de_pegelonline/official/native.parquet"
        if provider == "de_pegelonline"
        else retained_evidence_root / "maintenance/catalogue/de_rlp/official/native.parquet"
        if provider == "de_rlp"
        else retained_evidence_root / "maintenance/catalogue/dk_vanda/official/native.parquet"
        if provider == "dk_vanda"
        else retained_evidence_root / "maintenance/catalogue/ee_est/official/native.parquet"
        if provider == "ee_est"
        else retained_evidence_root / "maintenance/catalogue/es_aca/official/native.parquet"
        if provider == "es_aca"
        else retained_evidence_root / "maintenance/catalogue/es_cedex/official/native.parquet"
        if provider == "es_cedex"
        else retained_evidence_root / "maintenance/catalogue/fi_syke/official/native.parquet"
        if provider == "fi_syke"
        else retained_evidence_root / "maintenance/catalogue/ie_opw/official/native.parquet"
        if provider == "ie_opw"
        else retained_evidence_root / "maintenance/catalogue/il_iwa/official/native.parquet"
        if provider == "il_iwa"
        else retained_evidence_root / "maintenance/catalogue/is_imo/official/native.parquet"
        if provider == "is_imo"
        else retained_evidence_root / "maintenance/catalogue/it_arpae/official/native.parquet"
        if provider == "it_arpae"
        else retained_evidence_root / "maintenance/catalogue/it_bolzano/official/native.parquet"
        if provider == "it_bolzano"
        else retained_evidence_root / "maintenance/catalogue/it_piemonte/official/native.parquet"
        if provider == "it_piemonte"
        else retained_evidence_root / "maintenance/catalogue/it_sir/official/native.parquet"
        if provider == "it_sir"
        else retained_evidence_root / "maintenance/catalogue/lv_lvgmc/official/native.parquet"
        if provider == "lv_lvgmc"
        else retained_evidence_root / "maintenance/catalogue/nl_rws/official/native.parquet"
        if provider == "nl_rws"
        else retained_evidence_root / "maintenance/catalogue/se_smhi/official/native.parquet"
        if provider == "se_smhi"
        else retained_evidence_root / "maintenance/catalogue/si_arso/official/native.parquet"
        if provider == "si_arso"
        else retained_evidence_root / "maintenance/catalogue/uk_ea/official/native.parquet"
        if provider == "uk_ea"
        else retained_evidence_root / "src/rivretrieve/_internal/providers" / provider / "catalogue/native.parquet"
    )
    native = pl.read_parquet(native_path)
    stations = pl.read_parquet(catalogue / "stations.parquet").select("station_id")
    projection = pl.read_parquet(catalogue / "station_metadata.parquet").sort("station_id")
    catalog = json.loads((catalogue / "metadata_fields.json").read_bytes())
    by_source = {entry["source_field"]: entry for entry in catalog}
    identity, fields = SOURCE_FIELDS[provider]
    assert_frame_equal(projection.select("station_id"), stations.sort("station_id"))
    supplementary = {"ch_foen": {"Catchment size"}, "fr_hubeau": {"surface_bv"}}.get(provider, set())
    expected_area_fields = set(fields) | supplementary
    core_area_fields = {entry["source_field"] for entry in catalog if entry["core_column"] == "drainage_area_km2"}
    assert expected_area_fields <= set(by_source)
    assert core_area_fields <= expected_area_fields
    if provider == "ch_foen":
        direct = by_source["Catchment size"]
        assert direct["dtype"] == "String"
        assert direct["source_unit"] == "km2"
        assert direct["source_scope"] == "station_page"
        assert projection["Catchment size"].null_count() < projection.height
        return
    elif provider == "fr_hubeau":
        for field in fields:
            assert by_source[field]["source_scope"] == "temperature/station"
            assert by_source[field]["dtype"] == str(native.schema[field])
            assert by_source[field]["source_unit"] == fields[field]
        site = by_source["surface_bv"]
        assert site["source_scope"] == "hydrometrie/referentiel/sites"
        assert site["dtype"] == "Float64"
        assert site["source_unit"] == "km²"
        temp_native = (
            native.filter(pl.col("source_endpoint") == "temperature/station")
            .join(stations, left_on=identity, right_on="station_id", how="semi")
            .sort(identity)
        )
        temp_proj = projection.filter(pl.col("source_scopes").list.contains("temperature/station")).sort("station_id")
        non_temp_proj = projection.filter(~pl.col("source_scopes").list.contains("temperature/station"))
        for field in fields:
            col = _projected_column(by_source[field])
            assert non_temp_proj[col].null_count() == non_temp_proj.height
            assert_frame_equal(
                temp_proj.select(pl.col("station_id").alias(identity), pl.col(col).alias(field)),
                temp_native.select(identity, field),
            )
        return
    elif provider == "at_ehyd":
        telemetry_only = native.filter(~pl.col("in_owf"))["hzbnr"]
        absent = projection.filter(pl.col("station_id").is_in(telemetry_only.implode()))
        assert absent.height == 7
        assert absent.filter(pl.col("source_scopes").list.contains("owf_stammdaten")).is_empty()
        for field in fields:
            assert absent[_projected_column(by_source[field])].null_count() == 7
            assert by_source[field]["source_scope"] == "owf_stammdaten"
        native = native.filter(pl.col("in_owf"))
        projection = projection.filter(pl.col("source_scopes").list.contains("owf_stammdaten")).sort("station_id")
    elif provider == "de_bayern":
        wt_only = native.filter(pl.col("stammdaten_source") == "wt")["station_id"]
        absent = projection.filter(pl.col("station_id").is_in(wt_only.implode()))
        assert absent.height == 25
        assert absent.filter(pl.col("source_scopes").list.contains("gkd_stammdaten_hydrometric")).is_empty()
        for field in fields:
            assert absent[_projected_column(by_source[field])].null_count() == 25
            assert by_source[field]["source_scope"] == "gkd_stammdaten_hydrometric"
        native = native.filter(pl.col("stammdaten_source") != "wt")
        projection = projection.filter(pl.col("source_scopes").list.contains("gkd_stammdaten_hydrometric")).sort(
            "station_id"
        )
    elif provider == "si_arso":
        native_scoped = native.join(stations, left_on=identity, right_on="station_id", how="semi").sort(identity)
        no_meta = native_scoped.filter(~pl.col("in_spisek") & ~pl.col("in_q_stats"))[identity]
        absent = projection.filter(pl.col("station_id").is_in(no_meta.implode()))
        assert absent.height == 1
        assert absent["drainage_area_km2"].null_count() == 1
        for scope, field, mask in (
            ("spisek_vodomernih_postaj", "ZALEDJE - F (km2)", pl.col("in_spisek")),
            ("q_obdobne_stat", "F (km2)", ~pl.col("in_spisek") & pl.col("in_q_stats")),
        ):
            entry = by_source[field]
            assert entry["source_scope"] == scope
            assert entry["dtype"] == str(native.schema[field])
            assert entry["source_unit"] == fields[field]
            col = _projected_column(entry)
            subset = native_scoped.filter(mask).sort(identity)
            rows = projection.filter(pl.col("station_id").is_in(subset[identity].implode())).sort("station_id")
            assert_frame_equal(
                rows.select(pl.col("station_id").alias(identity), pl.col(col).alias(field)),
                subset.select(identity, field),
            )
        return
    native = native.join(stations, left_on=identity, right_on="station_id", how="semi").sort(identity)
    for field, unit in fields.items():
        entry = by_source[field]
        assert entry["dtype"] == str(native.schema[field])
        assert entry["source_unit"] == unit
        col = _projected_column(entry)
        assert_frame_equal(
            projection.select(pl.col("station_id").alias(identity), pl.col(col).alias(field)),
            native.select(identity, field),
        )


def test_poland_area_unit_is_aligned_and_supported_by_the_retained_workbook(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests._provenance import legacy_document

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Poland metadata must work without network or credentials")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(discovery, "_resolve_credentials", forbidden)
    monkeypatch.setattr(discovery, "dotenv_values", forbidden)
    selection = rr.find(provider="pl_imgw")
    summary = rr.metadata(selection).sort("station_id")
    assert summary.height == 1301
    assert summary["drainage_area_km2"].null_count() < 1301
    area_field = rr.metadata_fields("pl_imgw").filter(pl.col("column") == "area").row(0, named=True)
    assert area_field["core_column"] == "drainage_area_km2"
    assert area_field["dtype"] == "Float64"
    assert area_field["source_unit"] == "square kilometre"
    assert area_field["in_extra"] is False
    catalogue = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/pl_imgw/catalogue"
    provenance = legacy_document(catalogue / "provenance.json")
    unit_fact = "source.grdc.catchment_area_unit"
    projection = next(binding for binding in provenance["fact_bindings"] if "metadata.area" in binding["facts"])
    assert {"source_id": "sr.pl.grdc", "fact": unit_fact} in projection["transformation"]["external_inputs"]
    adopted = [item for item in provenance["build_inputs"]["inputs"] if unit_fact in item["facts"]]
    assert len(adopted) == 1
    assert adopted[0]["usage"] == "reviewed_support"
    assert adopted[0]["reference"]["sha256"] == "dfab6ea7de80fb1570f4a8dded8743ed7c7dcb4eb67fe75e2c0e02e9b964b7bf"
    assert adopted[0]["reference"]["byte_size"] == 116301


def test_formatted_string_is_not_parsed() -> None:
    result = rr.metadata(rr.find(provider="ba_fhmzbih", station="4510"), extra=True)
    assert result["metadata_CATCHMENT_SIZE"].item() == "633.00 km²"
    assert result["drainage_area_km2"].item() == 633.0
    area_field = (
        rr.metadata_fields("ba_fhmzbih").filter(pl.col("column") == "metadata_CATCHMENT_SIZE").row(0, named=True)
    )
    assert area_field["dtype"] == "String"
    assert area_field["source_unit"] == "km²"


def test_blank_area_strings_are_values() -> None:
    bosnia = rr.metadata(rr.find(provider="ba_fhmzbih"), extra=True)
    blanks = bosnia.filter(pl.col("metadata_CATCHMENT_SIZE") == "")
    assert blanks.height == 10
    assert blanks["drainage_area_km2"].null_count() == 10


def test_station_metadata_is_independent_of_retained_map_coordinates() -> None:
    from dataclasses import replace

    selected = rr.find(provider="ca_eccc", station="02GA010", quantity="discharge", frequency="P1D", statistic="mean")
    expected = rr.metadata(selected, extra=True)
    assert expected["drainage_area_km2"].to_list() == [1035.0]
    summary = rr.metadata(selected)
    without_coordinates = replace(selected, locations=())
    assert_frame_equal(rr.metadata(without_coordinates, extra=True), expected)
    assert_frame_equal(rr.metadata(without_coordinates), summary)


def test_catalogue_only_station_metadata_without_numeric_admission(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.ch_foen.declaration import declaration as swiss_declaration
    from rivretrieve._internal.providers.uk_nrfa.declaration import declaration
    from rivretrieve._internal.registry import ProviderRegistry
    from rivretrieve._internal.source_series import EvidenceFact, PhysicalFacts, admission, stable_id
    from rivretrieve._internal.station_metadata import CORE_METADATA_SCHEMA

    artifact = load_packaged_catalogue_artifact(declaration.catalogue)
    assert artifact.source_descriptions is not None
    descriptions = []
    for description in artifact.source_descriptions.descriptions:
        facts = []
        for original in description.facts:
            unknown_unit = PhysicalFacts.model_validate(
                original.model_dump() | {"source_unit": EvidenceFact(), "normalized_unit": None}
            )
            unknown_unit = unknown_unit.model_copy(
                update={"facts_id": stable_id(unknown_unit.model_dump_json(exclude={"facts_id"}))}
            )
            assert admission(unknown_unit).status == "unsupported"
            facts.append(unknown_unit)
        descriptions.append(description.model_copy(update={"facts": tuple(facts)}))
    unsupported = replace(
        artifact,
        source_descriptions=artifact.source_descriptions.model_copy(update={"descriptions": tuple(descriptions)}),
    )
    registry = ProviderRegistry()
    registry.register("uk_nrfa", unsupported)
    registry.register("ch_foen", load_packaged_catalogue_artifact(swiss_declaration.catalogue))
    monkeypatch.setattr(discovery, "_registry", registry)
    monkeypatch.setattr(discovery, "_ensure_default_providers_registered", lambda: None)
    selected = rr.find(provider="uk_nrfa", station="10001")
    assert not selected.series
    assert len(selected.locations) == 1
    expected = rr.metadata(selected)
    assert expected["drainage_area_km2"].null_count() == 0
    without_geometry = replace(selected, locations=())
    assert_frame_equal(rr.metadata(without_geometry), expected)
    assert_frame_equal(rr.metadata(rr.pick(selected, quantity="discharge")), expected)
    for narrowed in (
        rr.pick(selected, quantity="temperature"),
        rr.pick(selected, variant="unestablished", on_issue="ignore"),
        rr.pick(selected, series_id=[], on_issue="ignore"),
        rr.pick(selected, provider="ch_foen"),
    ):
        assert_frame_equal(rr.metadata(narrowed), pl.DataFrame(schema=CORE_METADATA_SCHEMA))


@pytest.mark.derived("src/rivretrieve/_internal/providers/fr_hubeau/catalogue/native.parquet")
@pytest.mark.governing(
    "maintenance/catalogue/station_metadata/sources/fr_hubeau/sites/documents.json",
    "maintenance/catalogue/station_metadata/sources/fr_hubeau/sites/lineage.json",
    full_verification=("fr_hubeau",),
)
def test_france_site_area_values_match_original_responses_and_native_site_links(
    retained_evidence_root: Path, catalogue_input_receipt
) -> None:
    # This expectation reads original scalar values independently of the production
    # parser/projector. Request and byte integrity are certified before this check.
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    consumer_root = "maintenance/catalogue/station_metadata/sources/fr_hubeau/sites"
    selected = tuple(
        item for item in catalogue_input_receipt.inputs if item.consumer_path.startswith(consumer_root + "/")
    )
    assert selected
    verify_retained_input_files(
        catalogue_input_receipt.model_copy(update={"inputs": selected, "declaration_inputs": (), "support_inputs": ()}),
        retained_evidence_root,
    )
    source_root = retained_evidence_root / consumer_root
    documents = json.loads((source_root / "documents.json").read_bytes())
    values = [
        {"code_site": row["code_site"], "surface_bv": row["surface_bv"]}
        for document in documents
        for row in json.loads((source_root / document["id"] / "body").read_bytes())["data"]
    ]
    sites = pl.DataFrame(values, schema={"code_site": pl.String, "surface_bv": pl.Float64})
    assert sites["code_site"].n_unique() == sites.height
    native = pl.read_parquet(
        retained_evidence_root / "src/rivretrieve/_internal/providers/fr_hubeau/catalogue/native.parquet"
    )
    catalogue = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/fr_hubeau/catalogue"
    canonical = pl.read_parquet(catalogue / "stations.parquet").select("station_id")
    associations = (
        native.filter(pl.col("source_endpoint") == "hydrometrie/referentiel/stations")
        .select(pl.col("code_station").alias("station_id"), "code_site")
        .join(canonical, on="station_id", how="semi")
    )
    expected = (
        associations.join(sites, on="code_site", how="inner", validate="m:1")
        .select("station_id", "surface_bv")
        .sort("station_id")
    )
    source = pl.read_parquet(catalogue / "station_metadata.parquet").sort("station_id")
    catalog = json.loads((catalogue / "metadata_fields.json").read_bytes())
    site_entry = next(entry for entry in catalog if entry["source_field"] == "surface_bv")
    assert site_entry["source_scope"] == "hydrometrie/referentiel/sites"
    assert site_entry["dtype"] == "Float64"
    assert site_entry["source_unit"] == "km²"
    col = _projected_column(site_entry)
    actual = source.filter(pl.col("source_scopes").list.contains("hydrometrie/referentiel/sites")).sort("station_id")
    assert_frame_equal(actual.select("station_id", pl.col(col).alias("surface_bv")), expected)
    missing = associations.join(sites.select("code_site"), on="code_site", how="anti")["station_id"]
    assert source.filter(
        pl.col("station_id").is_in(missing.implode())
        & pl.col("source_scopes").list.contains("hydrometrie/referentiel/sites")
    ).is_empty()


@pytest.mark.parametrize("fault", [None, "hydrometry_padding", "wrong_scope", "changed_scalar", "null_as_zero"])
def test_native_area_expectation_respects_france_endpoint_exposure(monkeypatch, tmp_path, fault):
    native = pl.DataFrame(
        {
            "code_station": ["H", "T"],
            "source_endpoint": ["hydrometrie/referentiel/stations", "temperature/station"],
            "superficie_topo": [None, 1.25],
            "superficie_reelle": [None, None],
        },
        schema={
            "code_station": pl.String,
            "source_endpoint": pl.String,
            "superficie_topo": pl.Float64,
            "superficie_reelle": pl.Float64,
        },
    )
    h_topo = 1.25 if fault == "hydrometry_padding" else None
    t_topo = 1.5 if fault == "changed_scalar" else 1.25
    t_reelle = 0.0 if fault == "null_as_zero" else None
    projection = pl.DataFrame(
        {
            "provider_id": ["fr_hubeau", "fr_hubeau"],
            "station_id": ["H", "T"],
            "station_name": [None, None],
            "water_body_name": [None, None],
            "drainage_area_km2": [2.5, None],
            "elevation_m": [None, None],
            "elevation_datum": [None, None],
            "superficie_topo": [h_topo, t_topo],
            "superficie_reelle": [None, t_reelle],
            "source_scopes": [
                ["hydrometrie/referentiel/sites", "hydrometrie/referentiel/stations"],
                ["temperature/station"],
            ],
        },
        schema={
            "provider_id": pl.String,
            "station_id": pl.String,
            "station_name": pl.String,
            "water_body_name": pl.String,
            "drainage_area_km2": pl.Float64,
            "elevation_m": pl.Float64,
            "elevation_datum": pl.String,
            "superficie_topo": pl.Float64,
            "superficie_reelle": pl.Float64,
            "source_scopes": pl.List(pl.String),
        },
    )
    catalog = [
        {
            "provider_id": "fr_hubeau",
            "column": "surface_bv",
            "source_field": "surface_bv",
            "core_column": "drainage_area_km2",
            "in_extra": False,
            "dtype": "Float64",
            "source_unit": "km²",
            "datum": None,
            "datum_column": None,
            "source_scope": "hydrometrie/referentiel/sites",
            "support_fact": "metadata.hydrometrie/referentiel/sites.surface_bv",
            "datum_support_fact": None,
            "description": None,
            "reference_url": None,
        },
        {
            "provider_id": "fr_hubeau",
            "column": "superficie_topo",
            "source_field": "superficie_topo",
            "core_column": None,
            "in_extra": True,
            "dtype": "Float64",
            "source_unit": None,
            "datum": None,
            "datum_column": None,
            "source_scope": "hydrometrie/referentiel/stations" if fault == "wrong_scope" else "temperature/station",
            "support_fact": "metadata.temperature/station.superficie_topo",
            "datum_support_fact": None,
            "description": None,
            "reference_url": None,
        },
        {
            "provider_id": "fr_hubeau",
            "column": "superficie_reelle",
            "source_field": "superficie_reelle",
            "core_column": None,
            "in_extra": True,
            "dtype": "Float64",
            "source_unit": None,
            "datum": None,
            "datum_column": None,
            "source_scope": "temperature/station",
            "support_fact": "metadata.temperature/station.superficie_reelle",
            "datum_support_fact": None,
            "description": None,
            "reference_url": None,
        },
    ]
    tables = {
        "native.parquet": native,
        "stations.parquet": pl.DataFrame({"station_id": ["H", "T"]}),
        "station_metadata.parquet": projection,
    }
    monkeypatch.setattr(pl, "read_parquet", lambda path: tables[Path(path).name].clone())
    orig_read_bytes = Path.read_bytes

    def fake_read_bytes(self):
        if self.name == "metadata_fields.json":
            return json.dumps(catalog).encode("utf-8")
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", fake_read_bytes)
    if fault is None:
        test_projection_preserves_every_native_scalar("fr_hubeau", tmp_path)
    else:
        with pytest.raises(AssertionError):
            test_projection_preserves_every_native_scalar("fr_hubeau", tmp_path)
