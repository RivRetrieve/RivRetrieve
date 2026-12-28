"""record_observations : ProviderDeclaration × stations × products × RequestedWindow × CredentialSources × HttpClient → RecordingEnvelope files   (composition root).

Maintainer entry point that drives one live provider exactly as a public fetch would, with the
engine's own padding, window planning and stop convention, and writes every source exchange the
adapter issued as a v2 recording. It performs network access, file writes and credential reads;
nothing else does.

Usage::

    uv run python -m rivretrieve._internal.record_observations --provider lt_lhmt --station vilniaus-neris-vms \\
        --product discharge_daily_mean --product stage_daily_mean \\
        --start 2020-01-05 --end 2020-01-06 --out-dir tests/test_data --name lt_lhmt_vilnius_2020-01-05_2020-01-06

Declared direct and exchanged credentials are resolved here from the environment or the explicit
``--env-file``. Credential exchange runs below the recorder, so token responses are never recorded.
The existing explicit direct-header options remain supported for maintainer use::

    uv run python -m rivretrieve._internal.record_observations --provider no_nve --station 1.200.0 \\
        --product stage_daily_mean --start 2025-07-10T00:00:00 --end 2025-07-12T00:00:00 \\
        --credential-header X-API-Key --credential-env NVE_API_KEY --credential-origin https://hydapi.nve.no \\
        --env-file .env --out-dir tests/test_data --name no_nve_1.200.0_1000_1440_2025-07-08_2025-07-14

``--env-file`` is consulted only when the environment does not already carry the variable.

Error issues produce a nonzero CLI exit after any safe partial recordings are written.
Warning issues do not prevent recording source responses such as HTTP 404.

One captured exchange is written as ``<name>.recording.json``; several are written as
``<name>_p1.recording.json``, ``<name>_p2.recording.json`` and so on, in send order.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from dotenv import dotenv_values

from rivretrieve._internal.authentication import CredentialExchangeTransport
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import ObservationRequest as EngineObservationRequest
from rivretrieve._internal.engine import RequestedWindow
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError, apply_on_issue
from rivretrieve._internal.observations import ObservationProvenance
from rivretrieve._internal.observations import ObservationRequest as PublicObservationRequest
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration, load_manifest
from rivretrieve._internal.quota import CumulativeWaitBudget, opaque_account_slot, process_quota_coordinator
from rivretrieve._internal.recordings import RecordingEnvelope, RecordingTransport, write_recording
from rivretrieve._internal.request_policy import (
    AuthTier,
    RequestPolicy,
    default_service_policy_for_provider,
    resolve_dotenv,
    resolve_operation_quota_wait_limit,
    resolve_policy_env,
    resolve_service_policy,
)
from rivretrieve._internal.source_series import RestrictionKind, SeriesScope
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    CredentialHeader,
    HttpClient,
    Transport,
    _credential_origin,
    _SystemClock,
    build_publisher_transport,
    close_transport,
)
from rivretrieve._internal.transport import (
    HttpClient as _RealHttpClient,
)


def _resolve_auth_tier(declaration: ProviderDeclaration, *, has_credentials: bool) -> AuthTier:
    if has_credentials or declaration.required_credentials or declaration.credential_exchange is not None:
        return AuthTier.KEYED
    if declaration.optional_credentials:
        return AuthTier.ANONYMOUS
    return AuthTier.PUBLIC


def _derive_credential_names(
    declaration: ProviderDeclaration,
    credentials: tuple[CredentialHeader, ...],
) -> tuple[str, ...]:
    names: list[str] = list(declaration.required_credentials)
    if declaration.credential_exchange is not None:
        for binding in declaration.credential_exchange.credential_headers:
            if binding.variable not in names:
                names.append(binding.variable)
    for binding in declaration.credential_headers:
        binding_origins = {_credential_origin(origin) for origin in binding.origins}
        matched = any(
            cred.name.casefold() == binding.header.casefold() and bool(set(cred.origins) & binding_origins)
            for cred in credentials
        )
        if matched and binding.variable not in names:
            names.append(binding.variable)
    return tuple(names)


def record_observations(
    provider_id: str,
    stations: Sequence[str],
    products: Sequence[str],
    start: str,
    end: str,
    out_dir: Path,
    name: str,
    credentials: tuple[CredentialHeader, ...] = (),
    transport: Transport | None = None,
    *,
    variants: Sequence[str] = (),
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    credential_names: Sequence[str] | None = None,
) -> tuple[Path, ...]:
    """Drive one live provider through a recording transport and write what it exchanged.

    ``transport`` is the live transport to record through; it defaults to a pooled
    policy-bound engine transport. Source selectors come from the declared catalogue or
    explicit ``variants``; an absent inventory does not authorize an upstream default version.
    """
    (declared,) = load_manifest((provider_id,))
    observations = declared.declaration.observations
    if not isinstance(observations, LiveStages):
        raise FatalContractError(f"Provider {provider_id} is not a LiveStages provider; nothing to record")
    dotenv = resolve_dotenv()
    policy_env = resolve_policy_env(os.environ)
    auth_tier = _resolve_auth_tier(declared.declaration, has_credentials=bool(credentials))
    active_credential_names = (
        tuple(credential_names)
        if credential_names is not None
        else _derive_credential_names(declared.declaration, credentials)
    )
    decls = declared.declaration.service_policies or (default_service_policy_for_provider(provider_id),)
    service_policies = {
        decl.service_id: resolve_service_policy(
            decl,
            provider_ids=(provider_id,),
            auth_tier=auth_tier,
            caller_policy=policy,
            max_quota_wait=max_quota_wait,
            env=policy_env,
            dotenv=dotenv,
        )
        for decl in decls
    }
    default_service_id = decls[0].service_id
    coordinator = process_quota_coordinator()
    budget_limit = resolve_operation_quota_wait_limit(
        service_policies.values(),
        max_quota_wait=max_quota_wait,
    )
    resolved_wait_budget = CumulativeWaitBudget(limit_seconds=budget_limit) if wait_budget is None else wait_budget
    public_request = PublicObservationRequest.from_inputs(
        provider_id=provider_id,
        stations=tuple(stations),
        products=tuple(products),
        start=start,
        end=end,
    )
    scope = SeriesScope(
        provider_ids=(provider_id,),
        station_ids=public_request.stations,
        product_ids=public_request.products,
        restriction=RestrictionKind.EXPLICIT if variants else RestrictionKind.ALL,
        variants=tuple(variants),
    )
    artifact = load_packaged_catalogue_artifact(declared.declaration.catalogue, on_issue="raise")
    known_series, inventories = catalogue_series(artifact, scope=scope)
    request = EngineObservationRequest(
        provider_id=public_request.provider_id,
        stations=public_request.stations,
        products=tuple(ProductId(product) for product in public_request.products),
        window=RequestedWindow(start=public_request.start, end=public_request.end),
        scope=scope,
        known_series=known_series,
        inventories=inventories,
    )
    owned_transports: list[Transport] = []
    service_transports: dict[str, Transport] | None = None
    account_key: str | None = None
    if credentials:
        cred_pairs = sorted((c.name, c._value, ",".join(sorted(c.origins))) for c in credentials)
        raw_account = "\0".join(f"{hdr}={val}@{orig}" for hdr, val, orig in cred_pairs)
        account_key = f"sha256:{opaque_account_slot(raw_account)}"
        del raw_account, cred_pairs
    account_keys = dict.fromkeys(service_policies, account_key) if account_key is not None else None
    if transport is None:
        if HttpClient is _RealHttpClient:
            service_transports = {}
            for sid, svc_pol in service_policies.items():
                raw_tr = HttpClient(
                    service_policy=svc_pol,
                    coordinator=coordinator,
                    wait_budget=resolved_wait_budget,
                    account_key=account_key,
                )
                bound_tr: Transport = AuthenticatedTransport(raw_tr, credentials) if credentials else raw_tr
                owned_transports.append(bound_tr)
                service_transports[sid] = RecordingTransport(bound_tr)
            recording_transport = cast_primary_rec = service_transports[default_service_id]
            assert isinstance(cast_primary_rec, RecordingTransport)
        else:
            raw_tr = HttpClient()
            bound_tr = AuthenticatedTransport(raw_tr, credentials) if credentials else raw_tr
            owned_transports.append(bound_tr)
            recording_transport = RecordingTransport(bound_tr)
    else:
        base_tr = AuthenticatedTransport(transport, credentials) if credentials else transport
        recording_transport = RecordingTransport(base_tr)
    del credentials
    try:
        result = drive(
            request,
            observations.stages,
            provenance=ObservationProvenance(source="live", provider_id=public_request.provider_id),
            transport=recording_transport,
            credential_names=active_credential_names,
            service_policies=service_policies,
            service_transports=service_transports,
            default_service_id=default_service_id,
            coordinator=coordinator,
            wait_budget=resolved_wait_budget,
            account_keys=account_keys,
        )
        apply_on_issue(tuple(issue for issue in result.issues if issue.severity == "error"), "raise")
    finally:
        for owned in owned_transports:
            close_transport(owned)
        if service_transports is not None:
            all_recs = tuple(
                env for tr in service_transports.values() if isinstance(tr, RecordingTransport) for env in tr.recordings
            )
        else:
            assert isinstance(recording_transport, RecordingTransport)
            all_recs = recording_transport.recordings
        written = _write(all_recs, out_dir, name)
    return written


def _write(recordings: tuple[RecordingEnvelope, ...], out_dir: Path, name: str) -> tuple[Path, ...]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index, recording in enumerate(recordings, start=1):
        suffix = "" if len(recordings) == 1 else f"_p{index}"
        path = out_dir / f"{name}{suffix}.recording.json"
        write_recording(recording, path)
        paths.append(path)
        print(
            f"{path}: HTTP {recording.status_code} {recording.content_type} at {recording.retrieved_at.isoformat()} "
            f"for {recording.request.describe()}"
        )
    if not recordings:
        print("no observation recording was captured; nothing written")
    return tuple(paths)


def _optional_credential_value(variable: str, environment: Mapping[str, str], env_file: Path | None) -> str | None:
    value: str | None
    if variable in environment:
        value = environment[variable]
    else:
        dotenv = dotenv_values(env_file) if env_file is not None and env_file.is_file() else {}
        file_value = dotenv.get(variable)
        value = file_value if isinstance(file_value, str) else None
    if value is not None and value.strip():
        return value
    return None


def credential_value(variable: str, environment: Mapping[str, str], env_file: Path | None) -> str:
    """Resolve one credential value from the environment, then from an explicit dotenv file."""
    value = _optional_credential_value(variable, environment, env_file)
    if value is not None:
        return value
    location = "the environment" if env_file is None else f"the environment or {env_file}"
    raise FatalContractError(f"credential variable {variable} is not set in {location}")


def _parse_cli_quota_wait(raw: str) -> float:
    text = raw.strip()
    if text.casefold() in {"inf", "unbounded"}:
        return math.inf
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"--max-quota-wait must be a non-negative number, 'inf', or 'unbounded', got {raw!r}"
        ) from exc
    if math.isnan(value) or value < 0.0:
        raise argparse.ArgumentTypeError(
            f"--max-quota-wait must be a non-negative number, 'inf', or 'unbounded', got {raw!r}"
        )
    return 0.0 if value == 0.0 else value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="record-observations",
        description="Record the exact source exchanges one live provider issues for a requested window.",
    )
    parser.add_argument("--provider", required=True, help="Built-in provider id, e.g. lt_lhmt.")
    parser.add_argument("--station", action="append", required=True, help="Station id; repeatable.")
    parser.add_argument(
        "--product", action="append", required=True, help="Internal access-product coordinate; repeatable."
    )
    parser.add_argument(
        "--variant",
        action="append",
        default=[],
        help="Explicit source variant/version selector; repeatable. Otherwise use established catalogue inventory.",
    )
    parser.add_argument("--start", required=True, help="Requested wall-clock start, e.g. 2020-01-05.")
    parser.add_argument("--end", required=True, help="Requested wall-clock end; a bare date means the whole day.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory receiving the recording files.")
    parser.add_argument("--name", required=True, help="File stem, e.g. lt_lhmt_vilnius_2020-01-05_2020-01-06.")
    parser.add_argument("--credential-header", help="Credential header name the source requires, e.g. X-API-Key.")
    parser.add_argument("--credential-env", help="Environment variable holding the credential value.")
    parser.add_argument("--credential-origin", help="Exact origin the credential is scoped to, e.g. https://host.")
    parser.add_argument("--env-file", type=Path, help="Dotenv-style file consulted when the variable is not set.")
    parser.add_argument(
        "--max-quota-wait",
        type=_parse_cli_quota_wait,
        default=None,
        help="Cumulative quota wait allowance in seconds ('inf' or 'unbounded' for no limit).",
    )
    arguments = parser.parse_args(argv)
    credential_options = (arguments.credential_header, arguments.credential_env, arguments.credential_origin)
    if any(option is not None for option in credential_options) and not all(credential_options):
        parser.error("--credential-header, --credential-env and --credential-origin must be given together")
    (declared,) = load_manifest((arguments.provider,))
    declaration = declared.declaration
    if not isinstance(declaration.observations, LiveStages):
        raise FatalContractError(f"Provider {arguments.provider} is not a LiveStages provider; nothing to record")
    exchange = declaration.credential_exchange
    if exchange is not None and any(credential_options):
        parser.error("declared credential exchange cannot be overridden by direct credential options")
    credentials: tuple[CredentialHeader, ...] = ()
    transport: Transport | None = None
    exchange_values: dict[str, str] | None = None
    if all(credential_options):
        value = credential_value(arguments.credential_env, os.environ, arguments.env_file)
        credentials = (CredentialHeader(arguments.credential_header, value, (arguments.credential_origin,)),)
        active_credential_names: tuple[str, ...] = (arguments.credential_env,)
    elif exchange is not None:
        exchange_values = {
            binding.variable: credential_value(binding.variable, os.environ, arguments.env_file)
            for binding in exchange.credential_headers
        }
        active_credential_names = tuple(dict.fromkeys((*declaration.required_credentials, *exchange_values)))
    else:
        credential_values: dict[str, str] = {}
        optional_set = set(declaration.optional_credentials)
        for variable in declaration.required_credentials:
            credential_values[variable] = credential_value(variable, os.environ, arguments.env_file)
        for variable in declaration.optional_credentials:
            optional_val = _optional_credential_value(variable, os.environ, arguments.env_file)
            if optional_val is not None:
                credential_values[variable] = optional_val
        for binding in declaration.credential_headers:
            if binding.variable in credential_values or binding.variable in optional_set:
                continue
            credential_values[binding.variable] = credential_value(binding.variable, os.environ, arguments.env_file)
        credentials = tuple(
            CredentialHeader(binding.header, credential_values[binding.variable], binding.origins)
            for binding in declaration.credential_headers
            if binding.variable in credential_values
        )
        active_credential_names = tuple(credential_values)
        del credential_values
    dotenv = resolve_dotenv(env_file=arguments.env_file)
    policy_env = resolve_policy_env(os.environ)
    auth_tier = _resolve_auth_tier(
        declaration,
        has_credentials=bool(credentials) or exchange is not None or any(credential_options),
    )
    decls = declaration.service_policies or (default_service_policy_for_provider(arguments.provider),)
    resolved_policies = {
        decl.service_id: resolve_service_policy(
            decl,
            provider_ids=(arguments.provider,),
            auth_tier=auth_tier,
            max_quota_wait=arguments.max_quota_wait,
            env=policy_env,
            dotenv=dotenv,
        )
        for decl in decls
    }
    primary_policy = resolved_policies[decls[0].service_id]
    budget_limit = resolve_operation_quota_wait_limit(
        resolved_policies.values(),
        max_quota_wait=arguments.max_quota_wait,
    )
    wait_budget = CumulativeWaitBudget(limit_seconds=budget_limit)
    coordinator = process_quota_coordinator()
    if exchange is not None and exchange_values is not None:
        if HttpClient is _RealHttpClient:
            transport = build_publisher_transport(
                primary_policy,
                credential_values=exchange_values,
                exchange_spec=exchange.spec,
                exchange_bindings=exchange.credential_headers,
                coordinator=coordinator,
                wait_budget=wait_budget,
            )
        else:
            direct_creds = tuple(
                CredentialHeader(binding.header, exchange_values[binding.variable], binding.origins)
                for binding in exchange.credential_headers
            )
            transport = CredentialExchangeTransport(HttpClient(), direct_creds, exchange.spec, _SystemClock())
            del direct_creds
        del exchange_values
    try:
        record_observations(
            arguments.provider,
            arguments.station,
            arguments.product,
            arguments.start,
            arguments.end,
            arguments.out_dir,
            arguments.name,
            credentials,
            transport=transport,
            variants=arguments.variant,
            max_quota_wait=arguments.max_quota_wait,
            wait_budget=wait_budget,
            credential_names=active_credential_names,
        )
    except IssuePolicyError as error:
        for issue in error.issues:
            print(f"recording failed: {issue.message}", file=sys.stderr)
        return 1
    finally:
        if transport is not None:
            close_transport(transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
