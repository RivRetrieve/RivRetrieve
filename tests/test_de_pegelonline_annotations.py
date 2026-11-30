"""Synthetic controls for Germany PEGELONLINE source-annotation schema declarations."""

from __future__ import annotations

import rivretrieve._internal.providers.de_pegelonline.annotations as annotations_mod
from rivretrieve._internal.providers.de_pegelonline.annotations import (
    DE_PEGELONLINE_API_URL,
    DE_PEGELONLINE_TRM_SCHEMA,
)
from rivretrieve._internal.source_annotations import AnnotationScope


def test_unused_series_annotation_schema_is_removed():
    assert not hasattr(annotations_mod, "DE_PEGELONLINE_SERIES_SCHEMA")


def test_trm_schema_declares_float64_difference_with_explicit_cm_vs_m_units():
    assert DE_PEGELONLINE_API_URL == "https://www.pegelonline.wsv.de/webservice/dokuRestapi"
    assert DE_PEGELONLINE_TRM_SCHEMA.schema_id == "de_pegelonline.trm"
    assert DE_PEGELONLINE_TRM_SCHEMA.provider_id == "de_pegelonline"
    assert DE_PEGELONLINE_TRM_SCHEMA.scope is AnnotationScope.OBSERVATION
    assert [field.name for field in DE_PEGELONLINE_TRM_SCHEMA.fields] == ["difference"]
    difference = DE_PEGELONLINE_TRM_SCHEMA.fields[0]
    assert difference.dtype == "Float64"
    assert difference.polars_dtype.__class__.__name__ == "Float64"
    assert difference.reference_url == DE_PEGELONLINE_API_URL
    assert "cm" in difference.description
    assert "metres" in difference.description or " m)" in difference.description or "`m`" in difference.description


def test_no_annotation_schema_mentions_the_excluded_live_status_codes():
    for field in DE_PEGELONLINE_TRM_SCHEMA.fields:
        text = f"{field.name} {field.description}".casefold()
        assert "mnwmhw" not in text
        assert "nswhsw" not in text
