from __future__ import annotations

from datetime import UTC, datetime

import pytest

from rivretrieve._internal.acquisition_provenance import (
    AbsenceMarkerValue,
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceRecord,
    SourceStatement,
    Transformation,
    WithheldFact,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.selected_provenance import (
    CanonicalCompletion,
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
    complete_carrier_fact_groups,
)

_TS = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


def _native_identity() -> NativeTableIdentity:
    return NativeTableIdentity(
        location_kind="retained",
        repository_path="maintenance/catalogue/ex_prov/official/native.parquet",
        revision="a" * 40,
        sha256="b" * 64,
        byte_size=123,
    )


def _recordings() -> tuple[RecordingReference, ...]:
    return (
        RecordingReference(
            recording_id="rec-stations",
            repository_path="maintenance/catalogue/ex_prov/official/stations.json",
            source_url="https://example.org/stations",
            retrieved_at=_TS,
            media_type="application/json",
            sha256="c" * 64,
        ),
        RecordingReference(
            recording_id="rec-terms",
            repository_path="maintenance/catalogue/ex_prov/official/terms.html",
            source_url="https://example.org/terms",
            retrieved_at=_TS,
            media_type="text/html",
            sha256="d" * 64,
        ),
    )


def _acquisitions() -> tuple[AcquisitionRecord, ...]:
    return (
        AcquisitionRecord(
            acquisition_id="acq-stations",
            method="http_request",
            instant_type="retrieval",
            description="Stations recording",
            requested_from=("https://example.org/stations",),
            retrieved_at_start=_TS,
            recording_ids=("rec-stations",),
        ),
        AcquisitionRecord(
            acquisition_id="acq-terms",
            method="http_request",
            instant_type="retrieval",
            description="Terms recording",
            requested_from=("https://example.org/terms",),
            retrieved_at_start=_TS,
            recording_ids=("rec-terms",),
        ),
    )


def _bindings(source_id: str = "ex_prov") -> tuple[FactBinding, ...]:
    return (
        FactBinding(
            fact_group="stations",
            facts=(
                "source.station.registry",
                "source.product.definitions",
                "source.station_product.associations",
            ),
            source_id=source_id,
            acquisition_id="acq-stations",
        ),
        FactBinding(
            fact_group="terms",
            facts=("source.provider.license", "source.provider.citation"),
            source_id=source_id,
            acquisition_id="acq-terms",
        ),
    )


def _statements() -> tuple[SourceStatement, ...]:
    return (
        SourceStatement(
            kind="license",
            exact_text="CC BY 4.0",
            recording_id="rec-terms",
            fact="source.provider.license",
        ),
        SourceStatement(
            kind="citation",
            exact_text="Example Agency",
            recording_id="rec-terms",
            fact="source.provider.citation",
        ),
    )


def _base_spec() -> SelectedAcquisitionProvenanceSpec:
    return SelectedAcquisitionProvenanceSpec(
        provider_id="ex_prov",
        issuer="Example Agency",
        operator="Example Portal",
        evidence_description="Captured from {source_url}",
        carrier_source_facts={
            "station": ("source.station.registry",),
            "product": ("source.product.definitions",),
            "station_product": ("source.station_product.associations",),
        },
        extra_required_facts=("source.provider.license", "source.provider.citation"),
        required_statements=(
            StatementRequirement("license", require_fact=True),
            StatementRequirement("citation", require_fact=True),
        ),
        carrier_transformation_name="Example facts to canonical {carrier}",
        terms_transformation_name="Selected Example license and citation",
        provider_transformation_name="RivRetrieve ex_prov identity and live observation capabilities",
    )


def test_complete_carrier_fact_groups_completes_each_declared_carrier() -> None:
    recordings = _recordings()
    bindings = _bindings()
    facts = tuple(fact for binding in bindings for fact in binding.facts)
    base = AcquisitionProvenance(
        schema_version=2,
        provider_id="ex_prov",
        native_table=_native_identity(),
        source_records=(
            SourceRecord(
                source_id="ex_prov",
                issuer="Example Agency",
                acquisitions=_acquisitions(),
                evidence=tuple(
                    EvidenceReference(evidence_id=rec.recording_id, description="Source", recording=rec)
                    for rec in recordings
                ),
                statements=_statements(),
            ),
        ),
        fact_bindings=bindings,
        fact_universe=facts,
    )
    completed = complete_carrier_fact_groups(
        base,
        source_id="ex_prov",
        carrier_source_facts={
            "station": ("source.station.registry",),
            "product": ("source.product.definitions",),
            "station_product": ("source.station_product.associations",),
            "provider": ("source.provider.license", "source.provider.citation"),
        },
        transformation_name_template="Example {carrier} completion",
        fact_group_prefix="canonical_ex",
    )
    by_group = {binding.fact_group: binding for binding in completed.fact_bindings}
    assert set(CATALOGUE_FACT_UNIVERSE) <= set(completed.fact_universe)
    assert by_group["canonical_ex_station"].transformation is not None
    assert by_group["canonical_ex_station"].transformation.name == "Example station completion"
    assert by_group["canonical_ex_provider"].transformation is not None
    assert by_group["canonical_ex_provider"].transformation.external_inputs == (
        ExternalFactReference(source_id="ex_prov", fact="source.provider.license"),
        ExternalFactReference(source_id="ex_prov", fact="source.provider.citation"),
    )


def test_build_selected_acquisition_provenance_validates_bindings_facts_and_statements() -> None:
    spec = _base_spec()
    native = _native_identity()
    recordings = _recordings()
    acquisitions = _acquisitions()
    bindings = _bindings()
    statements = _statements()

    with pytest.raises(ValueError, match="directly identify selected acquisitions"):
        build_selected_acquisition_provenance(
            spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=_bindings(source_id="other"),
            statements=statements,
        )

    transformed_binding = FactBinding(
        fact_group="derived",
        facts=("provider.name",),
        source_id=None,
        acquisition_id=None,
        transformation=Transformation(name="derived", kind="authored_constant", external_inputs=()),
    )
    with pytest.raises(ValueError, match="directly identify selected acquisitions"):
        build_selected_acquisition_provenance(
            spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=(transformed_binding,),
            statements=statements,
        )

    with pytest.raises(ValueError, match="Missing.*source.provider.citation"):
        build_selected_acquisition_provenance(
            spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=(bindings[0],),
            statements=statements,
        )

    with pytest.raises(ValueError, match="selected license evidence"):
        build_selected_acquisition_provenance(
            spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=bindings,
            statements=(statements[1],),
        )

    terms_spec = SelectedAcquisitionProvenanceSpec(
        provider_id="ex_prov",
        issuer="Example Agency",
        evidence_description="Selected source",
        carrier_source_facts=spec.carrier_source_facts,
        extra_required_facts=("source.provider.license", "source.provider.citation"),
        required_statements=(StatementRequirement("terms", require_fact=False),),
        forbidden_statement_kinds=("license",),
        carrier_transformation_name="Example {carrier}",
        terms_transformation_name="Selected terms",
        provider_transformation_name="Provider capabilities",
        terms_source_facts=("source.provider.license", "source.provider.citation"),
    )
    with pytest.raises(ValueError, match="terms statement"):
        build_selected_acquisition_provenance(
            terms_spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=bindings,
            statements=(),
        )
    with pytest.raises(ValueError, match="license"):
        build_selected_acquisition_provenance(
            terms_spec,
            native,
            recordings,
            acquisitions=acquisitions,
            source_bindings=bindings,
            statements=(
                SourceStatement(
                    kind="terms",
                    exact_text="Portal terms",
                    recording_id="rec-terms",
                    fact="source.provider.license",
                ),
                statements[0],
            ),
        )


def test_build_selected_acquisition_provenance_supports_withheld_absence_markers_and_terms_modes() -> None:
    base = _base_spec()
    spec = SelectedAcquisitionProvenanceSpec(
        provider_id=base.provider_id,
        issuer=base.issuer,
        operator=base.operator,
        evidence_description=base.evidence_description,
        carrier_source_facts=base.carrier_source_facts,
        extra_required_facts=base.extra_required_facts,
        required_statements=(),
        withheld_facts=(
            WithheldFact(
                fact_group="unestablished_station_crs",
                source_id="ex_prov",
                facts=("source.station.crs",),
                reason="no_acquisition_record_established",
            ),
        ),
        pre_carrier_completions=(
            CanonicalCompletion(
                facts=("station.crs",),
                transformation=Transformation(
                    name="Unestablished source CRS remains unknown",
                    kind="absence_marker",
                    marker_value=AbsenceMarkerValue.UNKNOWN,
                    external_inputs=(ExternalFactReference(source_id="ex_prov", fact="source.station.crs"),),
                ),
                fact_group="canonical_custom_crs",
            ),
        ),
        fact_group_prefix="canonical_custom",
        carrier_transformation_name=base.carrier_transformation_name,
        terms_transformation_name=base.terms_transformation_name,
        terms_fallback_facts=("source.provider.license", "source.provider.citation"),
        provider_transformation_name=base.provider_transformation_name,
    )
    provenance = build_selected_acquisition_provenance(
        spec,
        _native_identity(),
        _recordings(),
        acquisitions=_acquisitions(),
        source_bindings=_bindings(),
        statements=(),
    )
    assert set(CATALOGUE_FACT_UNIVERSE) <= set(provenance.fact_universe)
    assert "source.station.crs" in provenance.fact_universe
    assert provenance.source_records[0].evidence[0].description == "Captured from https://example.org/stations"
    by_group = {binding.fact_group: binding for binding in provenance.fact_bindings}
    assert by_group["canonical_custom_crs"].transformation is not None
    assert by_group["canonical_custom_crs"].transformation.kind == "absence_marker"
    assert by_group["canonical_custom_terms"].transformation is not None
    assert by_group["canonical_custom_terms"].transformation.external_inputs == (
        ExternalFactReference(source_id="ex_prov", fact="source.provider.license"),
        ExternalFactReference(source_id="ex_prov", fact="source.provider.citation"),
    )
    assert by_group["canonical_custom_provider"].transformation is not None
    assert by_group["canonical_custom_provider"].transformation.kind == "authored_constant"
