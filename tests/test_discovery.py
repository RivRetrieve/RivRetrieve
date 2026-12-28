from __future__ import annotations

from collections.abc import Callable

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.discovery import products
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.registry import UnknownProviderError, _registry
from rivretrieve._internal.results import CatalogResult

EXPECTED_PRODUCT_IDS = [
    "discharge_daily",
    "discharge_daily_max",
    "discharge_daily_mean",
    "discharge_daily_mean_09hr",
    "discharge_daily_mean_24hr",
    "discharge_daily_mean_bruto",
    "discharge_daily_mean_consistido",
    "discharge_daily_min",
    "discharge_hourly_mean",
    "discharge_instantaneous",
    "discharge_monthly_mean",
    "discharge_reported",
    "discharge_yearly_mean",
    "stage_daily",
    "stage_daily_max",
    "stage_daily_mean",
    "stage_daily_mean_bruto",
    "stage_daily_mean_consistido",
    "stage_daily_min",
    "stage_hourly",
    "stage_hourly_mean",
    "stage_instantaneous",
    "stage_monthly_mean",
    "stage_reported",
    "stage_yearly_mean",
    "water_temperature_daily",
    "water_temperature_daily_max",
    "water_temperature_daily_mean",
    "water_temperature_daily_min",
    "water_temperature_hourly_mean",
    "water_temperature_instantaneous",
    "water_temperature_monthly_mean",
    "water_temperature_reported",
    "water_temperature_yearly_mean",
]

EXPECTED_PRODUCTS_BY_PROVIDER = {
    "ar_ina": [
        "discharge_daily_mean",
        "discharge_instantaneous",
        "discharge_monthly_max",
        "discharge_monthly_mean",
        "discharge_monthly_min",
        "stage_4hourly",
        "stage_daily_mean",
        "stage_hourly",
        "stage_instantaneous",
        "stage_monthly_max",
        "stage_monthly_mean",
        "stage_monthly_min",
        "stage_weekly_mean",
    ],
    "ar_snih": [
        "discharge_annual_max_daily_mean",
        "discharge_annual_min_daily_mean",
        "discharge_daily_max_instantaneous",
        "discharge_daily_mean",
        "discharge_daily_min_instantaneous",
        "discharge_monthly_mean",
        "stage",
        "stage_telemetry_raw",
        "water_temperature",
    ],
    "at_ehyd": [
        "owf_abfl_monatsmaxima",
        "owf_abfl_monatsminima",
        "owf_abfl_tagesmittel",
        "owf_wasserst_monatsmaxima",
        "owf_wasserst_monatsminima",
        "owf_wasserst_tagesmittel",
        "owf_wassertemp_monatsmittel",
        "pegel_bgis_abfluss",
        "pegel_bgis_wasserstand",
        "pegel_longterm_abfluss",
        "pegel_longterm_wasserstand",
    ],
    "au_bom": [
        "discharge_daily_max",
        "discharge_daily_mean_09hr",
        "discharge_daily_mean_24hr",
        "discharge_daily_min",
        "discharge_hourly_mean",
        "discharge_monthly_mean",
        "discharge_yearly_mean",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_hourly_mean",
        "stage_monthly_mean",
        "stage_yearly_mean",
        "water_temperature_daily_max",
        "water_temperature_daily_mean",
        "water_temperature_daily_min",
        "water_temperature_monthly_mean",
        "water_temperature_yearly_mean",
    ],
    "ba_fhmzbih": [
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    ],
    "be_wal": [
        "discharge_complete",
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_hourly_max",
        "discharge_hourly_mean",
        "discharge_hourly_min",
        "discharge_monthly_max",
        "discharge_monthly_mean",
        "discharge_monthly_min",
        "discharge_ultrasonic_complete",
        "discharge_ultrasonic_daily_max",
        "discharge_ultrasonic_daily_mean",
        "discharge_ultrasonic_daily_min",
        "discharge_ultrasonic_hourly_max",
        "discharge_ultrasonic_hourly_mean",
        "discharge_ultrasonic_hourly_min",
        "discharge_ultrasonic_monthly_max",
        "discharge_ultrasonic_monthly_mean",
        "discharge_ultrasonic_monthly_min",
        "discharge_ultrasonic_yearly_max",
        "discharge_ultrasonic_yearly_mean",
        "discharge_ultrasonic_yearly_min",
        "discharge_yearly_max",
        "discharge_yearly_mean",
        "discharge_yearly_min",
        "stage_absolute_complete",
        "stage_absolute_daily_max",
        "stage_absolute_daily_mean",
        "stage_absolute_daily_min",
        "stage_absolute_hourly_max",
        "stage_absolute_hourly_mean",
        "stage_absolute_hourly_min",
        "stage_absolute_monthly_max",
        "stage_absolute_monthly_mean",
        "stage_absolute_monthly_min",
        "stage_absolute_yearly_max",
        "stage_absolute_yearly_mean",
        "stage_absolute_yearly_min",
        "stage_complete",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_hourly_max",
        "stage_hourly_mean",
        "stage_hourly_min",
        "stage_monthly_max",
        "stage_monthly_mean",
        "stage_monthly_min",
        "stage_yearly_max",
        "stage_yearly_mean",
        "stage_yearly_min",
        "water_temperature_complete",
        "water_temperature_daily_max",
        "water_temperature_daily_mean",
        "water_temperature_daily_min",
        "water_temperature_hourly_max",
        "water_temperature_hourly_mean",
        "water_temperature_hourly_min",
        "water_temperature_monthly_max",
        "water_temperature_monthly_mean",
        "water_temperature_monthly_min",
    ],
    "bg_nimh": [
        "discharge_daily_instantaneous",
        "stage_daily_instantaneous",
    ],
    "br_ana": [
        "discharge_daily_mean_bruto",
        "discharge_daily_mean_consistido",
        "discharge_instantaneous",
        "stage_daily_mean_bruto",
        "stage_daily_mean_consistido",
        "stage_instantaneous",
    ],
    "ca_eccc": [
        "discharge_daily_mean",
        "stage_daily_mean",
    ],
    "ch_foen": [
        f"{quantity}_{route}"
        for quantity in ("discharge", "stage", "water_temperature")
        for route in (
            "10min_mean",
            "1day_max",
            "1day_mean",
            "1day_min",
            "1hour_mean",
            "1month_max",
            "1month_mean",
            "1month_min",
            "1year_max",
            "1year_mean",
            "1year_min",
            "recent",
        )
    ],
    "cl_dga": [
        "discharge_daily",
        "discharge_monthly_mean",
    ],
    "co_ideam": [
        "caudal_h",
        "nivel_h",
        "nv_media_a",
        "nv_media_d",
        "nv_media_m",
        "nv_mn_a",
        "nv_mn_d",
        "nv_mn_m",
        "nv_mx_a",
        "nv_mx_d",
        "nv_mx_m",
        "q_media_a",
        "q_media_d",
        "q_media_m",
        "q_mn_a",
        "q_mn_d",
        "q_mn_m",
        "q_mx_a",
        "q_mx_d",
        "q_mx_m",
    ],
    "cz_chmi": [
        "discharge_daily_mean",
        "discharge_hourly_mean",
        "stage_daily_mean",
        "stage_hourly_mean",
        "water_temperature_daily_mean",
    ],
    "de_bayern": [
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_subdaily",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_subdaily",
        "temperature_daily_max",
        "temperature_daily_mean",
        "temperature_daily_min",
        "temperature_subdaily",
    ],
    "de_niwis": [
        "abfluss",
        "wasserstand",
    ],
    "de_pegelonline": [
        "Q",
        "TRM",
        "TRM_WT",
        "W",
        "WT",
    ],
    "de_rlp": [
        "P15_Q",
        "P15_W",
        "PTM_Q",
        "PTM_W",
    ],
    "dk_vanda": [
        "discharge",
        "stage",
        "temperature",
    ],
    "ee_est": [
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_hourly_max",
        "discharge_hourly_mean",
        "discharge_hourly_min",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_hourly_max",
        "stage_hourly_mean",
        "stage_hourly_min",
        "water_temperature_daily_max",
        "water_temperature_daily_mean",
        "water_temperature_daily_min",
        "water_temperature_hourly_max",
        "water_temperature_hourly_mean",
        "water_temperature_hourly_min",
    ],
    "es_aca": [
        "5min_discharge",
        "5min_stage",
        "daily_discharge",
        "daily_stage",
    ],
    "es_cedex": [
        "altura",
        "caudal",
    ],
    "fi_syke": [
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    ],
    "fr_hubeau": [
        "discharge_daily_max",
        "discharge_daily_mean",
        "stage_daily_max",
        "water_temperature_reported",
    ],
    "fr_hydroportail": ["discharge_instantaneous", "stage_instantaneous"],
    "ie_opw": [
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_instantaneous",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_instantaneous",
        "water_temperature_daily_max",
        "water_temperature_daily_mean",
        "water_temperature_daily_min",
        "water_temperature_instantaneous",
    ],
    "il_iwa": [
        "hidrograph_event_discharge",
        "hidrograph_event_stage",
        "level_discharge_daily_discharge",
        "maxdischarge_annual_peak_discharge",
        "maxdischarge_annual_peak_stage",
    ],
    "is_imo": [
        "Q_U_FULL_SITE",
        "Q_U_FULL_STATION",
        "TWATER_L",
        "W_L_BR_S",
        "W_L_LB_S",
        "W_L_LB_S1",
        "W_L_LB_S2",
        "W_L_RD",
        "W_L_SK",
        "W_L_SK2",
        "W_U_FULL_STATION",
    ],
    "it_arpae": [
        "discharge_daily_mean",
        "discharge_daily_mean_realtime",
        "discharge_subdaily_realtime",
        "stage_daily_noon",
        "stage_subdaily_telemetry",
        "water_temperature_subdaily_realtime",
    ],
    "it_bolzano": [
        "Q",
        "W",
        "WT",
    ],
    "it_piemonte": [
        "discharge_annual_max",
        "discharge_annual_mean",
        "discharge_annual_min",
        "discharge_annual_peak",
        "discharge_canal_daily_mean",
        "discharge_daily_mean",
        "discharge_monthly_max",
        "discharge_monthly_mean",
        "discharge_monthly_min",
        "discharge_natural_annual_max",
        "discharge_natural_annual_mean",
        "discharge_natural_annual_min",
        "discharge_natural_daily_mean",
        "discharge_natural_monthly_max",
        "discharge_natural_monthly_mean",
        "discharge_natural_monthly_min",
        "discharge_river_annual_max",
        "discharge_river_annual_mean",
        "discharge_river_annual_min",
        "discharge_river_monthly_max",
        "discharge_river_monthly_mean",
        "discharge_river_monthly_min",
        "stage_canal_daily",
        "stage_daily",
        "stage_hourly_realtime",
    ],
    "it_sir": [
        "discharge_daily",
        "stage_daily",
        "stage_daily_historical",
    ],
    "lt_lhmt": [
        "discharge_daily_mean",
        "stage_daily_mean",
    ],
    "lv_lvgmc": [
        "stage_hourly_mean",
        "water_temperature_hourly_mean",
    ],
    "nl_rws": [
        "discharge_m3s_gem24h",
        "discharge_m3s_nvt",
        "stage_nap_gem24h",
        "stage_nap_nvt",
        "stage_plaatslr_nvt",
        "stage_taw_nvt",
        "water_temperature_gem24h",
        "water_temperature_nvt",
    ],
    "no_nve": [
        "discharge_daily_mean",
        "discharge_hourly_mean",
        "discharge_instantaneous",
        "stage_daily_mean",
        "stage_hourly_mean",
        "stage_instantaneous",
        "water_temperature_daily_mean",
        "water_temperature_hourly_mean",
        "water_temperature_instantaneous",
    ],
    "pe_senamhi": [
        "monthly_archive_n_niv_inst_00",
        "monthly_archive_n_niv_inst_10",
        "monthly_archive_n_nivelagua",
        "monthly_archive_n_nivelmedio",
        "monthly_archive_nivel_del_rio_06h",
        "monthly_archive_nivel_del_rio_10h",
        "monthly_archive_nivel_del_rio_14h",
        "monthly_archive_nivel_del_rio_18h",
        "monthly_archive_nivel_del_rio_promedio",
        "phisis_daily_flow",
        "phisis_daily_level",
        "phisis_daily_level_above_sea_level",
        "phisis_hourly_flow",
        "phisis_hourly_level",
        "phisis_hourly_level_above_sea_level",
    ],
    "pl_imgw": [
        "discharge_daily",
        "stage_daily",
        "water_temperature_daily",
    ],
    "se_smhi": [
        "discharge_15min",
        "discharge_daily",
        "discharge_monthly",
        "water_temperature",
    ],
    "si_arso": [
        "archive_discharge_daily",
        "archive_discharge_monthly_max",
        "archive_discharge_monthly_min",
        "archive_stage_daily",
        "archive_stage_monthly_max",
        "archive_stage_monthly_min",
        "archive_temperature_daily",
        "archive_temperature_monthly_max",
        "archive_temperature_monthly_min",
        "operational_discharge_10min",
        "operational_discharge_30min",
        "operational_discharge_hourly",
        "operational_stage_10min",
        "operational_stage_30min",
        "operational_stage_hourly",
        "operational_temperature_10min",
        "operational_temperature_30min",
        "operational_temperature_hourly",
    ],
    "th_thaiwater": [
        "discharge_reported",
        "stage_reported",
    ],
    "uk_ea": [
        "discharge_15min_instantaneous",
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "stage_15min_instantaneous",
        "stage_daily_max",
        "stage_daily_min",
        "water_temperature_15min_instantaneous",
        "water_temperature_daily_max",
        "water_temperature_daily_mean",
        "water_temperature_daily_min",
    ],
    "uk_nrfa": [
        "amax-flow",
        "amax-stage",
        "gauging-flow",
        "gauging-stage",
        "gdf",
        "gmf",
        "ndf",
        "nmf",
        "pot-flow",
        "pot-stage",
    ],
    "usgs_nwis": [
        "discharge_daily_mean",
        "discharge_instantaneous",
        "stage_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_instantaneous",
    ],
}


EXPECTED_PRODUCT_IDS = sorted(
    set(EXPECTED_PRODUCT_IDS)
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["ar_ina"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["ar_snih"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["at_ehyd"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["be_wal"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["bg_nimh"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["de_bayern"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["it_bolzano"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["de_niwis"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["de_pegelonline"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["de_rlp"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["ch_foen"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["co_ideam"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["pe_senamhi"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["dk_vanda"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["ee_est"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["es_aca"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["es_cedex"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["fi_syke"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["ie_opw"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["il_iwa"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["is_imo"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["it_arpae"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["it_piemonte"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["it_sir"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["nl_rws"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["se_smhi"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["si_arso"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["uk_ea"])
    | set(EXPECTED_PRODUCTS_BY_PROVIDER["uk_nrfa"])
)


def _issue_policy_error_chain(exc: BaseException) -> list[IssuePolicyError]:
    found = []
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, IssuePolicyError):
            found.append(current)
        if current.__cause__ is not None:
            stack.append(current.__cause__)
        if current.__context__ is not None:
            stack.append(current.__context__)
    return found


def _disable_default_provider_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    _registry.clear()


def test_providers_empty_registry_returns_default_providers() -> None:
    result = rr.providers()
    assert result.get_column("provider_id").to_list() == [
        "ar_ina",
        "ar_snih",
        "at_ehyd",
        "au_bom",
        "ba_fhmzbih",
        "be_wal",
        "bg_nimh",
        "br_ana",
        "ca_eccc",
        "ch_foen",
        "cl_dga",
        "co_ideam",
        "cz_chmi",
        "de_bayern",
        "de_niwis",
        "de_pegelonline",
        "de_rlp",
        "dk_vanda",
        "ee_est",
        "es_aca",
        "es_cedex",
        "fi_syke",
        "fr_hubeau",
        "fr_hydroportail",
        "ie_opw",
        "il_iwa",
        "is_imo",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "it_sir",
        "lt_lhmt",
        "lv_lvgmc",
        "nl_rws",
        "no_nve",
        "pe_senamhi",
        "pl_imgw",
        "se_smhi",
        "si_arso",
        "th_thaiwater",
        "uk_ea",
        "uk_nrfa",
        "usgs_nwis",
    ]
    required_credentials = dict(result.select("provider_id", "required_credentials").iter_rows())
    optional_credentials = dict(result.select("provider_id", "optional_credentials").iter_rows())
    assert required_credentials["no_nve"] == ["NVE_API_KEY"]
    assert required_credentials["br_ana"] == ["ANA_IDENTIFICADOR", "ANA_SENHA"]
    assert optional_credentials["usgs_nwis"] == ["USGS_API_KEY"]


def test_south_african_station_discovery_is_not_offered() -> None:
    with pytest.raises(UnknownProviderError):
        rr.find(provider="za_dws", station="X3H001")


def test_japan_mlit_station_discovery_is_temporarily_disabled() -> None:
    with pytest.raises(UnknownProviderError):
        rr.find(provider="jp_mlit", station="305071285512040")


def test_providers_sorted_independent_of_registration_order(
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    _disable_default_provider_registration(monkeypatch)
    _registry.register("z_provider", stub_packaged_catalogue_artifact("z_provider"))
    _registry.register("a_provider", stub_packaged_catalogue_artifact("a_provider"))

    assert rr.providers().get_column("provider_id").to_list() == ["a_provider", "z_provider"]


def test_global_products_returns_sorted_deduplicated_vocabulary(
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    _disable_default_provider_registration(monkeypatch)
    _registry.register("z_provider", stub_packaged_catalogue_artifact("z_provider"))
    _registry.register("a_provider", stub_packaged_catalogue_artifact("a_provider"))

    assert products() == ["level"]


def test_global_discovery_disabled_defaults_empty_registry_distinguishes_result_kinds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _disable_default_provider_registration(monkeypatch)
    product_result = products()

    assert product_result == []
    assert type(product_result) is list


def test_products_returns_exact_global_vocabulary_and_every_provider_subset() -> None:
    assert list(EXPECTED_PRODUCTS_BY_PROVIDER) == rr.providers().get_column("provider_id").to_list()
    assert rr.products() == EXPECTED_PRODUCT_IDS
    for provider_id, expected in EXPECTED_PRODUCTS_BY_PROVIDER.items():
        actual = rr.products(provider=provider_id)
        assert actual == expected
        assert type(actual) is list
        assert actual == sorted(actual)
        assert set(actual) <= set(EXPECTED_PRODUCT_IDS)


def test_products_result_is_not_a_catalogue_or_dataframe() -> None:
    result = rr.products()
    assert type(result) is list
    assert not isinstance(result, CatalogResult)
    assert not isinstance(result, pl.DataFrame)


def test_products_unknown_provider_raises_loudly() -> None:
    with pytest.raises(UnknownProviderError) as exc_info:
        rr.products(provider="missing_provider")

    assert str(exc_info.value) == "Provider is not registered: missing_provider"
    assert exc_info.value.provider_id == "missing_provider"
    assert _issue_policy_error_chain(exc_info.value) == []
