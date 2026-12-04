"""Verify Bavaria GKD Bayern (``de_bayern``) source-series identities, facts, and datum parsing."""

from __future__ import annotations

import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bayern import series
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState


def test_de_bayern_product_specs_and_series_identities() -> None:
    assert len(series.PRODUCT_SPECS) == 12
    assert len({spec.product_id for spec in series.PRODUCT_SPECS}) == 12

    q_mean = series.source_series("11944004", "discharge_daily_mean")
    assert q_mean.identity.namespace == "gkd.bayern.jahreswerte"
    assert q_mean.identity.published_id == "Mittelwert [m³/s]"
    assert q_mean.variant is None
    assert q_mean.facts[0].quantity.value == "discharge"
    assert q_mean.facts[0].frequency.value == "P1D"
    assert q_mean.facts[0].statistic.value == "mean"
    assert q_mean.facts[0].temporal_support.value == "interval"
    assert q_mean.facts[0].source_unit.value == "m³/s"
    assert q_mean.facts[0].normalized_unit == "m3/s"
    assert q_mean.facts[0].time_zone.state == EvidenceState.SOURCE_SILENT
    assert q_mean.facts[0].clipping_axis == ClippingAxis.CALENDAR_DATE

    q_max = series.source_series("11944004", "discharge_daily_max")
    assert q_max.identity.published_id == "Maximum [m³/s]"
    assert q_max.facts[0].statistic.value == "max"
    assert q_max.facts[0].temporal_support.state == EvidenceState.NOT_ESTABLISHED
    assert q_max.facts[0].temporal_support.value is None

    w_mean = series.source_series("11944004", "stage_daily_mean", vertical_datum="m NHN (DHHN2016)")
    assert w_mean.identity.published_id == "Mittelwert [cm]"
    assert w_mean.facts[0].quantity.value == "stage"
    assert w_mean.facts[0].source_unit.value == "cm"
    assert w_mean.facts[0].normalized_unit == "cm"
    assert w_mean.facts[0].vertical_reference.value == "gauge_zero"
    assert w_mean.facts[0].vertical_datum.value == "m NHN (DHHN2016)"
    assert w_mean.facts[0].vertical_datum.state == EvidenceState.KNOWN

    w_unknown_datum = series.source_series("11944004", "stage_daily_min")
    assert w_unknown_datum.facts[0].vertical_reference.value == "gauge_zero"
    assert w_unknown_datum.facts[0].vertical_datum.state == EvidenceState.NOT_ESTABLISHED
    assert w_unknown_datum.facts[0].vertical_datum.value is None

    wt_mean = series.source_series("10091008", "temperature_daily_mean")
    assert wt_mean.identity.published_id == "Wassertemperatur [°C]"
    assert wt_mean.facts[0].quantity.value == "temperature"
    assert wt_mean.facts[0].statistic.value == "mean"
    assert wt_mean.facts[0].source_unit.value == "°C"
    assert wt_mean.facts[0].normalized_unit == "degC"

    q_sub = series.source_series("11944004", "discharge_subdaily")
    assert q_sub.identity.namespace == "gkd.bayern.messwerte"
    assert q_sub.identity.published_id == "Abfluss [m³/s]"
    assert q_sub.variant == "einzelwerte"
    assert q_sub.facts[0].frequency.state == EvidenceState.NOT_ESTABLISHED
    assert q_sub.facts[0].statistic.state == EvidenceState.NOT_ESTABLISHED
    assert q_sub.facts[0].time_zone.state == EvidenceState.SOURCE_SILENT
    assert q_sub.facts[0].clipping_axis == ClippingAxis.SOURCE_TIMESTAMP


def test_de_bayern_station_id_validation_and_pegelnullpunkt_parsing() -> None:
    assert series.validate_station_id("11944004") == "11944004"
    with pytest.raises(FatalContractError):
        series.validate_station_id("1194400")
    with pytest.raises(FatalContractError):
        series.validate_station_id("1194400A")

    assert series.parse_pegelnullpunkt("437,85 m NHN (DHHN2016)") == (437.85, "m NHN (DHHN2016)")
    assert series.parse_pegelnullpunkt("1.026,62 m NHN (DHHN2016)") == (1026.62, "m NHN (DHHN2016)")
    assert series.parse_pegelnullpunkt("286,44 m NN (Alt_System)") == (286.44, "m NN (Alt_System)")
    assert series.parse_pegelnullpunkt("--") == (None, None)
    assert series.parse_pegelnullpunkt(None) == (None, None)

    assert series.parse_drainage_area_km2("359,10 km2") == 359.10
    assert series.parse_drainage_area_km2("49.737,90 km2") == 49737.90
    assert series.parse_drainage_area_km2("--") is None
    assert series.parse_drainage_area_km2(None) is None
