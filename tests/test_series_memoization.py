from __future__ import annotations

from rivretrieve._internal.provider_series import SeriesMapping
from rivretrieve._internal.source_series import SourceUnitCodeDefinition


def test_series_mapping_memoizes_physical_facts_and_identity_preserving_hash_and_equality() -> None:
    unit_def = SourceUnitCodeDefinition(
        provider_id="test_provider",
        namespace="test_ns",
        code="Q_CODE",
        unit="m3/s",
        evidence=("unit codebook",),
    )
    first = SeriesMapping(
        namespace="test_ns",
        published_id="Q",
        quantity="discharge",
        source_unit="Q_CODE",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        source_unit_definition=unit_def,
        evidence=("mapping evidence",),
        identity_evidence=("identity evidence",),
    )
    equal_copy = SeriesMapping(
        namespace="test_ns",
        published_id="Q",
        quantity="discharge",
        source_unit="Q_CODE",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        source_unit_definition=unit_def,
        evidence=("mapping evidence",),
        identity_evidence=("identity evidence",),
    )

    assert first == equal_copy
    assert hash(first) == hash(equal_copy)

    facts_a = first.physical_facts()
    facts_b = first.physical_facts()
    facts_c = equal_copy.physical_facts()
    assert facts_a is facts_b
    assert facts_a is facts_c

    id_a = first.identity()
    id_b = first.identity()
    id_c = equal_copy.identity()
    assert id_a is id_b
    assert id_a is id_c


def test_nl_rws_parse_resolves_each_series_once(monkeypatch) -> None:
    import json
    from datetime import UTC, datetime
    from types import MappingProxyType

    from rivretrieve._internal.engine import (
        Payload,
        SourceCallOrigin,
        SourceCoordinates,
        UnknownOriginFact,
        UnknownOriginReason,
        WindowEndpoint,
        _make_fetch_window,
    )
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.providers.nl_rws import config as nl_config
    from rivretrieve._internal.providers.nl_rws import parse as nl_parse

    calls = 0
    real_resolve = nl_parse.resolve_response_series

    def counting_resolve(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_resolve(*args, **kwargs)

    monkeypatch.setattr(nl_parse, "resolve_response_series", counting_resolve)

    body = json.dumps(
        {
            "Succesvol": True,
            "WaarnemingenLijst": [
                {
                    "AquoMetadata": {
                        "Compartiment": {"Code": "OW"},
                        "ProcesType": "meting",
                        "Groepering": {"Code": ""},
                        "Grootheid": {"Code": "Q"},
                        "Eenheid": {"Code": "m3/s"},
                        "Hoedanigheid": {"Code": "NVT"},
                        "WaardeBewerkingsMethode": {"Code": "NVT"},
                        "WaardeBepalingsMethode": {"Code": "other:F007"},
                    },
                    "MetingenLijst": [
                        {
                            "Tijdstip": "2024-01-01T00:00:00.000+01:00",
                            "Meetwaarde": {"Waarde_Numeriek": 12.5},
                            "WaarnemingMetadata": {
                                "StatuswaardeLijst": ["Ongecontroleerd"],
                                "KwaliteitswaardecodeLijst": ["00"],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode("utf-8")

    payload = Payload(
        source_coordinates=SourceCoordinates("LOBH"),
        station_products=(("LOBH", ProductId("discharge_m3s_nvt")),),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2, 0, 0)),
        ),
        content=body,
        origin=SourceCallOrigin(
            url="https://ddapi20-waterwebservices.rijkswaterstaat.nl/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen",
            request_parameters=MappingProxyType({}),
            status_code=200,
            content_type="application/json",
            source_path="/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen",
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            retrieved_at=datetime(2024, 1, 2, 0, 0, tzinfo=UTC),
        ),
        prerequisite_calls=(),
    )

    parsed = nl_parse.parse(payload, nl_config.config())
    assert len(parsed.series) == 1
    assert calls == 1


def test_provider_static_series_constructors_are_memoized_without_shared_mutable_state() -> None:
    from rivretrieve._internal.providers.ar_ina import series as ar_ina_series
    from rivretrieve._internal.providers.ar_snih import series as ar_snih_series
    from rivretrieve._internal.providers.at_ehyd import series as at_ehyd_series
    from rivretrieve._internal.providers.au_bom import series as au_bom_series
    from rivretrieve._internal.providers.bg_nimh import series as bg_nimh_series
    from rivretrieve._internal.providers.br_ana import config as br_ana_config
    from rivretrieve._internal.providers.br_ana import series as br_ana_series
    from rivretrieve._internal.providers.ch_foen import official_series as ch_foen_series
    from rivretrieve._internal.providers.co_ideam import series as co_ideam_series
    from rivretrieve._internal.providers.de_berlin import series as de_berlin_series
    from rivretrieve._internal.providers.de_bw import series as de_bw_series
    from rivretrieve._internal.providers.de_nrw import series as de_nrw_series
    from rivretrieve._internal.providers.de_pegelonline import series as de_pegelonline_series
    from rivretrieve._internal.providers.de_rlp import series as de_rlp_series
    from rivretrieve._internal.providers.de_sh import series as de_sh_series
    from rivretrieve._internal.providers.dk_vanda import series as dk_vanda_series
    from rivretrieve._internal.providers.es_aca import series as es_aca_series
    from rivretrieve._internal.providers.es_cedex import series as es_cedex_series
    from rivretrieve._internal.providers.it_arpae import series as it_arpae_series
    from rivretrieve._internal.providers.it_bolzano import series as it_bolzano_series
    from rivretrieve._internal.providers.it_lombardia import series as it_lombardia_series
    from rivretrieve._internal.providers.it_piemonte import series as it_piemonte_series
    from rivretrieve._internal.providers.it_sir import series as it_sir_series
    from rivretrieve._internal.providers.it_umbria import series as it_umbria_series
    from rivretrieve._internal.providers.lv_lvgmc import series as lv_lvgmc_series
    from rivretrieve._internal.providers.nl_rws import series as nl_rws_series
    from rivretrieve._internal.providers.no_nve import series as no_nve_series
    from rivretrieve._internal.providers.si_arso import series as si_arso_series
    from rivretrieve._internal.providers.za_iucma import series as za_iucma_series

    ar_pid = next(iter(ar_ina_series.SPECS_BY_PRODUCT_ID))
    assert ar_ina_series.product_physical_facts(ar_pid) is ar_ina_series.product_physical_facts(ar_pid)

    at_var = next(iter(at_ehyd_series._OWF_ROUTE_SPECS))
    assert at_ehyd_series.route_product_facts("owf", at_var, "m³/s") is at_ehyd_series.route_product_facts(
        "owf", at_var, "m³/s"
    )

    au_first = au_bom_series.describe_series("410730", "12345", "discharge_daily_mean_24hr", "m3/s")
    au_second = au_bom_series.describe_series("410730", "12345", "discharge_daily_mean_24hr", "m3/s")
    assert au_first is au_second

    snih_spec = ar_snih_series.PRODUCT_SPECS[0]
    assert ar_snih_series.physical_facts(snih_spec) is ar_snih_series.physical_facts(snih_spec)

    bg_spec = bg_nimh_series.PRODUCT_SPECS[0]
    assert bg_nimh_series.physical_facts(bg_spec) is bg_nimh_series.physical_facts(bg_spec)

    bz_spec = it_bolzano_series.PRODUCT_SPECS[0]
    assert it_bolzano_series.physical_facts(bz_spec) is it_bolzano_series.physical_facts(bz_spec)

    br_coords = br_ana_config.BrAnaSourceCoordinates("Vazao_Adotada")
    assert br_ana_series.describe_series("15400000", "discharge_telemetry", br_coords) is (
        br_ana_series.describe_series("15400000", "discharge_telemetry", br_coords)
    )

    ch_a = ch_foen_series.source_series(
        "2009",
        "data_1day_mean",
        "Q",
        "Abfluss",
        units=("m³/s",),
        evidence="ev",
        temporal_evidence="tev",
        origin="catalogue",
    )
    ch_b = ch_foen_series.source_series(
        "2010",
        "data_1day_mean",
        "Q",
        "Abfluss",
        units=("m³/s",),
        evidence="ev",
        temporal_evidence="tev",
        origin="catalogue",
    )
    assert ch_a.facts[0] is ch_b.facts[0]

    co_etiqueta = next(iter(co_ideam_series.SPECS_BY_ETIQUETA))
    assert co_ideam_series.series_physical_facts(co_etiqueta) is co_ideam_series.series_physical_facts(co_etiqueta)

    for berlin_spec in de_berlin_series.PRODUCT_SPECS:
        assert de_berlin_series.physical_facts(berlin_spec.product_id) is de_berlin_series.physical_facts(
            berlin_spec.product_id
        )
        assert de_berlin_series.product_identity(berlin_spec.product_id) is de_berlin_series.product_identity(
            berlin_spec.product_id
        )
    berlin_a = de_berlin_series.resolve_source_series("5827700", "discharge_daily_mean")
    berlin_b = de_berlin_series.resolve_source_series("5803200", "discharge_daily_mean")
    assert berlin_a.facts[0] is berlin_b.facts[0]
    assert berlin_a.identity is berlin_b.identity

    for bw_spec in de_bw_series.SERIES_SPECS:
        assert de_bw_series.product_facts(bw_spec.product_id) is de_bw_series.product_facts(bw_spec.product_id)
        assert de_bw_series.product_identity(bw_spec.product_id) is de_bw_series.product_identity(bw_spec.product_id)
    bw_a = de_bw_series.source_series("105", "daily_discharge")
    bw_b = de_bw_series.source_series("1137", "daily_discharge")
    assert bw_a.facts[0] is bw_b.facts[0]
    assert bw_a.identity is bw_b.identity

    for nrw_spec in de_nrw_series.PRODUCT_SPECS:
        assert de_nrw_series.product_identity(nrw_spec.product_id) is de_nrw_series.product_identity(
            nrw_spec.product_id
        )
    assert de_nrw_series.physical_facts("discharge", "m3/s") is de_nrw_series.physical_facts("discharge", "m3/s")
    assert de_nrw_series.physical_facts("stage", "cm", time_zone_known=False) is de_nrw_series.physical_facts(
        "stage", "cm", time_zone_known=False
    )
    nrw_a = de_nrw_series.source_series("2718193000100", "discharge", "m3/s")
    nrw_b = de_nrw_series.source_series("2785790000300", "discharge", "m3/s")
    assert nrw_a.facts[0] is nrw_b.facts[0]
    assert nrw_a.identity is nrw_b.identity

    de_a = de_pegelonline_series.source_series("s1", "Q", unit="m³/s", equidistance=15, origin="catalogue")
    de_b = de_pegelonline_series.source_series("s2", "Q", unit="m³/s", equidistance=15, origin="catalogue")
    assert de_a.facts[0] is de_b.facts[0]

    rlp_spec = de_rlp_series.SPECS_BY_PRODUCT_ID["PTM_W"]
    assert de_rlp_series.physical_facts(rlp_spec, pnp_datum="DHHN2016") is (
        de_rlp_series.physical_facts(rlp_spec, pnp_datum="DHHN2016")
    )

    assert de_sh_series.placeholder_physical_facts("abfluss") is de_sh_series.placeholder_physical_facts("abfluss")
    assert de_sh_series.placeholder_identity("abfluss") is de_sh_series.placeholder_identity("abfluss")
    assert de_sh_series.physical_facts("wasserstand", "mw") is de_sh_series.physical_facts("wasserstand", "mw")
    assert de_sh_series.series_identity("wasserstand", "mw") is de_sh_series.series_identity("wasserstand", "mw")
    sh_a = de_sh_series.source_series("114069", "abfluss", "mw")
    sh_b = de_sh_series.source_series("114200", "abfluss", "mw")
    assert sh_a.facts[0] is sh_b.facts[0]
    assert sh_a.identity is sh_b.identity

    assert dk_vanda_series.stage_identity("result") is dk_vanda_series.stage_identity("result")
    assert dk_vanda_series.stage_facts("result") is dk_vanda_series.stage_facts("result")
    dk_map_a = dk_vanda_series.series_mappings(27)
    dk_map_b = dk_vanda_series.series_mappings(27)
    assert dk_map_a is not dk_map_b
    assert dk_map_a["result"] is dk_map_b["result"]

    for aca_spec in es_aca_series.PRODUCT_SPECS:
        assert es_aca_series.physical_facts(aca_spec.product_id) is es_aca_series.physical_facts(aca_spec.product_id)

    assert es_cedex_series.physical_facts("caudal") is es_cedex_series.physical_facts("caudal")
    assert es_cedex_series.physical_facts("altura") is es_cedex_series.physical_facts("altura")

    it_spec = next(iter(it_arpae_series.SPECS_BY_PRODUCT_ID.values()))
    assert it_arpae_series.product_physical_facts(it_spec) is it_arpae_series.product_physical_facts(it_spec)

    pie_spec = next(iter(it_piemonte_series.SPECS_BY_PRODUCT_ID.values()))
    assert it_piemonte_series.product_physical_facts(pie_spec) is it_piemonte_series.product_physical_facts(pie_spec)

    assert it_lombardia_series.product_facts("discharge_validated") is it_lombardia_series.product_facts(
        "discharge_validated"
    )
    assert it_lombardia_series.product_identity("discharge_validated") is it_lombardia_series.product_identity(
        "discharge_validated"
    )
    lom_a = it_lombardia_series.source_series("871", "discharge_validated")
    lom_b = it_lombardia_series.source_series("826", "discharge_validated")
    assert lom_a.facts[0] is lom_b.facts[0]
    assert lom_a.identity is lom_b.identity

    assert it_sir_series.product_facts("discharge_daily") is it_sir_series.product_facts("discharge_daily")
    assert it_sir_series.product_identity("discharge_daily") is it_sir_series.product_identity("discharge_daily")
    sir_a = it_sir_series.source_series("TOS01004005", "discharge_daily")
    sir_b = it_sir_series.source_series("TOS01004411", "discharge_daily")
    assert sir_a.facts[0] is sir_b.facts[0]
    assert sir_a.identity is sir_b.identity

    for umbria_spec in it_umbria_series.SERIES_SPECS:
        assert it_umbria_series.product_facts(umbria_spec.product_id) is it_umbria_series.product_facts(
            umbria_spec.product_id
        )
        assert it_umbria_series.product_identity(umbria_spec.product_id) is it_umbria_series.product_identity(
            umbria_spec.product_id
        )
    umbria_a = it_umbria_series.source_series("354500", "discharge_daily_avgday")
    umbria_b = it_umbria_series.source_series("77000", "discharge_daily_avgday")
    assert umbria_a.facts[0] is umbria_b.facts[0]
    assert umbria_a.identity is umbria_b.identity

    lv_a = lv_lvgmc_series.source_series("HD073548", "stage_hourly_mean")
    lv_b = lv_lvgmc_series.source_series("HD073052", "stage_hourly_mean")
    assert lv_a.facts[0] is lv_b.facts[0]

    nl_def = nl_rws_series.PRODUCT_DEFINITIONS[0]
    assert nl_rws_series.build_physical_facts(nl_def, time_zone_offset="+01:00") is (
        nl_rws_series.build_physical_facts(nl_def, time_zone_offset="+01:00")
    )

    assert no_nve_series.describe_series("2.11.0", 1001, 1, 1440, "Mean", "m³/s") is (
        no_nve_series.describe_series("2.11.0", 1001, 1, 1440, "Mean", "m³/s")
    )

    si_pid = next(iter(si_arso_series.SPECS_BY_PRODUCT_ID))
    assert si_arso_series.product_physical_facts(si_pid) is si_arso_series.product_physical_facts(si_pid)

    for za_spec in za_iucma_series.PRODUCT_SPECS:
        assert za_iucma_series.physical_facts(za_spec.product_id) is za_iucma_series.physical_facts(za_spec.product_id)
