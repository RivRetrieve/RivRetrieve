"""Resolve explicit retained members into catalogue build support at composition."""

from __future__ import annotations

import hashlib
import json
import lzma
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    RecordingReference,
    RetainedInputReceipt,
    RetainedInputUse,
    RetainedSupportUse,
)
from rivretrieve._internal.issues import FatalContractError

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.native import NativeTable
    from rivretrieve._internal.request_policy import PublisherServicePolicy

_PUBLIC_REPOSITORY = "https://github.com/RivRetrieve/RivRetrieve"
_GIT_REVISION_RE = re.compile(r"^[0-9a-f]{40}$")


def require_selection_native_revision(selection: Mapping[str, object], *, provider: str) -> str:
    """Validate and return the 40-character lowercase hex native_revision from a catalogue selection."""
    value = selection.get("native_revision")
    if not isinstance(value, str) or _GIT_REVISION_RE.fullmatch(value) is None:
        raise FatalContractError(
            f"{provider} selection requires native_revision as a 40-character lowercase hexadecimal Git revision"
        )
    return value


def _archive_identity(reference: ArchiveMemberReference) -> ArchiveMemberReference:
    return ArchiveMemberReference.model_validate(
        {name: getattr(reference, name) for name in ArchiveMemberReference.model_fields}
    )


def verify_retained_input_files(receipt: RetainedInputReceipt, evidence_root: Path) -> None:
    """Verify exact composed bytes without treating this handoff as archive authority."""
    root = evidence_root.resolve(strict=True)
    for reference in (*receipt.inputs, *receipt.declaration_inputs):
        path = (root / reference.consumer_path).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise FatalContractError("Retained catalogue input escapes its explicit root")
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        if path.stat().st_size != reference.byte_size or digest != reference.sha256:
            raise FatalContractError("Retained catalogue input differs from its resolved archive identity")


def select_catalogue_build_inputs(
    provenance: AcquisitionProvenance,
    receipt: RetainedInputReceipt,
    native_acquisition_ids: Sequence[str],
    declaration_locations: Sequence[tuple[str, str | None]],
    *,
    recording_artifact_sha256: Mapping[str, str] | None = None,
    supporting_inputs: Mapping[str, Sequence[str]] | None = None,
    build_code_reference: tuple[str, str] | None = None,
) -> CatalogueBuildInputs:
    """Select native materialisation and exact recordings from explicit archived members.

    The native acquisition declaration identifies existing historical source facts
    represented by the native table. Its use does not certify missing originals.
    Recording paths are historical public consumer identities, resolved only in
    the supplied receipt. No source checkout or archive inventory is searched.
    """
    if receipt.code_revision != receipt.declaration_revision:
        raise FatalContractError("This build requires explicitly selected declarations at the executed code revision")
    native = provenance.native_table
    if native is None:
        raise FatalContractError("Catalogue publication requires an established native input identity")
    selected = {item.consumer_path: item for item in receipt.inputs}
    try:
        native_reference = selected[native.repository_path]
    except KeyError:
        raise FatalContractError("Selected archive inputs omit the declared native table") from None
    if native_reference.sha256 != native.sha256 or (
        native.byte_size is not None and native_reference.byte_size != native.byte_size
    ):
        raise FatalContractError("Selected native member differs from the historical native identity")
    known = {
        acquisition.acquisition_id
        for source in provenance.source_records
        for acquisition in source.acquisitions
        if acquisition.method != "runtime_http_request"
    }
    if not native_acquisition_ids or not set(native_acquisition_ids) <= known:
        raise FatalContractError("Native materialisation acquisition declaration does not resolve")
    native_facts = tuple(
        fact
        for binding in provenance.fact_bindings
        if binding.transformation is None and binding.acquisition_id in native_acquisition_ids
        for fact in binding.facts
    )
    if not native_facts:
        raise FatalContractError("Native materialisation has no explicit source fact support")
    uses = [RetainedInputUse(reference=_archive_identity(native_reference), usage="native_table", facts=native_facts)]
    facts_by_acquisition: dict[tuple[str, str], list[str]] = defaultdict(list)
    for binding in provenance.fact_bindings:
        if binding.source_id is not None and binding.acquisition_id is not None:
            facts_by_acquisition[(binding.source_id, binding.acquisition_id)].extend(binding.facts)
    recording_facts: dict[str, list[str]] = defaultdict(list)
    for source in provenance.source_records:
        recordings = {item.recording.recording_id: item.recording for item in source.evidence}
        for acquisition in source.acquisitions:
            facts = facts_by_acquisition[(source.source_id, acquisition.acquisition_id)]
            if not facts:
                continue
            for recording_id in acquisition.recording_ids:
                recording = recordings[recording_id]
                try:
                    reference = selected[recording.repository_path]
                except KeyError:
                    raise FatalContractError("Selected archive inputs omit a declared source recording") from None
                # A retained recording envelope and its decoded publisher body
                # have separate identities. An explicit matching material record
                # identifies the envelope; never replace the recorded body digest.
                material = acquisition.material
                envelope = material is not None and material.filename in {
                    recording.repository_path,
                    Path(recording.repository_path).name,
                }
                expected_sha256 = material.sha256 if envelope and material is not None else recording.sha256
                if recording_artifact_sha256 is not None and recording.repository_path in recording_artifact_sha256:
                    expected_sha256 = recording_artifact_sha256[recording.repository_path]
                if reference.sha256 != expected_sha256 or (
                    envelope and material is not None and reference.byte_size != material.byte_count
                ):
                    raise FatalContractError("Selected recording member differs from its historical byte identity")
                recording_facts[recording.repository_path].extend(facts)
    for path, facts in sorted(recording_facts.items()):
        uses.append(
            RetainedInputUse(
                reference=_archive_identity(selected[path]), usage="recording", facts=tuple(dict.fromkeys(facts))
            )
        )
    for path, supported_facts in (supporting_inputs or {}).items():
        try:
            reference = selected[path]
        except KeyError:
            raise FatalContractError("Selected archive inputs omit an explicit supporting declaration") from None
        uses.append(
            RetainedInputUse(
                reference=_archive_identity(reference), usage="reviewed_support", facts=tuple(supported_facts)
            )
        )
    grouped: dict[tuple[ArchiveMemberReference, str], RetainedInputUse] = {}
    for use in uses:
        key = (use.reference, use.usage)
        previous = grouped.get(key)
        grouped[key] = RetainedInputUse(
            reference=use.reference,
            usage=use.usage,
            facts=tuple(dict.fromkeys((*(previous.facts if previous else ()), *use.facts))),
        )
    uses = list(grouped.values())
    provider_path = f"src/rivretrieve/_internal/providers/{provenance.provider_id}"

    def code(path: str, symbol: str | None, revision: str) -> CodeReference:
        return CodeReference(repository=_PUBLIC_REPOSITORY, revision=revision, repository_path=path, symbol=symbol)

    authored = {item.consumer_path: item.declaration for item in receipt.declaration_inputs}
    declarations = []
    for path, symbol in declaration_locations:
        if path.startswith("src/"):
            declarations.append(code(path, symbol, receipt.declaration_revision))
        else:
            try:
                declaration = authored[path]
            except KeyError:
                raise FatalContractError("Selected inputs omit a required reviewed declaration") from None
            if symbol is not None:
                raise FatalContractError("Authored evidence inputs must identify whole declaration files")
            declarations.append(declaration)
    build_path, build_symbol = (
        build_code_reference
        if build_code_reference is not None
        else (provider_path + "/generate_catalogue.py", "write_catalogue")
    )
    return CatalogueBuildInputs(
        build=code(build_path, build_symbol, receipt.code_revision),
        declarations=tuple(declarations),
        inputs=tuple(uses),
    )


def select_catalogue_support(
    provenance: AcquisitionProvenance,
    receipt: RetainedInputReceipt,
    *,
    family: str,
    locations: Mapping[str, Sequence[str]],
    verifier_location: tuple[str, str],
) -> tuple[RetainedSupportUse, ...]:
    """Link explicit reviewed ledger locators to already verified archive support.

    No support body is opened here. The receipt supplies only members from
    successful complete governing checks. A nested archive selector identifies
    an inner source material, never an independently manifested archive member.
    """
    available = {item.verifier_path: item for item in receipt.support_inputs if item.provider_id == family}
    acquisitions = {}
    facts = defaultdict(list)
    for source in provenance.source_records:
        for acquisition in source.acquisitions:
            if acquisition.acquisition_id in locations:
                if acquisition.acquisition_id in acquisitions:
                    raise FatalContractError("A support locator has ambiguous source acquisition ownership")
                acquisitions[acquisition.acquisition_id] = acquisition
    for binding in provenance.fact_bindings:
        if binding.acquisition_id in locations:
            facts[binding.acquisition_id].extend(binding.facts)
    if set(locations) != set(acquisitions) or any(not facts[key] for key in locations):
        raise FatalContractError("A support locator does not resolve an existing acquired source fact")
    verifier = CodeReference(
        repository="https://github.com/RivRetrieve/verification-evidence",
        revision=receipt.archive_code_revision,
        repository_path=verifier_location[0],
        symbol=verifier_location[1],
    )
    result = []
    for acquisition_id, locators in locations.items():
        acquisition = acquisitions[acquisition_id]
        if acquisition.method == "runtime_http_request" or not locators:
            raise FatalContractError("Reviewed support must name retained material for a historical acquisition")
        for locator in dict.fromkeys(locators):
            outer, separator, inner = locator.partition("!")
            if separator and (not inner or "!" in inner):
                raise FatalContractError("Invalid nested source material selector")
            try:
                selected = available[outer]
            except KeyError:
                raise FatalContractError(
                    "Complete governing support omits a required reviewed ledger locator"
                ) from None
            material = acquisition.material
            if separator:
                if material is None or material.filename != locator:
                    raise FatalContractError("Nested support differs from the recorded inner material identity")
            elif (
                material is not None
                and material.filename in {outer, Path(outer).name}
                and (material.sha256 != selected.sha256 or material.byte_count != selected.byte_size)
            ):
                raise FatalContractError("Selected support differs from the historical source material")
            reference = ArchiveMemberReference.model_validate(
                {name: getattr(selected, name) for name in ArchiveMemberReference.model_fields}
            )
            result.append(
                RetainedSupportUse(
                    reference=reference,
                    facts=tuple(dict.fromkeys(facts[acquisition_id])),
                    member_selector=inner if separator else None,
                    verification_kind=selected.verification_kind,
                    verifier=verifier,
                )
            )
    return tuple(result)


def verify_recording_envelopes(
    provenance: AcquisitionProvenance,
    receipt: RetainedInputReceipt,
    evidence_root: Path,
) -> dict[str, str]:
    """Keep archived recording-envelope bytes distinct from their publisher body.

    Historical references can identify decoded RecordingEnvelope content. When
    that digest differs from the selected archive member, verify both exact
    identities before exposing the outer artifact as retained support.
    """
    from rivretrieve._internal.recordings import read_recording

    selected = {item.consumer_path: item for item in receipt.inputs}
    identities = {}
    for source in provenance.source_records:
        for evidence in source.evidence:
            recording = evidence.recording
            reference = selected.get(recording.repository_path)
            if reference is None or reference.sha256 == recording.sha256:
                continue
            established_envelopes = (
                acquisition.material
                for acquisition in source.acquisitions
                if recording.recording_id in acquisition.recording_ids and acquisition.material is not None
            )
            if any(
                material.filename in {recording.repository_path, Path(recording.repository_path).name}
                and material.sha256 == reference.sha256
                and material.byte_count == reference.byte_size
                for material in established_envelopes
            ):
                continue
            subset = receipt.model_copy(update={"inputs": (reference,), "support_inputs": ()})
            verify_retained_input_files(subset, evidence_root)
            try:
                envelope = read_recording(evidence_root / reference.consumer_path)
            except (ValueError, OSError, FatalContractError):
                raise FatalContractError(
                    "Selected recording is neither the exact source body nor its declared envelope"
                ) from None
            if (
                envelope.sha256 != recording.sha256
                or envelope.retrieved_at != recording.retrieved_at
                or envelope.request.url != recording.source_url
            ):
                raise FatalContractError(
                    "Selected recording envelope differs from the historical source body or acquisition"
                )
            identities[reference.consumer_path] = reference.sha256
    return identities


def guard_catalogue_output_dir(
    output: Path,
    evidence_root: Path,
    *,
    allow_empty_existing: bool = False,
) -> Path:
    """Validate that a catalogue output directory is new, outside Git checkouts, and separate from evidence."""
    resolved_out = output.resolve()
    resolved_root = evidence_root.resolve(strict=True)
    if any((parent / ".git").exists() for parent in (resolved_out, *resolved_out.parents)):
        raise FatalContractError("Catalogue outputs must be outside source checkouts")
    if resolved_out.is_relative_to(resolved_root) or resolved_root.is_relative_to(resolved_out):
        raise FatalContractError("Catalogue output must be a new path separate from retained inputs")
    if resolved_out.exists() and (not allow_empty_existing or not resolved_out.is_dir() or any(resolved_out.iterdir())):
        raise FatalContractError("Catalogue output must be a new path separate from retained inputs")
    return resolved_out


def read_verified_input_bytes(
    evidence_root: Path,
    consumer_path: str,
    *,
    input_receipt: RetainedInputReceipt,
    expected_sha256: str | None = None,
    label: str = "retained catalogue input",
) -> bytes:
    """Verify and read one selected retained input member from ``evidence_root``."""
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    member = selected.get(consumer_path)
    if member is None:
        raise FatalContractError(f"Selected {label} omits {consumer_path!r}")
    if expected_sha256 is not None and member.sha256 != expected_sha256:
        raise FatalContractError(f"Selected {label} digest mismatch for {consumer_path!r}")
    subset = input_receipt.model_copy(update={"inputs": (member,), "declaration_inputs": (), "support_inputs": ()})
    verify_retained_input_files(subset, evidence_root)
    return (evidence_root / consumer_path).read_bytes()


def read_original_recording(
    evidence_root: Path,
    reference: RecordingReference,
    *,
    input_receipt: RetainedInputReceipt,
    label: str = "retained recording",
) -> bytes:
    """Verify and read one retained recording referenced by ``reference``."""
    return read_verified_input_bytes(
        evidence_root,
        reference.repository_path,
        input_receipt=input_receipt,
        expected_sha256=reference.sha256,
        label=label,
    )


def read_selection_document(
    evidence_root: Path,
    selection_path: str,
    *,
    input_receipt: RetainedInputReceipt,
    label: str = "selection",
) -> dict[str, Any]:
    """Verify and decode a selected declaration JSON document containing ``captures``."""
    declarations = {item.consumer_path for item in input_receipt.declaration_inputs}
    if selection_path not in declarations:
        raise FatalContractError(f"Selected {label} declaration omits {selection_path!r}")
    verify_retained_input_files(input_receipt, evidence_root)
    selection = json.loads((evidence_root / selection_path).read_bytes())
    if not isinstance(selection, dict) or not isinstance(selection.get("captures"), list):
        raise FatalContractError(f"Selected {label} declaration must be a JSON object with a captures list")
    return selection


def selected_supporting_inputs_from_captures(
    provenance: AcquisitionProvenance,
    captures: Sequence[Mapping[str, Any]],
    *,
    require_receipt: bool = True,
) -> dict[str, tuple[str, ...]]:
    """Map capture receipt consumer paths to the provenance facts bound to their recordings."""
    receipt_by_body = {
        str(capture["body"]): str(capture["receipt"]) for capture in captures if require_receipt or "receipt" in capture
    }
    facts_by_acquisition: dict[tuple[str, str], list[str]] = defaultdict(list)
    for binding in provenance.fact_bindings:
        if binding.source_id is not None and binding.acquisition_id is not None:
            facts_by_acquisition[(binding.source_id, binding.acquisition_id)].extend(binding.facts)
    supporting: dict[str, list[str]] = defaultdict(list)
    for source in provenance.source_records:
        recordings = {item.recording.recording_id: item.recording for item in source.evidence}
        for acquisition in source.acquisitions:
            facts = facts_by_acquisition[(source.source_id, acquisition.acquisition_id)]
            if not facts:
                continue
            for recording_id in acquisition.recording_ids:
                receipt_path = receipt_by_body.get(recordings[recording_id].repository_path)
                if receipt_path is not None:
                    supporting[receipt_path].extend(facts)
    return {path: tuple(dict.fromkeys(facts)) for path, facts in sorted(supporting.items())}


def _encode_native_value(value: object, datetime_format: Literal["iso_us", "iso_default", "utc_strftime"]) -> object:
    if isinstance(value, datetime):
        if datetime_format == "utc_strftime":
            return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if datetime_format == "iso_default":
            return value.isoformat().replace("+00:00", "Z")
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return value


def native_table_content_digest(
    native_table: NativeTable,
    *,
    sort_by: str | None = None,
    wrap_columns: bool = True,
    datetime_format: Literal["iso_us", "iso_default", "utc_strftime"] = "iso_us",
    allow_nan: bool = False,
) -> str:
    """Compute a deterministic SHA-256 content digest for a native station table."""
    frame = native_table.data.sort(sort_by) if sort_by is not None else native_table.data
    rows = [[_encode_native_value(value, datetime_format) for value in row] for row in frame.iter_rows()]
    payload: object = {"columns": list(frame.columns), "rows": rows} if wrap_columns else rows
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=allow_nan,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def read_fixture_json[T: (dict, list)](
    path: Path,
    *,
    expected_type: type[T],
    allow_xz: bool = False,
    label: str = "catalogue metadata",
) -> T:
    """Read and validate a local JSON fixture file (optionally XZ-compressed)."""
    try:
        raw = path.read_bytes()
        if allow_xz and path.suffix == ".xz":
            raw = lzma.decompress(raw)
        payload = json.loads(raw)
    except OSError as exc:
        raise FatalContractError(f"Unable to read {label} fixture: {path}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError, lzma.LZMAError) as exc:
        raise FatalContractError(f"{label} fixture is not valid JSON: {path}") from exc
    if not isinstance(payload, expected_type):
        raise FatalContractError(f"{label} fixture must contain a JSON {expected_type.__name__}")
    return payload


def read_live_json[T: (dict, list)](
    url: str,
    *,
    policy: PublisherServicePolicy,
    provider_id: str,
    expected_type: type[T],
    label: str | None = None,
) -> T:
    """Fetch and validate a live JSON payload through the governed publisher transport."""
    from rivretrieve._internal.request_policy import resolve_service_policy
    from rivretrieve._internal.transport import (
        HttpMethod,
        TransportFailure,
        TransportRequest,
        build_publisher_transport,
        close_transport,
    )

    name = label or f"{provider_id} metadata"
    transport = build_publisher_transport(resolve_service_policy(policy, provider_ids=(provider_id,)))
    try:
        response = transport.send(TransportRequest(method=HttpMethod.GET, url=url))
        if response.status_code < 200 or response.status_code >= 300:
            raise FatalContractError(f"{name} live request failed with HTTP {response.status_code}")
        payload = json.loads(response.content.decode("utf-8"))
    except TransportFailure as exc:
        if exc.status_code is not None:
            raise FatalContractError(f"{name} live request failed with HTTP {exc.status_code}") from exc
        raise FatalContractError(f"{name} live request failed") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"{name} live response is not valid JSON") from exc
    finally:
        close_transport(transport)
    if not isinstance(payload, expected_type):
        raise FatalContractError(f"{name} live response must contain a JSON {expected_type.__name__}")
    return payload


def _decode_json_strict_keys(raw: bytes) -> object:
    def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key!r}")
            result[key] = value
        return result

    return json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicates)


def verify_terminal_http_receipt(
    receipt_bytes: bytes,
    body: bytes,
    *,
    source_url: str,
    media_type_prefix: str | None = None,
    media_type_exact: str | None = None,
    expected_document: Mapping[str, object] | None = None,
    expected_body_file: str | None = None,
    reject_duplicate_keys: bool = False,
    require_utf8_body: bool = False,
    error_message: str = "Retained HTTP receipt violates its acquisition identity",
) -> tuple[dict[str, Any], datetime, str]:
    """Verify a single-hop terminal HTTP 200 receipt against its retained body bytes."""
    try:
        receipt = _decode_json_strict_keys(receipt_bytes) if reject_duplicate_keys else json.loads(receipt_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise FatalContractError(error_message) from exc
    if not isinstance(receipt, dict):
        raise FatalContractError(error_message)
    if expected_document is not None and receipt.get("document") != expected_document:
        raise FatalContractError(error_message)
    hops = receipt.get("hops")
    if (
        receipt.get("fresh_acquisition") is not True
        or receipt.get("stopped") != "terminal_response"
        or not isinstance(hops, list)
        or len(hops) != 1
        or not isinstance(hops[0], dict)
    ):
        raise FatalContractError(error_message)
    hop = hops[0]
    if (
        type(hop.get("hop")) is not int
        or hop["hop"] != 0
        or type(hop.get("status")) is not int
        or hop["status"] != 200
        or hop.get("requested_url") != source_url
        or hop.get("executed_url") != source_url
        or (expected_body_file is not None and hop.get("body_file") != expected_body_file)
        or hop.get("sha256") != hashlib.sha256(body).hexdigest()
        or type(hop.get("byte_size")) is not int
        or hop["byte_size"] != len(body)
    ):
        raise FatalContractError(error_message)
    headers = hop.get("headers")
    if not isinstance(headers, dict):
        raise FatalContractError(error_message)
    content_types = [value for key, value in headers.items() if isinstance(key, str) and key.lower() == "content-type"]
    if len(content_types) != 1 or not isinstance(content_types[0], str):
        raise FatalContractError(error_message)
    content_type = content_types[0]
    if media_type_prefix is not None and not content_type.lower().startswith(media_type_prefix):
        raise FatalContractError(error_message)
    if media_type_exact is not None and content_type.split(";")[0].strip().lower() != media_type_exact:
        raise FatalContractError(error_message)
    received_raw = hop.get("body_received_at")
    if not isinstance(received_raw, str):
        raise FatalContractError(error_message)
    try:
        received_at = datetime.fromisoformat(received_raw)
    except ValueError as exc:
        raise FatalContractError(error_message) from exc
    if received_at.tzinfo is None or received_at.utcoffset() is None:
        raise FatalContractError(error_message)
    if require_utf8_body:
        try:
            body.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise FatalContractError(error_message) from exc
    return receipt, received_at, content_type
