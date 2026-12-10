from __future__ import annotations

from typing import Literal

from rivretrieve._internal.source_series import (
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    SourceUnitCodeDefinition,
    known,
    reuse_known_series,
)


def _facts(
    facts_id: str,
    *,
    evidence: str = "provider evidence",
    day_definition: EvidenceFact | None = None,
    source_unit: str = "m3/s",
    normalized_unit: str = "m3/s",
    source_unit_definition: SourceUnitCodeDefinition | None = None,
) -> PhysicalFacts:
    return PhysicalFacts(
        facts_id=facts_id,
        quantity=known("discharge", evidence),
        source_unit=known(source_unit, evidence),
        normalized_unit=normalized_unit,
        source_unit_definition=source_unit_definition,
        day_definition=day_definition if day_definition is not None else EvidenceFact(),
    )


def _series(
    *,
    origin: Literal["mapping", "catalogue", "response"] = "response",
    published_id: str = "pub-1",
    description: str | None = None,
    variant: str | None = None,
    facts: tuple[PhysicalFacts, ...],
    series_id: str = "series-1",
) -> SourceSeries:
    return SourceSeries(
        series_id=series_id,
        provider_id="test_provider",
        station_id="station-1",
        product_id="discharge_daily",
        variant=variant,
        identity=SourceIdentity(
            namespace="test_ns",
            published_id=published_id,
            description=description,
            origin=origin,
            evidence=(f"{origin} evidence",),
        ),
        facts=facts,
    )


def test_reuse_known_series_returns_definition_when_unmatched() -> None:
    definition = _series(facts=(_facts("def-facts"),))
    other = _series(series_id="other-series", facts=(_facts("other-facts"),))

    result = reuse_known_series(definition, (other,))

    assert result == definition


def test_reuse_known_series_reuses_matching_fact_id_across_different_evidence() -> None:
    known_fact = _facts("known-facts", evidence="catalogue doc")
    def_fact = _facts("def-facts", evidence="response header")
    candidate = _series(origin="catalogue", facts=(known_fact,))
    definition = _series(origin="response", facts=(def_fact,))

    result = reuse_known_series(definition, (candidate,))

    assert result.facts == (known_fact,)


def test_reuse_known_series_distinguishes_evidence_fact_state() -> None:
    silent_fact = _facts(
        "known-silent",
        day_definition=EvidenceFact(state=EvidenceState.SOURCE_SILENT),
    )
    not_established_fact = _facts(
        "def-not-established",
        day_definition=EvidenceFact(state=EvidenceState.NOT_ESTABLISHED),
    )
    candidate = _series(origin="catalogue", facts=(silent_fact,))
    definition = _series(origin="response", facts=(not_established_fact,))

    result = reuse_known_series(definition, (candidate,))

    assert result.facts == (not_established_fact,)


def test_reuse_known_series_distinguishes_source_unit_definition() -> None:
    unit_def_a = SourceUnitCodeDefinition(
        provider_id="test_provider",
        namespace="test_ns",
        code="U1",
        unit="m3/s",
        evidence=("codebook A",),
    )
    unit_def_b = SourceUnitCodeDefinition(
        provider_id="test_provider",
        namespace="test_ns",
        code="U1",
        unit="l/s",
        evidence=("codebook B",),
    )
    candidate_fact = _facts(
        "known-u1-a",
        source_unit="U1",
        normalized_unit="m3/s",
        source_unit_definition=unit_def_a,
    )
    definition_fact_no_def = _facts(
        "def-u1-none",
        source_unit="U1",
        normalized_unit="m3/s",
        source_unit_definition=None,
    )
    definition_fact_other_def = _facts(
        "def-u1-b",
        source_unit="U1",
        normalized_unit="l/s",
        source_unit_definition=unit_def_b,
    )
    candidate = _series(origin="catalogue", facts=(candidate_fact,))

    result_no_def = reuse_known_series(_series(origin="response", facts=(definition_fact_no_def,)), (candidate,))
    result_other_def = reuse_known_series(_series(origin="response", facts=(definition_fact_other_def,)), (candidate,))

    assert result_no_def.facts == (definition_fact_no_def,)
    assert result_other_def.facts == (definition_fact_other_def,)


def test_reuse_known_series_respects_identity_origin_rank() -> None:
    fact = _facts("shared-facts")
    mapping_series = _series(origin="mapping", description="mapping", facts=(fact,))
    catalogue_series = _series(origin="catalogue", description="catalogue", facts=(fact,))
    response_series = _series(origin="response", description="response", facts=(fact,))

    assert reuse_known_series(response_series, (catalogue_series,)).identity == response_series.identity
    assert reuse_known_series(response_series, (mapping_series,)).identity == response_series.identity
    assert reuse_known_series(catalogue_series, (mapping_series,)).identity == catalogue_series.identity
    assert reuse_known_series(mapping_series, (catalogue_series,)).identity == catalogue_series.identity
    assert reuse_known_series(catalogue_series, (response_series,)).identity == response_series.identity

    other_catalogue = _series(origin="catalogue", description="prior-catalogue", facts=(fact,))
    assert reuse_known_series(catalogue_series, (other_catalogue,)).identity == other_catalogue.identity


def test_reuse_known_series_selects_variant_from_higher_rank_with_fallback() -> None:
    fact = _facts("shared-facts")

    higher_with_variant = _series(origin="response", variant="primary", facts=(fact,))
    lower_with_variant = _series(origin="catalogue", variant="secondary", facts=(fact,))
    assert reuse_known_series(higher_with_variant, (lower_with_variant,)).variant == "primary"
    assert reuse_known_series(lower_with_variant, (higher_with_variant,)).variant == "primary"

    higher_without_variant = _series(origin="response", variant=None, facts=(fact,))
    assert reuse_known_series(higher_without_variant, (lower_with_variant,)).variant == "secondary"

    lower_without_variant = _series(origin="catalogue", variant=None, facts=(fact,))
    assert reuse_known_series(lower_without_variant, (higher_with_variant,)).variant == "primary"
