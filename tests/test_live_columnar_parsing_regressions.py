"""Targeted edge-case regression tests for columnar live-provider parsers."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO

import openpyxl
import polars as pl

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ar_ina.config import ArInaSourceCoordinates
from rivretrieve._internal.providers.ar_ina.config import config as ar_ina_config
from rivretrieve._internal.providers.ar_ina.parse import parse as ar_ina_parse
from rivretrieve._internal.providers.au_bom.config import config as au_bom_config
from rivretrieve._internal.providers.au_bom.parse import parse as au_bom_parse
from rivretrieve._internal.providers.ba_fhmzbih.config import config as ba_fhmzbih_config
from rivretrieve._internal.providers.ba_fhmzbih.parse import parse as ba_fhmzbih_parse
from rivretrieve._internal.providers.br_ana.config import config as br_ana_config
from rivretrieve._internal.providers.br_ana.parse import parse as br_ana_parse
from rivretrieve._internal.providers.ch_foen.official_config import config as ch_foen_config
from rivretrieve._internal.providers.ch_foen.official_parse import parse as ch_foen_parse
from rivretrieve._internal.providers.dk_vanda.config import config as dk_vanda_config
from rivretrieve._internal.providers.dk_vanda.parse import parse as dk_vanda_parse
from rivretrieve._internal.providers.fr_hubeau.config import config as fr_hubeau_config
from rivretrieve._internal.providers.fr_hubeau.parse import parse as fr_hubeau_parse
from rivretrieve._internal.providers.fr_hydroportail.config import (
    FrHydroportailSourceCoordinates,
)
from rivretrieve._internal.providers.fr_hydroportail.config import config as fr_hydroportail_config
from rivretrieve._internal.providers.fr_hydroportail.parse import parse as fr_hydroportail_parse
from rivretrieve._internal.providers.nl_rws.config import config as nl_rws_config
from rivretrieve._internal.providers.nl_rws.parse import parse as nl_rws_parse
from rivretrieve._internal.providers.usgs_nwis.config import config as usgs_config
from rivretrieve._internal.providers.usgs_nwis.parse import parse as usgs_parse
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.time_axis import TimeAxis


def _origin(url: str = "https://example.invalid/data", content_type: str = "application/json") -> SourceCallOrigin:
    return SourceCallOrigin(
        url=url,
        request_parameters={},
        status_code=200,
        retrieved_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        content_type=content_type,
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )


def _window(start: datetime, end: datetime):
    return _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))


def test_usgs_nwis_dst_fold_duplicate_and_conflict_isolation() -> None:
    cfg = usgs_config()
    product = ProductId("discharge_instantaneous")
    coords = replace(cfg.products[product].coordinates.value, monitoring_location_id="USGS-07374000")
    features = [
        {
            "type": "Feature",
            "id": "f1",
            "properties": {
                "time_series_id": "ts-valid",
                "monitoring_location_id": "USGS-07374000",
                "parameter_code": "00060",
                "statistic_id": "00011",
                "unit_of_measure": "ft^3/s",
                "time": "2024-11-03T01:30:00-04:00",
                "value": "10.0",
                "qualifier": None,
                "approval_status": "Approved",
                "method_category": "sensor",
            },
        },
        {
            "type": "Feature",
            "id": "f2",
            "properties": {
                "time_series_id": "ts-valid",
                "monitoring_location_id": "USGS-07374000",
                "parameter_code": "00060",
                "statistic_id": "00011",
                "unit_of_measure": "ft^3/s",
                "time": "2024-11-03T01:30:00-04:00",
                "value": "10.0",
                "qualifier": None,
                "approval_status": "Approved",
                "method_category": "sensor",
            },
        },
        {
            "type": "Feature",
            "id": "f3",
            "properties": {
                "time_series_id": "ts-valid",
                "monitoring_location_id": "USGS-07374000",
                "parameter_code": "00060",
                "statistic_id": "00011",
                "unit_of_measure": "ft^3/s",
                "time": "2024-11-03T01:30:00-05:00",
                "value": "11.0",
                "qualifier": None,
                "approval_status": "Approved",
                "method_category": "sensor",
            },
        },
        {
            "type": "Feature",
            "id": "f4",
            "properties": {
                "time_series_id": "ts-conflict",
                "monitoring_location_id": "USGS-07374000",
                "parameter_code": "00060",
                "statistic_id": "00011",
                "unit_of_measure": "ft^3/s",
                "time": "2024-11-03T02:00:00-05:00",
                "value": "12.0",
                "qualifier": ["A"],
                "approval_status": "Approved",
                "method_category": "sensor",
            },
        },
        {
            "type": "Feature",
            "id": "f5",
            "properties": {
                "time_series_id": "ts-conflict",
                "monitoring_location_id": "USGS-07374000",
                "parameter_code": "00060",
                "statistic_id": "00011",
                "unit_of_measure": "ft^3/s",
                "time": "2024-11-03T02:00:00-05:00",
                "value": "12.0",
                "qualifier": ["B"],
                "approval_status": "Approved",
                "method_category": "sensor",
            },
        },
        "not-a-feature",
    ]
    p = Payload(
        SourceCoordinates(coords),
        (("07374000", product),),
        _window(datetime(2024, 11, 3), datetime(2024, 11, 4)),
        json.dumps({"type": "FeatureCollection", "features": features}).encode("utf-8"),
        _origin(),
        (),
        acquisition_axis=TimeAxis.UTC,
    )
    parsed = usgs_parse(p, cfg)
    assert parsed.rows.height == 2
    assert parsed.rows["time_zone"].to_list() == ["-04:00", "-05:00"]
    assert parsed.rows["value"].to_list() == [10.0, 11.0]
    ann_table = parsed.annotations.observation_tables["usgs_nwis.continuous"]
    assert ann_table.rows.schema["qualifier"] == pl.List(pl.String)
    assert ann_table.rows["qualifier"].to_list() == [None, None]
    assert any(o.status is OutcomeStatus.SUCCESS for o in parsed.outcomes)
    assert any(o.status is OutcomeStatus.UNSUPPORTED and o.series_id is None for o in parsed.outcomes)


def test_nl_rws_dst_fold_conflict_and_post_conflict_validation() -> None:
    cfg = nl_rws_config()
    product = ProductId("stage_nap_nvt")

    def _meta(method_code: str) -> dict[str, object]:
        return {
            "Compartiment": {"Code": "OW"},
            "ProcesType": "meting",
            "Groepering": {"Code": ""},
            "Grootheid": {"Code": "WATHTE"},
            "Eenheid": {"Code": "cm"},
            "Hoedanigheid": {"Code": "NAP"},
            "WaardeBewerkingsMethode": {"Code": "NVT"},
            "WaardeBepalingsMethode": {"Code": method_code},
        }

    doc = {
        "Succesvol": True,
        "WaarnemingenLijst": [
            {
                "AquoMetadata": _meta("M1"),
                "MetingenLijst": [
                    {
                        "Tijdstip": "2024-10-27T02:30:00.000+02:00",
                        "Meetwaarde": {"Waarde_Numeriek": 12.0},
                        "WaarnemingMetadata": {
                            "StatuswaardeLijst": ["Ongecontroleerd"],
                            "KwaliteitswaardecodeLijst": ["00"],
                        },
                    },
                    {
                        "Tijdstip": "2024-10-27T02:30:00.000+02:00",
                        "Meetwaarde": {"Waarde_Numeriek": 12.0},
                        "WaarnemingMetadata": {
                            "StatuswaardeLijst": ["Ongecontroleerd"],
                            "KwaliteitswaardecodeLijst": ["00"],
                        },
                    },
                    {
                        "Tijdstip": "2024-10-27T02:30:00.000+01:00",
                        "Meetwaarde": {"Waarde_Numeriek": 13.0},
                        "WaarnemingMetadata": {
                            "StatuswaardeLijst": ["Gecontroleerd"],
                            "KwaliteitswaardecodeLijst": ["00"],
                        },
                    },
                ],
            },
            {
                "AquoMetadata": _meta("M2"),
                "MetingenLijst": [
                    {
                        "Tijdstip": "2024-10-27T03:00:00.000+01:00",
                        "Meetwaarde": {"Waarde_Numeriek": 1.0},
                        "WaarnemingMetadata": {"StatuswaardeLijst": ["Ongecontroleerd"]},
                    },
                    {
                        "Tijdstip": "2024-10-27T03:00:00.000+01:00",
                        "Meetwaarde": {"Waarde_Numeriek": 2.0},
                        "WaarnemingMetadata": {"StatuswaardeLijst": ["Ongecontroleerd"]},
                    },
                ],
            },
        ],
    }
    p = Payload(
        cfg.products[product].coordinates,
        (("LOBH", product),),
        _window(datetime(2024, 10, 27), datetime(2024, 10, 28)),
        json.dumps(doc).encode("utf-8"),
        _origin(),
        (),
    )
    parsed = nl_rws_parse(p, cfg)
    assert parsed.rows.height == 2
    assert parsed.rows["time_zone"].to_list() == ["+02:00", "+01:00"]
    assert parsed.rows["value"].to_list() == [12.0, 13.0]
    m1_series = next(s for s in parsed.series if s.variant == "M1")
    assert [f.time_zone.value for f in m1_series.facts] == ["+02:00", "+01:00"]
    assert any(o.status is OutcomeStatus.FAILED for o in parsed.outcomes)

    doc["WaarnemingenLijst"][1]["MetingenLijst"].append({"Tijdstip": 12345})
    p_bad = replace(p, content=json.dumps(doc).encode("utf-8"))
    parsed_bad = nl_rws_parse(p_bad, cfg)
    assert parsed_bad.rows.is_empty()
    assert parsed_bad.outcomes[0].status is OutcomeStatus.FAILED
    assert "Tijdstip" in (parsed_bad.outcomes[0].reason or "")


def test_ch_foen_mixed_annotation_presence_precedence() -> None:
    cfg = ch_foen_config()
    product = ProductId("discharge_1day_mean")
    coords = cfg.products[product].coordinates.value
    doc = {
        "data": {
            "water": {
                "observations": {
                    coords.route: [
                        {
                            "station": {"no": "2018"},
                            "parameterName": coords.parameter,
                            "tsName": "DayMean",
                            "unitSymbol": None,
                            "timestamp": "2024-01-01T00:00:00Z",
                            "value": 5.0,
                            "releaseState": 999,
                        },
                        {
                            "station": {"no": "2018"},
                            "parameterName": coords.parameter,
                            "tsName": "DayMean",
                            "unitSymbol": "m3/s",
                            "timestamp": "2024-01-02T00:00:00Z",
                            "value": 6.0,
                        },
                    ]
                }
            }
        }
    }
    p = Payload(
        cfg.products[product].coordinates,
        (("2018", product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 3)),
        json.dumps(doc).encode("utf-8"),
        _origin(),
        (),
    )
    parsed = ch_foen_parse(p, cfg)
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert "mixes present and missing releaseState" in (parsed.outcomes[0].reason or "")


def test_fr_hubeau_and_fr_hydroportail_stable_sort_keeps_annotations_aligned() -> None:
    hb_cfg = fr_hubeau_config()
    hb_product = ProductId("discharge_daily_mean")
    hb_doc = {
        "count": 3,
        "next": None,
        "data": [
            {
                "code_station": "H010001001",
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": "2024-01-02",
                "resultat_obs_elab": 20.0,
                "code_statut": 16,
                "libelle_statut": "s2",
                "code_qualification": 20,
                "libelle_qualification": "q2",
                "code_methode": 0,
                "libelle_methode": "m2",
            },
            {
                "code_station": "H010001001",
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": "2024-01-01",
                "resultat_obs_elab": 10.0,
                "code_statut": 4,
                "libelle_statut": "first",
                "code_qualification": 12,
                "libelle_qualification": "q1a",
                "code_methode": 0,
                "libelle_methode": "m1a",
            },
            {
                "code_station": "H010001001",
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": "2024-01-01",
                "resultat_obs_elab": 11.0,
                "code_statut": 8,
                "libelle_statut": "second",
                "code_qualification": 16,
                "libelle_qualification": "q1b",
                "code_methode": 4,
                "libelle_methode": "m1b",
            },
        ],
    }
    hb_payload = Payload(
        hb_cfg.products[hb_product].coordinates,
        (("H010001001", hb_product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 3)),
        json.dumps(hb_doc).encode("utf-8"),
        _origin(),
        (),
    )
    hb_parsed = fr_hubeau_parse(hb_payload, hb_cfg)
    assert hb_parsed.rows["value"].to_list() == [10.0, 11.0, 20.0]
    hb_ann = hb_parsed.annotations.observation_tables["fr_hubeau.obs_elab"]
    assert hb_ann.rows["libelle_statut"].to_list() == ["first", "second", "s2"]

    hp_cfg = fr_hydroportail_config()
    hp_product = ProductId("discharge_instantaneous")
    hp_coords = FrHydroportailSourceCoordinates(field="Q", variant="validated")
    hp_doc = {
        "timezone": "UTC",
        "series": {
            "code": "H010001001",
            "metric": "Q",
            "title": "Débit instantané - test",
            "unit": "l",
            "statuses": "validated",
            "data": [
                {"t": "2024-01-01T02:00:00Z", "v": 3.0, "s": 16, "q": 20, "m": 0, "c": 0},
                {"t": "2024-01-01T01:00:00Z", "v": 1.0, "s": 4, "q": 12, "m": 0, "c": 0},
                {"t": "2024-01-01T01:00:00Z", "v": 2.0, "s": 8, "q": 16, "m": 4, "c": 1},
            ],
        },
    }
    hp_payload = Payload(
        SourceCoordinates(hp_coords),
        (("H010001001", hp_product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 2)),
        json.dumps(hp_doc).encode("utf-8"),
        _origin(),
        (),
    )
    hp_parsed = fr_hydroportail_parse(hp_payload, hp_cfg)
    assert hp_parsed.rows["value"].to_list() == [1.0, 2.0, 3.0]
    hp_ann = hp_parsed.annotations.observation_tables["fr_hydroportail.series"]
    assert hp_ann.rows["s"].to_list() == [4, 8, 16]
    assert hp_ann.rows["q"].to_list() == [12, 16, 20]


def test_br_ana_daily_siblings_and_stable_sort_annotations() -> None:
    cfg = br_ana_config()
    product = ProductId("discharge_daily_mean_bruto")

    def _month_row(consistency: str, day1: str, status1: str) -> dict[str, object]:
        row: dict[str, object] = {
            "codigoestacao": "15400000",
            "Mediadiaria": "1",
            "Nivel_Consistencia": consistency,
            "Data_Hora_Dado": "2024-02-01 00:00:00",
            "Metodo_Obtencao_Vazoes": "1",
        }
        for day in range(1, 32):
            row[f"Vazao_{day:02d}"] = day1 if day == 1 else (None if day > 29 else "")
            row[f"Vazao_{day:02d}_Status"] = status1 if day == 1 else ("0" if day > 29 else None)
        return row

    doc = {
        "status": "OK",
        "code": 200,
        "items": [
            _month_row("1", "100.5", "1"),
            _month_row("2", "101.5", "2"),
        ],
    }
    p = Payload(
        cfg.products[product].coordinates,
        (("15400000", product),),
        _window(datetime(2024, 2, 1), datetime(2024, 2, 29)),
        json.dumps(doc).encode("utf-8"),
        _origin(),
        (),
    )
    parsed = br_ana_parse(p, cfg)
    assert parsed.rows.height == 58
    ann_table = parsed.annotations.observation_tables["br_ana.daily_vazao"]
    assert ann_table.row_count == 58
    assert ann_table.rows["Vazao_Status"][0] == "1"
    assert ann_table.rows["Vazao_Status"][29] == "2"


def test_au_bom_sparse_quality_annotations_across_mixed_blocks() -> None:
    cfg = au_bom_config()
    product = ProductId("discharge_daily_mean_24hr")
    blocks = [
        {
            "ts_id": "100",
            "rows": "1",
            "columns": "Timestamp,Value",
            "data": [["2026-09-01T00:00:00.000+10:00", 1.5]],
        },
        {
            "ts_id": "200",
            "rows": "2",
            "columns": "Timestamp,Value,Quality Code,Quality Code Name",
            "data": [
                ["2026-09-01T00:00:00.000+10:00", 2.5, 10, "good"],
                ["2026-09-02T00:00:00.000+10:00", 3.5, 20, "fair"],
            ],
        },
    ]
    p = Payload(
        cfg.products[product].coordinates,
        (("410730", product),),
        _window(datetime(2026, 9, 1), datetime(2026, 9, 3)),
        json.dumps(blocks).encode("utf-8"),
        _origin(),
        (),
    )
    parsed = au_bom_parse(p, cfg)
    assert parsed.rows.height == 3
    ann_table = parsed.annotations.observation_tables["au_bom.quality"]
    assert ann_table.measurement_indices == (1, 2)
    assert ann_table.rows["Quality_Code"].to_list() == [10, 20]


def test_ba_fhmzbih_row_count_mismatch_precedes_invalid_count() -> None:
    cfg = ba_fhmzbih_config()
    product = ProductId("stage_reported")
    coords = cfg.products[product].coordinates.value
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["#Station Name", "Test"])
    ws.append(["#Station Number", "1001"])
    ws.append(["#Station Parameter Name", coords.source_parameter])
    ws.append(["#Timeseries Name", "81 Web Kontinuirani"])
    ws.append(["#Unit Symbol", coords.source_unit])
    ws.append(["#Rows", 5])
    ws.append(["#", None])
    ws.append(["#Timestamp", "Value"])
    ws.append(["not-a-datetime", 1.0])
    buf = BytesIO()
    wb.save(buf)
    p = Payload(
        cfg.products[product].coordinates,
        (("1001", product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 2)),
        buf.getvalue(),
        _origin(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        (),
    )
    parsed = ba_fhmzbih_parse(p, cfg)
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert "declared row count differs" in (parsed.outcomes[0].reason or "")


def test_dk_vanda_stage_malformed_corrected_fails_payload_and_retains_duplicates() -> None:
    cfg = dk_vanda_config()
    product = ProductId("stage")
    bad_doc = [
        {
            "stationId": "1234",
            "results": [
                {
                    "examinationTypeSc": 25,
                    "measurementDateTime": "2024-01-01T00:00:00Z",
                    "result": 1.2,
                    "resultElevationCorrected": "bad",
                }
            ],
        }
    ]
    p_bad = Payload(
        cfg.products[product].coordinates,
        (("1234", product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 2)),
        json.dumps(bad_doc).encode("utf-8"),
        _origin(),
        (),
    )
    parsed_bad = dk_vanda_parse(p_bad, cfg)
    assert parsed_bad.rows.is_empty()
    assert len(parsed_bad.outcomes) == 1
    assert parsed_bad.outcomes[0].status is OutcomeStatus.FAILED

    dup_doc = [
        {
            "stationId": "1234",
            "results": [
                {
                    "examinationTypeSc": 25,
                    "measurementDateTime": "2024-01-01T00:00:00.5Z",
                    "result": 1.2,
                    "resultElevationCorrected": 2.2,
                },
                {
                    "examinationTypeSc": 25,
                    "measurementDateTime": "2024-01-01T00:00:00.5Z",
                    "result": 1.3,
                    "resultElevationCorrected": None,
                },
            ],
        }
    ]
    p_dup = replace(p_bad, content=json.dumps(dup_doc).encode("utf-8"))
    parsed_dup = dk_vanda_parse(p_dup, cfg)
    assert parsed_dup.rows.height == 4
    assert parsed_dup.rows["time"][0] == datetime(2024, 1, 1, 0, 0, 0, 500000)


def test_ar_ina_conflict_before_clipping_and_synthesized_null_count() -> None:
    cfg = ar_ina_config()
    product = ProductId("stage_hourly")
    base_coords = cfg.products[product].coordinates.value
    coords = ArInaSourceCoordinates(
        var_id=base_coords.var_id,
        proc_id=base_coords.proc_id,
        published_series_id=999,
    )
    conflict_doc = [
        {
            "id": 1,
            "series_id": 999,
            "tipo": "puntual",
            "timestart": "2023-12-31T00:00:00Z",
            "timeend": "2023-12-31T01:00:00Z",
            "valor": 1.0,
        },
        {
            "id": 2,
            "series_id": 999,
            "tipo": "puntual",
            "timestart": "2023-12-31T00:00:00Z",
            "timeend": "2023-12-31T01:00:00Z",
            "valor": 2.0,
        },
    ]
    p = Payload(
        SourceCoordinates(coords),
        (("42", product),),
        _window(datetime(2024, 1, 1), datetime(2024, 1, 2)),
        json.dumps(conflict_doc).encode("utf-8"),
        _origin(),
        (),
    )
    parsed_conflict = ar_ina_parse(p, cfg)
    assert parsed_conflict.outcomes[0].status is OutcomeStatus.FAILED
    assert "conflicting observations" in (parsed_conflict.outcomes[0].reason or "")

    grid_doc = [
        {
            "id": None,
            "series_id": 999,
            "tipo": "puntual",
            "timestart": "2024-01-01T00:00:00Z",
            "timeend": "2024-01-01T01:00:00Z",
            "valor": None,
        },
        {
            "id": None,
            "series_id": 999,
            "tipo": "puntual",
            "timestart": "2024-01-01T01:00:00Z",
            "timeend": "2024-01-01T02:00:00Z",
            "valor": None,
        },
        {
            "id": 10,
            "series_id": 999,
            "tipo": "puntual",
            "timestart": "2024-01-01T02:00:00Z",
            "timeend": "2024-01-01T03:00:00Z",
            "valor": 3.5,
        },
    ]
    parsed_grid = ar_ina_parse(replace(p, content=json.dumps(grid_doc).encode("utf-8")), cfg)
    assert parsed_grid.rows.height == 1
    assert parsed_grid.rows["value"].to_list() == [3.5]
    assert len(parsed_grid.issues) == 1
    assert parsed_grid.issues[0].code == "source.synthesized_grid_null"
    assert parsed_grid.issues[0].details["count"] == 2
