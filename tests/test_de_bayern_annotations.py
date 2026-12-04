"""Verify Bavaria LfU GKD Bayern (``de_bayern``) series annotation schema."""

from __future__ import annotations

from rivretrieve._internal.providers.de_bayern.annotations import (
    DE_BAYERN_SERIES_SCHEMA,
    GKD_BAYERN_FLUESSE_URL,
)
from rivretrieve._internal.source_annotations import AnnotationScope


def test_de_bayern_series_annotation_schema() -> None:
    assert DE_BAYERN_SERIES_SCHEMA.schema_id == "de_bayern.series"
    assert DE_BAYERN_SERIES_SCHEMA.provider_id == "de_bayern"
    assert DE_BAYERN_SERIES_SCHEMA.scope == AnnotationScope.SERIES
    assert [field.name for field in DE_BAYERN_SERIES_SCHEMA.fields] == [
        "is_virtual_gauge",
        "operator",
        "gauge_zero_raw",
    ]
    assert [field.dtype for field in DE_BAYERN_SERIES_SCHEMA.fields] == [
        "Boolean",
        "String",
        "String",
    ]
    for field in DE_BAYERN_SERIES_SCHEMA.fields:
        assert field.reference_url == GKD_BAYERN_FLUESSE_URL
        assert "unknown" not in field.description.lower()
