"""Shared acquisition-provenance builders for selection-driven offline catalogues."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from rivretrieve._internal.acquisition_provenance import (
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
    complete_transformed_fact_universe,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE


@dataclass(frozen=True, slots=True)
class StatementRequirement:
    """Required source statement kind and whether it must carry a bound fact."""

    kind: str
    require_fact: bool = True


@dataclass(frozen=True, slots=True)
class CanonicalCompletion:
    """Explicit canonical fact completion applied before standard carrier groups."""

    facts: tuple[str, ...]
    transformation: Transformation
    fact_group: str


@dataclass(frozen=True, slots=True)
class SelectedAcquisitionProvenanceSpec:
    """Declarative provenance contract for a selection-driven provider catalogue."""

    provider_id: str
    issuer: str
    evidence_description: str
    carrier_source_facts: Mapping[str, tuple[str, ...]]
    carrier_transformation_name: str
    terms_transformation_name: str
    provider_transformation_name: str
    operator: str | None = None
    fact_group_prefix: str | None = None
    extra_required_facts: tuple[str, ...] = ()
    required_statements: tuple[StatementRequirement, ...] = ()
    forbidden_statement_kinds: tuple[str, ...] = ()
    withheld_facts: tuple[WithheldFact, ...] = ()
    pre_carrier_completions: tuple[CanonicalCompletion, ...] = ()
    terms_source_facts: tuple[str, ...] | None = None
    terms_fallback_facts: tuple[str, ...] = ()


def complete_carrier_fact_groups(
    provenance: AcquisitionProvenance,
    *,
    source_id: str,
    carrier_source_facts: Mapping[str, tuple[str, ...]],
    transformation_name_template: str,
    fact_group_prefix: str,
) -> AcquisitionProvenance:
    """Complete canonical carrier fact groups from their declared source fact sets."""
    for carrier, source_facts in carrier_source_facts.items():
        provenance = complete_transformed_fact_universe(
            provenance,
            tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith(f"{carrier}.")),
            transformation=Transformation(
                name=transformation_name_template.format(carrier=carrier),
                external_inputs=tuple(ExternalFactReference(source_id=source_id, fact=fact) for fact in source_facts),
            ),
            fact_group=f"{fact_group_prefix}_{carrier}",
        )
    return provenance


def build_selected_acquisition_provenance(
    spec: SelectedAcquisitionProvenanceSpec,
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Build closed catalogue acquisition provenance from verified selection inputs."""
    if any(binding.source_id != spec.provider_id or binding.transformation is not None for binding in source_bindings):
        raise ValueError(f"{spec.provider_id} source bindings must directly identify selected acquisitions")

    facts = tuple(fact for binding in source_bindings for fact in binding.facts)
    required = {fact for group in spec.carrier_source_facts.values() for fact in group}
    required.update(spec.extra_required_facts)
    if missing := required - set(facts):
        raise ValueError(f"Missing {spec.provider_id} source facts: {sorted(missing)!r}")

    for forbidden in spec.forbidden_statement_kinds:
        if any(statement.kind == forbidden for statement in statements):
            raise ValueError(f"{spec.provider_id} has no established {forbidden} statement")

    for requirement in spec.required_statements:
        if requirement.require_fact:
            if not any(statement.kind == requirement.kind and statement.fact is not None for statement in statements):
                raise ValueError(f"{spec.provider_id} catalogue requires selected {requirement.kind} evidence")
        elif not any(statement.kind == requirement.kind for statement in statements):
            raise ValueError(f"{spec.provider_id} catalogue requires selected {requirement.kind} statement")

    withheld_fact_names = tuple(fact for item in spec.withheld_facts for fact in item.facts)
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=spec.provider_id,
        native_table=native_identity,
        source_records=(
            SourceRecord(
                source_id=spec.provider_id,
                issuer=spec.issuer,
                operator=spec.operator,
                acquisitions=acquisitions,
                evidence=tuple(
                    EvidenceReference(
                        evidence_id=item.recording_id,
                        description=spec.evidence_description.format(source_url=item.source_url),
                        recording=item,
                    )
                    for item in recordings
                ),
                statements=statements,
            ),
        ),
        fact_bindings=source_bindings,
        fact_universe=(*facts, *withheld_fact_names),
        withheld_facts=spec.withheld_facts,
    )

    for completion in spec.pre_carrier_completions:
        provenance = complete_transformed_fact_universe(
            provenance,
            completion.facts,
            transformation=completion.transformation,
            fact_group=completion.fact_group,
        )

    prefix = spec.fact_group_prefix or f"canonical_{spec.provider_id}"
    provenance = complete_carrier_fact_groups(
        provenance,
        source_id=spec.provider_id,
        carrier_source_facts=spec.carrier_source_facts,
        transformation_name_template=spec.carrier_transformation_name,
        fact_group_prefix=prefix,
    )

    if spec.terms_source_facts is not None:
        term_facts = spec.terms_source_facts
    else:
        term_facts = (
            tuple(statement.fact for statement in statements if statement.fact is not None) or spec.terms_fallback_facts
        )
    provenance = complete_transformed_fact_universe(
        provenance,
        ("provider.license", "provider.citation"),
        transformation=Transformation(
            name=spec.terms_transformation_name,
            external_inputs=tuple(ExternalFactReference(source_id=spec.provider_id, fact=fact) for fact in term_facts),
        ),
        fact_group=f"{prefix}_terms",
    )

    return complete_transformed_fact_universe(
        provenance,
        tuple(fact for fact in CATALOGUE_FACT_UNIVERSE if fact.startswith("provider.")),
        transformation=Transformation(
            name=spec.provider_transformation_name,
            kind="authored_constant",
            external_inputs=(),
        ),
        fact_group=f"{prefix}_provider",
    )
