"""Reusable offline mock-archive staging helper for CatalogueBuildPlugin tests."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AuthoredDeclarationInput,
    CodeReference,
    RetainedInputReceipt,
    RetainedInputReference,
    RetainedSupportReference,
)
from rivretrieve._internal.catalogues.native import NativeTable, write_native_table
from rivretrieve._internal.catalogues.plugin import CatalogueBuildPlugin

DEFAULT_ARCHIVE_REPOSITORY = "https://github.com/RivRetrieve/verification-evidence"
DEFAULT_CODE_REVISION = "a" * 40
DEFAULT_ARCHIVE_REVISION = "b" * 40
DEFAULT_MANIFEST_SHA256 = "c" * 64


@dataclass(frozen=True, slots=True)
class StagedFile:
    """One file materialized inside a mock retained-evidence root."""

    consumer_path: str
    path: Path
    sha256: str
    byte_size: int


def sanitize_artifact_id(value: str) -> str:
    """Normalize a recording or path identifier containing slashes into an archive artifact id."""
    cleaned = value.replace("/", "-").replace("\\", "-").strip("-")
    return cleaned or "artifact"


class RetainedArchiveBuilder:
    """Build an offline mock retained-evidence tree, receipt, and optional support references."""

    def __init__(
        self,
        evidence_root: Path,
        provider_id: str,
        *,
        code_revision: str = DEFAULT_CODE_REVISION,
        archive_revision: str = DEFAULT_ARCHIVE_REVISION,
        archive_repository: str = DEFAULT_ARCHIVE_REPOSITORY,
        manifest_sha256: str = DEFAULT_MANIFEST_SHA256,
    ) -> None:
        self.evidence_root = evidence_root
        self.provider_id = provider_id
        self.code_revision = code_revision
        self.archive_revision = archive_revision
        self.archive_repository = archive_repository
        self.manifest_sha256 = manifest_sha256
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self._inputs: list[RetainedInputReference] = []
        self._declarations: list[AuthoredDeclarationInput] = []
        self._support: list[RetainedSupportReference] = []
        self._staged_files: dict[str, StagedFile] = {}

    def write_input(
        self,
        consumer_path: str,
        content: bytes,
        *,
        role: Literal[
            "source_capture",
            "response_recording",
            "derived_input",
            "packaged_snapshot",
            "verification_report",
            "support_note",
        ] = "response_recording",
        artifact_id: str | None = None,
        collection_id: str | None = None,
    ) -> StagedFile:
        target = self.evidence_root / consumer_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        staged = StagedFile(
            consumer_path=consumer_path,
            path=target,
            sha256=digest,
            byte_size=len(content),
        )
        self._staged_files[consumer_path] = staged
        resolved_artifact_id = sanitize_artifact_id(
            artifact_id if artifact_id is not None else Path(consumer_path).stem
        )
        self._inputs = [item for item in self._inputs if item.consumer_path != consumer_path]
        self._inputs.append(
            RetainedInputReference(
                archive_repository=self.archive_repository,
                archive_revision=self.archive_revision,
                collection_id=collection_id or f"{self.provider_id}-mock-v1",
                manifest_sha256=self.manifest_sha256,
                artifact_id=resolved_artifact_id,
                role=role,
                consumer_path=consumer_path,
                sha256=digest,
                byte_size=len(content),
            )
        )
        return staged

    def write_native_table(
        self,
        consumer_path: str,
        table: NativeTable | pl.DataFrame,
        *,
        artifact_id: str = "native-parquet",
        collection_id: str | None = None,
    ) -> StagedFile:
        target = self.evidence_root / consumer_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(table, NativeTable):
            write_native_table(table, target)
        else:
            table.write_parquet(target)
        raw = target.read_bytes()
        return self.write_input(
            consumer_path,
            raw,
            role="derived_input",
            artifact_id=artifact_id,
            collection_id=collection_id or f"{self.provider_id}-native-v1",
        )

    def write_declaration(
        self,
        consumer_path: str,
        content: bytes,
        *,
        archive_repository_path: str,
    ) -> StagedFile:
        target = self.evidence_root / consumer_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        staged = StagedFile(
            consumer_path=consumer_path,
            path=target,
            sha256=digest,
            byte_size=len(content),
        )
        self._staged_files[consumer_path] = staged
        self._declarations = [item for item in self._declarations if item.consumer_path != consumer_path]
        self._declarations.append(
            AuthoredDeclarationInput(
                consumer_path=consumer_path,
                sha256=digest,
                byte_size=len(content),
                declaration=CodeReference(
                    repository=self.archive_repository,
                    revision=self.archive_revision,
                    repository_path=archive_repository_path,
                    symbol=None,
                ),
            )
        )
        return staged

    def write_station_metadata_declaration(self, content: bytes = b'{"reviewed": true}\n') -> StagedFile:
        return self.write_declaration(
            f"maintenance/catalogue/{self.provider_id}/station_metadata.json",
            content,
            archive_repository_path=f"declarations/{self.provider_id}/station_metadata.json",
        )

    def add_support_reference(
        self,
        *,
        verifier_path: str,
        provider_id: str | None = None,
        verification_kind: Literal["full_positive", "archive_member"] = "full_positive",
        sha256: str = "5" * 64,
        byte_size: int = 128,
        artifact_id: str | None = None,
        collection_id: str | None = None,
    ) -> RetainedSupportReference:
        target_provider = provider_id or self.provider_id
        reference = RetainedSupportReference(
            archive_repository=self.archive_repository,
            archive_revision=self.archive_revision,
            collection_id=collection_id or f"{target_provider}-support-v1",
            manifest_sha256=self.manifest_sha256,
            artifact_id=sanitize_artifact_id(artifact_id if artifact_id is not None else Path(verifier_path).stem),
            role="derived_input",
            sha256=sha256,
            byte_size=byte_size,
            provider_id=target_provider,
            verifier_path=verifier_path,
            verification_kind=verification_kind,
        )
        self._support.append(reference)
        return reference

    def stage_provenance_recordings(
        self,
        provenance: AcquisitionProvenance,
        *,
        supporting_input_paths: Sequence[str] = (),
        overrides: Mapping[str, bytes] | None = None,
    ) -> AcquisitionProvenance:
        """Materialize recordings and supporting files for provenance and return a digest-patched copy."""
        override_map = overrides or {}
        statement_texts_by_rec: dict[str, list[str]] = {}
        for source in provenance.source_records:
            for stmt in source.statements:
                if stmt.recording_id is not None and stmt.exact_text is not None:
                    statement_texts_by_rec.setdefault(stmt.recording_id, []).append(stmt.exact_text)

        file_shas: dict[str, str] = {}
        file_sizes: dict[str, int] = {}
        for source in provenance.source_records:
            for ev in source.evidence:
                rpath = ev.recording.repository_path
                if rpath in override_map:
                    content = override_map[rpath]
                else:
                    quotes = statement_texts_by_rec.get(ev.recording.recording_id, [])
                    if quotes:
                        content = ("<html><body>" + " ".join(quotes) + "</body></html>").encode("utf-8")
                    elif rpath in self._staged_files:
                        content = self._staged_files[rpath].path.read_bytes()
                    else:
                        content = b"mock-recording-" + rpath.encode("utf-8")
                staged = self.write_input(
                    rpath,
                    content,
                    role="response_recording",
                    artifact_id=ev.recording.recording_id,
                )
                file_shas[rpath] = staged.sha256
                file_sizes[rpath] = staged.byte_size

        for rpath in supporting_input_paths:
            if rpath in self._staged_files and rpath not in override_map:
                existing = self._staged_files[rpath]
                file_shas[rpath] = existing.sha256
                file_sizes[rpath] = existing.byte_size
                continue
            content = override_map.get(rpath, b"mock-support-" + rpath.encode("utf-8"))
            staged = self.write_input(rpath, content, role="response_recording")
            file_shas[rpath] = staged.sha256
            file_sizes[rpath] = staged.byte_size

        file_by_name = {Path(path).name: path for path in file_shas}

        def _patch_acquisition(acq):
            if acq.material is None:
                return acq
            matched = (
                acq.material.filename if acq.material.filename in file_shas else file_by_name.get(acq.material.filename)
            )
            if matched is None:
                return acq
            return acq.model_copy(
                update={
                    "material": acq.material.model_copy(
                        update={"sha256": file_shas[matched], "byte_count": file_sizes[matched]}
                    )
                }
            )

        patched_sources = tuple(
            source.model_copy(
                update={
                    "acquisitions": tuple(_patch_acquisition(acq) for acq in source.acquisitions),
                    "evidence": tuple(
                        ev.model_copy(
                            update={
                                "recording": ev.recording.model_copy(
                                    update={"sha256": file_shas[ev.recording.repository_path]}
                                )
                            }
                        )
                        for ev in source.evidence
                    ),
                }
            )
            for source in provenance.source_records
        )
        return provenance.model_copy(update={"source_records": patched_sources})

    def build_receipt(self) -> RetainedInputReceipt:
        return RetainedInputReceipt(
            schema_version=3,
            code_revision=self.code_revision,
            declaration_revision=self.code_revision,
            archive_code_revision=self.archive_revision,
            inputs=tuple(self._inputs),
            declaration_inputs=tuple(self._declarations),
            support_inputs=tuple(self._support),
        )

    def write_receipt(self, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(self.build_receipt().model_dump_json(), encoding="utf-8")
        return destination

    def stage_native_only_handoff(
        self,
        plugin: CatalogueBuildPlugin,
        out_dir: Path,
        *,
        receipt_path: Path,
        selection: str | None = None,
    ) -> Path:
        """Run --native-only through run_catalogue_cli and return the written native.parquet path."""
        from rivretrieve._internal.catalogues.cli import run_catalogue_cli

        self.write_receipt(receipt_path)
        argv = [
            "--evidence-root",
            str(self.evidence_root),
            "--input-receipt",
            str(receipt_path),
            "--native-only",
            "--out",
            str(out_dir),
        ]
        if selection is not None:
            argv.extend(["--selection", selection])
        exit_code = run_catalogue_cli(plugin, argv)
        if exit_code != 0:
            raise AssertionError(f"--native-only failed with exit code {exit_code}")
        return out_dir / "native.parquet"
