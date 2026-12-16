from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pypdf import PdfWriter

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    EvidenceReference,
    FactBinding,
    RecordingReference,
    SourceRecord,
    SourceStatement,
    verify_provenance_statement_recordings,
    verify_recorded_statement,
)
from rivretrieve._internal.issues import FatalContractError

_LICENSE = "水文水質データベースをご利用いただく際、掲載しているデータの利用について、許可等は必要ありません。 「公共データ利用規約（第1.0版）」に従い、データをご利用ください。"
_CITATION = "出典： 国土交通省 水文水質データベース （https://www1.river.go.jp/）（○年○月○日に参 照）、PDL1.0（http://www1.river.go.jp/）"


def test_unreadable_pdf_statement_is_a_fatal_contract_error() -> None:
    body = b"not a PDF"
    with pytest.raises(FatalContractError, match="synthetic-unreadable: PDF text cannot be read") as raised:
        verify_recorded_statement(
            recording_name="synthetic-unreadable",
            body=body,
            expected_sha256=hashlib.sha256(body).hexdigest(),
            media_type="application/pdf",
            exact_text="A source statement",
        )
    assert raised.value.__cause__ is not None


def test_absent_statement_in_readable_pdf_is_rejected() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    output = io.BytesIO()
    writer.write(output)
    body = output.getvalue()
    with pytest.raises(FatalContractError, match="synthetic-blank: quotation is absent from recorded bytes"):
        verify_recorded_statement(
            recording_name="synthetic-blank",
            body=body,
            expected_sha256=hashlib.sha256(body).hexdigest(),
            media_type="application/pdf",
            exact_text="A source statement",
        )


@pytest.mark.parametrize(
    "media_type", ("application/xml", "application/xml;charset=UTF-8", "text/xml", "application/atom+xml")
)
def test_xml_statement_matches_element_tail_and_attribute_text(media_type: str) -> None:
    body = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<metadata license="CC-BY 4.0"><rights>Attribution <em/>required</rights>Datenquelle: ehyd.gv.at</metadata>'
    )
    digest = hashlib.sha256(body).hexdigest()
    verify_recorded_statement(
        recording_name="xml-license",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="CC-BY 4.0",
    )
    verify_recorded_statement(
        recording_name="xml-tail",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="Datenquelle: ehyd.gv.at",
    )
    verify_recorded_statement(
        recording_name="xml-text",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="Attribution required",
    )


def test_xml_does_not_concatenate_adjacent_elements_without_space() -> None:
    body = b"<root><a>CC</a><b>BY</b></root>"
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        verify_recorded_statement(
            recording_name="xml-no-concat",
            body=body,
            expected_sha256=hashlib.sha256(body).hexdigest(),
            media_type="application/xml",
            exact_text="CCBY",
        )


def test_malformed_xml_raises_fatal_contract_error_with_cause() -> None:
    body = b"<root><unclosed></root>"
    with pytest.raises(FatalContractError, match="XML text cannot be read") as raised:
        verify_recorded_statement(
            recording_name="xml-malformed",
            body=body,
            expected_sha256=hashlib.sha256(body).hexdigest(),
            media_type="application/xml",
            exact_text="anything",
        )
    assert raised.value.__cause__ is not None


@pytest.mark.parametrize("media_type", ("application/json", "application/json; charset=utf-8", "application/ld+json"))
def test_json_and_json_ld_match_string_values_only(media_type: str) -> None:
    payload = {
        "schema_license_key": "ignored-value",
        "nested": [{"terms": "Creative Commons Attribution 4.0 International"}],
    }
    body = json.dumps(payload).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    verify_recorded_statement(
        recording_name="json-value",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="Creative Commons Attribution 4.0 International",
    )
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        verify_recorded_statement(
            recording_name="json-key",
            body=body,
            expected_sha256=digest,
            media_type=media_type,
            exact_text="schema_license_key",
        )


def test_malformed_json_raises_fatal_contract_error_with_cause() -> None:
    body = b'{"broken": '
    with pytest.raises(FatalContractError, match="JSON text cannot be read") as raised:
        verify_recorded_statement(
            recording_name="json-malformed",
            body=body,
            expected_sha256=hashlib.sha256(body).hexdigest(),
            media_type="application/json",
            exact_text="broken",
        )
    assert raised.value.__cause__ is not None


@pytest.mark.parametrize(
    "media_type", ("text/javascript", "text/plain", "application/javascript", "application/ecmascript")
)
def test_javascript_and_plain_text_preserve_angle_brackets(media_type: str) -> None:
    body = b'const notice = "DL-DE->Zero-2.0 <raw> notice";'
    digest = hashlib.sha256(body).hexdigest()
    verify_recorded_statement(
        recording_name="js-raw",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="DL-DE->Zero-2.0 <raw> notice",
    )
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        verify_recorded_statement(
            recording_name="js-absent",
            body=body,
            expected_sha256=digest,
            media_type=media_type,
            exact_text="DL-DE-Zero-2.0",
        )


@pytest.mark.parametrize("media_type", ("text/html; charset=utf-8", "application/xhtml+xml"))
def test_html_and_xhtml_strip_tags_and_mime_parameters(media_type: str) -> None:
    body = b"<html><body><p>Licensed under <strong>CC-BY 4.0</strong>.</p></body></html>"
    digest = hashlib.sha256(body).hexdigest()
    verify_recorded_statement(
        recording_name="html-ok",
        body=body,
        expected_sha256=digest,
        media_type=media_type,
        exact_text="Licensed under CC-BY 4.0.",
    )
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        verify_recorded_statement(
            recording_name="html-paraphrased",
            body=body,
            expected_sha256=digest,
            media_type=media_type,
            exact_text="Licensed under CC BY 4.0.",
        )


def _statement_provenance(
    *,
    terms_body: bytes,
    exact_text: str,
    terms_path: str = "terms.html",
    envelope_path: str = "inventory.recording.json",
) -> AcquisitionProvenance:
    retrieved = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    terms_rec = RecordingReference(
        recording_id="terms_doc",
        repository_path=terms_path,
        source_url="https://example.org/terms",
        retrieved_at=retrieved,
        media_type="text/html; charset=utf-8",
        sha256=hashlib.sha256(terms_body).hexdigest(),
    )
    envelope_rec = RecordingReference(
        recording_id="inventory_envelope",
        repository_path=envelope_path,
        source_url="https://example.org/inventory",
        retrieved_at=retrieved,
        media_type="application/json",
        sha256="a" * 64,
    )
    return AcquisitionProvenance(
        schema_version=2,
        provider_id="synthetic_provider",
        source_records=(
            SourceRecord(
                source_id="synthetic_provider",
                issuer="Synthetic Agency",
                acquisitions=(
                    AcquisitionRecord(
                        acquisition_id="acq_terms",
                        method="http_request",
                        instant_type="retrieval",
                        description="Terms capture",
                        requested_from=("https://example.org/terms",),
                        retrieved_at_start=retrieved,
                        recording_ids=("terms_doc",),
                    ),
                    AcquisitionRecord(
                        acquisition_id="acq_inventory",
                        method="http_request",
                        instant_type="retrieval",
                        description="Inventory capture",
                        requested_from=("https://example.org/inventory",),
                        retrieved_at_start=retrieved,
                        recording_ids=("inventory_envelope",),
                    ),
                ),
                evidence=(
                    EvidenceReference(evidence_id="ev_terms", description="Terms", recording=terms_rec),
                    EvidenceReference(evidence_id="ev_inv", description="Inventory", recording=envelope_rec),
                ),
                statements=(
                    SourceStatement(
                        kind="license",
                        exact_text=exact_text,
                        recording_id="terms_doc",
                        fact="source.provider.license",
                    ),
                ),
            ),
        ),
        fact_bindings=(
            FactBinding(
                fact_group="terms",
                facts=("source.provider.license",),
                source_id="synthetic_provider",
                acquisition_id="acq_terms",
            ),
            FactBinding(
                fact_group="inventory",
                facts=("source.station.id",),
                source_id="synthetic_provider",
                acquisition_id="acq_inventory",
            ),
        ),
        fact_universe=("source.provider.license", "source.station.id"),
    )


def test_verify_provenance_statement_recordings_checks_only_statement_recordings(tmp_path: Path) -> None:
    terms_body = b"<html><body><p>Published under CC-BY 4.0</p></body></html>"
    (tmp_path / "terms.html").write_bytes(terms_body)
    (tmp_path / "inventory.recording.json").write_bytes(b'{"envelope": true}')

    provenance = _statement_provenance(terms_body=terms_body, exact_text="Published under CC-BY 4.0")
    verify_provenance_statement_recordings(provenance, tmp_path)

    paraphrased = _statement_provenance(terms_body=terms_body, exact_text="Published under CC BY 4.0")
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        verify_provenance_statement_recordings(paraphrased, tmp_path)

    (tmp_path / "terms.html").write_bytes(b"<html><body><p>Tampered</p></body></html>")
    with pytest.raises(FatalContractError, match="digest mismatch"):
        verify_provenance_statement_recordings(provenance, tmp_path)

    (tmp_path / "terms.html").unlink()
    with pytest.raises(FatalContractError, match="cannot be read"):
        verify_provenance_statement_recordings(provenance, tmp_path)


def _verify(retained_evidence_root: Path, stem: str, text: str) -> None:
    meta = json.loads((retained_evidence_root / "tests/test_data" / f"{stem}.json").read_text())
    suffix = ".pdf" if "pdf" in meta["content_type"] else ".html"
    verify_recorded_statement(
        recording_name=stem,
        body=(retained_evidence_root / "tests/test_data" / f"{stem}{suffix}").read_bytes(),
        expected_sha256=meta["sha256"],
        media_type=meta["content_type"],
        exact_text=text,
    )


@pytest.mark.governing(
    "tests/test_data/jp_mlit_terms_licence_euc_jp.html",
    "tests/test_data/jp_mlit_terms_licence_euc_jp.json",
)
def test_euc_jp_source_statement_is_verified_from_recorded_bytes(retained_evidence_root: Path) -> None:
    _verify(retained_evidence_root, "jp_mlit_terms_licence_euc_jp", _LICENSE)


@pytest.mark.governing("tests/test_data/jp_mlit_terms_citation.json", "tests/test_data/jp_mlit_terms_citation.pdf")
def test_pdf_source_statement_is_verified_from_recorded_bytes(retained_evidence_root: Path) -> None:
    _verify(retained_evidence_root, "jp_mlit_terms_citation", _CITATION)


@pytest.mark.governing(
    "tests/test_data/jp_mlit_terms_licence_euc_jp.html",
    "tests/test_data/jp_mlit_terms_licence_euc_jp.json",
)
def test_absent_source_statement_is_rejected_by_recording_name(retained_evidence_root: Path) -> None:
    with pytest.raises(
        FatalContractError,
        match="jp_mlit_terms_licence_euc_jp: quotation is absent from recorded bytes",
    ):
        _verify(retained_evidence_root, "jp_mlit_terms_licence_euc_jp", "この引用は記録に存在しません。")
