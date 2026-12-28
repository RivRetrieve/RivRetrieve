"""Catalogue description : PackagedDescriptor → OfflinePublicJSONLD."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    RecordingReference,
    SourceRecord,
    SourceStatement,
    Transformation,
    WithheldFact,
    verified_provider_terms,
    verified_source_terms,
)
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.issues import FatalContractError, ObservationsUnavailableError
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.registry import UnknownProviderError
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)

_ROOT = Path(__file__).parents[1]
_PROVIDERS = _ROOT / "src/rivretrieve/_internal/providers"


def _synthetic_source_record(
    *,
    source_id: str = "sr.zz.agency",
    issuer: str = "Synthetic Hydrology Agency",
    verification_status: str = "verified_public_recording",
    include_citation: bool = True,
) -> SourceRecord:
    redacted = verification_status == "unverified_private_evidence_required"
    statements = [
        SourceStatement(
            kind="license",
            exact_text=None if redacted else "Synthetic Open Public Licence 1.0",
            recording_id=None if redacted else "terms_rec",
            fact=None if redacted else "source.terms.license",
            verification_status=verification_status,
        )
    ]
    if include_citation:
        statements.append(
            SourceStatement(
                kind="citation",
                exact_text=None if redacted else "Synthetic Hydrology Agency (2026).",
                recording_id=None if redacted else "terms_rec",
                fact=None if redacted else "source.terms.citation",
                verification_status=verification_status,
            )
        )
    return SourceRecord(
        source_id=source_id,
        issuer=issuer,
        evidence=(
            EvidenceReference(
                evidence_id="terms_ev",
                description="Synthetic terms evidence",
                recording=RecordingReference(
                    recording_id="terms_rec",
                    repository_path="maintenance/catalogue/zz_terms/terms.recording.json",
                    source_url="https://example.test/terms",
                    retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                    media_type="text/plain",
                    sha256="d" * 64,
                ),
            ),
        ),
        statements=tuple(statements),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="terms_acq",
                method="http_request",
                instant_type="retrieval",
                description="Synthetic terms acquisition",
                requested_from=("https://example.test/terms",),
                retrieved_at_start=datetime(2026, 1, 1, tzinfo=UTC),
                recording_ids=("terms_rec",),
            ),
        ),
    )


@pytest.mark.parametrize("provider", BUILTIN_PROVIDER_IDS)
def test_describe_returns_the_packaged_document(provider: str) -> None:
    expected = json.loads((_PROVIDERS / provider / "catalogue/croissant.json").read_text())
    assert rr.describe(provider) == expected


@pytest.mark.parametrize("provider", ("missing", "../zz_live", "ZZ_LIVE"))
def test_describe_rejects_unknown_provider(
    provider: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_live(live_hydro_spec("zz_live"))
    with pytest.raises(UnknownProviderError):
        rr.describe(provider)


def test_fetch_carries_exact_verified_source_words(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = live_hydro_spec(
        license_text="Synthetic Public Domain Licence",
        citation_text="Synthetic Hydrology Agency (2026), River Discharge Observations.",
    )
    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_instantaneous",
                    published_id="ts-s1-inst",
                    variant="ts-s1-inst",
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2010, 6, 1, 12, 0),
                            value=420.0,
                            time_zone="+00:00",
                        )
                    ],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(spec, transport=transport)
    result = rr.fetch(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            temporal_support="instantaneous",
        ),
        start="2010-06-01T05:00:00",
        end="2010-06-02T04:59:59",
        on_issue="ignore",
    )
    evidence = load_packaged_catalogue_artifact(mounted.catalogue_dir).acquisition_provenance
    assert evidence is not None
    source = evidence.header.source_records[0]
    expected = {statement.kind: statement.exact_text for statement in source.statements}
    assert result.provenance.license == expected["license"]
    assert result.provenance.citation == expected["citation"]
    assert result.data.height > 0
    assert not any(issue.code.endswith("_not_established") for issue in result.issues)


def test_verified_terms_do_not_combine_issuers_or_rewrite_conflicts() -> None:
    source = _synthetic_source_record()
    assert verified_source_terms(()) == {}
    assert verified_source_terms((source, source.model_copy(update={"issuer": "Another issuer"}))) == {}
    assert verified_source_terms((source, source)) == verified_source_terms((source,))
    statement = source.statements[0].model_copy(update={"exact_text": "Different source words"})
    conflicting = source.model_copy(update={"statements": (statement,)})
    with pytest.raises(FatalContractError, match="Conflicting verified"):
        verified_source_terms((source, conflicting))
    unverified = _synthetic_source_record(
        source_id="sr.zz.unverified",
        verification_status="unverified_private_evidence_required",
    )
    assert verified_source_terms((unverified,)) == {}


def test_provider_terms_do_not_promote_an_explicit_absence_or_unbound_statement() -> None:
    source = _synthetic_source_record()
    bindings = (
        FactBinding(
            fact_group="provider_terms",
            facts=("provider.license", "provider.citation"),
            source_id=None,
            acquisition_id=None,
            transformation=Transformation(
                name="adopt_verified_terms",
                kind="derived_value",
                external_inputs=(
                    ExternalFactReference(source_id=source.source_id, fact="source.terms.license"),
                    ExternalFactReference(source_id=source.source_id, fact="source.terms.citation"),
                ),
            ),
        ),
    )
    withheld = (
        WithheldFact(
            fact_group="provider_terms",
            facts=("provider.license", "provider.citation"),
            reason="no_acquisition_record_established",
        ),
    )
    assert verified_provider_terms((source,), bindings, withheld) == {}
    assert set(verified_source_terms((source,))) == {"license", "citation"}
    assert verified_provider_terms((source,), (), ()) == {}

    license_only = _synthetic_source_record(source_id="sr.zz.license_only", include_citation=False)
    license_bindings = (
        FactBinding(
            fact_group="provider_terms",
            facts=("provider.license",),
            source_id=None,
            acquisition_id=None,
            transformation=Transformation(
                name="adopt_verified_license",
                kind="derived_value",
                external_inputs=(ExternalFactReference(source_id=license_only.source_id, fact="source.terms.license"),),
            ),
        ),
    )
    assert "license" in verified_source_terms((license_only,))
    assert verified_provider_terms((license_only,), license_bindings, ()) == {
        "license": verified_source_terms((license_only,))["license"]
    }


def test_catalogue_only_provider_refuses_observation_retrieval(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    mounted = synthetic_provider.mount_catalogue_only()
    candidates = rr.find(provider=str(mounted.provider_id))
    selection = rr.find(provider=str(mounted.provider_id), station=candidates.known_series[0].station_id)
    with pytest.raises(ObservationsUnavailableError, match="no observations registered"):
        rr.fetch(selection, start="2020-01-01", end="2020-01-02", on_issue="ignore")
