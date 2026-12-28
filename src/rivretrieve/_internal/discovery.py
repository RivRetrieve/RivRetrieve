"""public retrieval : Selection × WindowInputs × CacheMode × CredentialSources → ObservationResult(s); provider discovery : ProviderDeclarations × CredentialSources → ProviderAccessFrame; station metadata : Selection → StationMetadataFrame."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import TYPE_CHECKING, cast

import polars as pl
from dotenv import dotenv_values
from platformdirs import user_cache_dir

from rivretrieve._internal.authentication import CredentialExchangeTransport, process_token_cache
from rivretrieve._internal.issues import FatalContractError, Issue, MissingCredentialError, apply_on_issue
from rivretrieve._internal.observations import ObservationRequest, ObservationResult, ReceiptMode, Receipts
from rivretrieve._internal.primitives import CacheMode
from rivretrieve._internal.quota import (
    CumulativeWaitBudget,
    QuotaCoordinator,
    opaque_account_slot,
    process_quota_coordinator,
)
from rivretrieve._internal.registry import UnknownProviderError, _ProviderHandle, _registry
from rivretrieve._internal.request_policy import (
    AuthTier,
    EffectivePolicy,
    EffectiveServicePolicy,
    PublisherServicePolicy,
    RequestPolicy,
    default_service_policy_for_provider,
    resolve_dotenv,
    resolve_operation_quota_wait_limit,
    resolve_policy_env,
    resolve_service_policy,
)
from rivretrieve._internal.selection import _as_frame as _selection_as_frame
from rivretrieve._internal.selection import _EmptyReason, _require_selection, _Selection
from rivretrieve._internal.selection import _find as _selection_find
from rivretrieve._internal.selection import _from_frame as _selection_from_frame
from rivretrieve._internal.selection import _pick as _selection_pick
from rivretrieve._internal.selection import _station_frame as _selection_station_frame
from rivretrieve._internal.selection import _station_keys as _selection_station_keys
from rivretrieve._internal.source_annotations import (
    CANONICAL_OBSERVATION_SORT_PREFIX,
    AnnotationBundle,
    AnnotationSelection,
    with_annotations,
)
from rivretrieve._internal.source_series import SeriesScope, SourceSeries
from rivretrieve._internal.station_map import StationMap
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import (
    AuthenticatedTransport,
    AuthenticationCapability,
    CredentialHeader,
    HttpClient,
    Transport,
    _SystemClock,
    close_transport,
)
from rivretrieve._internal.transport import (
    HttpClient as _RealHttpClient,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.artifact import CatalogueEvidence
    from rivretrieve._internal.engine import FetchWindow
    from rivretrieve._internal.primitives import OnIssue
    from rivretrieve._internal.providers.registration import PublicArchiveAccess

_DEFAULT_PROVIDER_REGISTRATION_ENABLED = True


def describe(provider: str) -> dict[str, object]:
    """Read one provider's packaged Croissant JSON-LD descriptor offline.

    Parameters
    ----------
    provider : str
        Built-in provider identifier.

    Returns
    -------
    dict[str, object]
        Parsed descriptor with catalogue file identities, extraction rules,
        evidence relations and recorded absences. This is not an observation
        descriptor or a live inventory.

    Raises
    ------
    UnknownProviderError
        If provider is not registered.
    FatalContractError
        If the JSON document is not an object.
    OSError
        If the packaged descriptor cannot be read.
    json.JSONDecodeError
        If its JSON is malformed.
    """
    _ensure_default_providers_registered()
    return _registry.get(provider)._catalogue_store.read_descriptor()


def providers() -> pl.DataFrame:
    """List registered providers and local credential readiness.

    Returns
    -------
    polars.DataFrame
        Columns are ``provider_id`` (String), ``required_credentials``
        (List(String)), ``optional_credentials`` (List(String)), and ``access``
        (String). Rows are sorted by ``provider_id``. ``access`` is ``"open"``
        when no credentials are declared, ``"ready"`` or
        ``"missing <variable names>"`` when required credentials are declared,
        and ``"open (anonymous)"`` or ``"open (keyed)"`` when only optional
        credentials are declared. Calling ``providers()`` checks local
        presence only and does not test source access.

    Raises
    ------
    FatalContractError
        If a shipped declaration cannot be loaded.

    Notes
    -----
    Reads credential names from declarations and values from the process
    environment or the working directory ``.env`` file. A present environment
    variable takes precedence, including a blank value. Values are not returned.
    No source request is made.
    """
    _ensure_default_providers_registered()
    resolved = _resolve_credentials(_registry.list_provider_ids(), require_all=False)
    rows = []
    for record in _registry.iter_records():
        required = record.handle.required_credentials
        optional = record.handle.optional_credentials
        present = resolved[record.provider_id]
        if required:
            missing = tuple(name for name in required if name not in present)
            access = f"missing {', '.join(missing)}" if missing else "ready"
        elif optional:
            access = "open (keyed)" if any(name in present for name in optional) else "open (anonymous)"
        else:
            access = "open"
        rows.append((str(record.provider_id), list(required), list(optional), access))
    return pl.DataFrame(
        rows,
        schema={
            "provider_id": pl.Utf8,
            "required_credentials": pl.List(pl.Utf8),
            "optional_credentials": pl.List(pl.Utf8),
            "access": pl.Utf8,
        },
        orient="row",
    )


def policy(
    provider: str | None = None,
    *,
    policy: RequestPolicy | None = None,
    max_quota_wait: float | None = None,
    auth_tier: AuthTier | str | None = None,
) -> EffectivePolicy:
    """Inspect effective publisher request policies without issuing network requests.

    Parameters
    ----------
    provider : str or None, default None
        Built-in provider identifier. None inspects all registered providers.
    policy : RequestPolicy or None, optional
        Caller operational preferences and explicit account quota allowances to apply.
    max_quota_wait : float or None, optional
        Cumulative quota wait allowance in seconds for this inspection.
        ``None`` inherits from ``policy``, environment variables, or the
        provider recommendation (which defaults to unbounded). Pass ``math.inf``
        to force unbounded waiting over a lower finite cap.
    auth_tier : AuthTier or str or None, optional
        Explicit access tier (for example ``"anonymous"`` or ``"keyed"``). When omitted,
        tiers are inferred from credential declarations and presence without exposing values.

    Returns
    -------
    EffectivePolicy
        Effective settings, active quota rules, authorities, units, scopes, and
        the process-local coordination guarantee statement.
    """
    _ensure_default_providers_registered()
    if provider is not None:
        handle = _registry.get(provider)
        handles = (handle,)
    else:
        handles = tuple(record.handle for record in _registry.iter_records())

    explicit_tier = AuthTier(auth_tier) if isinstance(auth_tier, str) else auth_tier
    provider_ids = [str(handle.provider_id) for handle in handles]
    resolved_creds = _resolve_credentials(provider_ids, require_all=False)
    present_cred_names = {pid: frozenset(values) for pid, values in resolved_creds.items()}
    del resolved_creds
    dotenv = resolve_dotenv()
    policy_env = resolve_policy_env(os.environ)

    grouped: dict[str, tuple[list[str], object, AuthTier]] = {}
    for handle in handles:
        pid = str(handle.provider_id)
        if explicit_tier is not None:
            tier = explicit_tier
        elif handle.required_credentials:
            tier = (
                AuthTier.KEYED
                if all(name in present_cred_names[pid] for name in handle.required_credentials)
                else AuthTier.ALL
            )
        elif handle.optional_credentials:
            tier = (
                AuthTier.KEYED
                if any(name in present_cred_names[pid] for name in handle.optional_credentials)
                else AuthTier.ANONYMOUS
            )
        else:
            tier = AuthTier.PUBLIC
        declarations = handle.service_policies or (default_service_policy_for_provider(pid),)
        for decl in declarations:
            entry = grouped.get(decl.service_id)
            if entry is None:
                grouped[decl.service_id] = ([pid], decl, tier)
            else:
                entry[0].append(pid)
                if explicit_tier is None and entry[2] is not tier:
                    grouped[decl.service_id] = (entry[0], entry[1], AuthTier.ALL)

    services: list[EffectiveServicePolicy] = []
    for _sid, (pids, decl, tier) in grouped.items():
        services.append(
            resolve_service_policy(
                cast(PublisherServicePolicy, decl),
                provider_ids=tuple(pids),
                auth_tier=tier,
                caller_policy=policy,
                max_quota_wait=max_quota_wait,
                env=policy_env,
                dotenv=dotenv,
            )
        )
    return EffectivePolicy(services=tuple(services))


def find(
    *,
    provider: str | None = None,
    station: str | None = None,
    quantity: str | None = None,
    frequency: str | None = None,
    statistic: str | None = None,
    temporal_support: str | None = None,
    day_definition: str | None = None,
    timestamp_anchor: str | None = None,
    time_zone: str | None = None,
    vertical_reference: str | None = None,
    vertical_datum: str | None = None,
    variant: str | None = None,
    series_id: str | None = None,
    on_issue: OnIssue = "warn",
) -> _Selection:
    """Search the packaged catalogues for source series that match the given filters.

    ``find`` scans the packaged columnar catalogues offline without contacting
    observation services, reading credentials, using the observation cache, or
    parsing archival ``provenance.json`` tables. Physical filters are pushed
    down during Parquet scanning so only matching series are retained, while
    unrestricted selections keep all known series for the selected scope and
    can still include matching series that a source response reveals later.
    Call ``provenance(provider)`` when full Profile 3 provenance is needed.

    Parameters
    ----------
    provider : str or None, default None
        Provider identifier, such as ``"usgs_nwis"``. None searches every
        built-in provider. ``providers()`` lists the identifiers.
    station : str or None, default None
        Station identifier as the provider publishes it. Keep identifiers as
        strings so leading zeros survive. Without ``provider``, the station is
        searched in every provider that lists it.
    quantity, frequency, statistic, temporal_support, day_definition, timestamp_anchor, time_zone, vertical_reference, vertical_datum : str or None, default None
        Exact, case-sensitive filters on established physical facts. Quantity
        and statistic must use the supported query values listed in the API
        reference's "Supported physical query values" table. Frequency accepts
        ISO 8601 duration strings in the three supported families
        (elapsed ``PT...H/M/S``, calendar ``P...W/D``, and calendar ``P...Y/M``),
        canonicalizing equivalent spellings within a family such as ``PT60M``
        to ``PT1H`` or ``P7D`` to ``P1W``. Unsupported values raise ValueError;
        legacy aliases such as ``"daily"`` and cross-family conversions are
        rejected. A fact that is unknown never matches an explicit filter.
        Supported values with no known matches return an empty selection.
    variant, series_id : str or None, default None
        Explicit source restriction. ``variant`` matches the source's variant
        name or its published identifier. ``series_id`` matches RivRetrieve's
        internal source-series identifier, as shown by ``series``. Other
        versions of the series are never substituted.
    on_issue : {"warn", "raise", "ignore"}, default "warn"
        Handling of warning and error issues found during selection. See
        ``fetch`` for the meaning of each policy.

    Returns
    -------
    selection
        A selection to pass to ``pick``, ``series``, ``fetch``,
        ``fetch_by_provider``, ``metadata``, ``map`` or ``to_bundle``.
        It cannot be changed in place. Inspect its source series with
        ``series(selection)``.

    Raises
    ------
    UnknownProviderError
        If ``provider`` is not a built-in provider.
    UnknownStationError
        If ``station`` is not listed by the selected providers.
    ValueError
        If quantity, frequency or statistic is unsupported, ``on_issue`` is invalid,
        or ``provider``, ``station``, ``variant`` or ``series_id`` is an empty string.
        Unsupported physical filters raise regardless of ``on_issue``.
    IssuePolicyError
        If ``on_issue="raise"`` and selection produced a warning issue.

    Notes
    -----
    Two issue codes can be recorded on the selection's ``issues`` for an
    explicit ``variant`` or ``series_id`` that matches no known series.
    ``selection.no_match`` means the packaged evidence establishes that nothing
    matches. ``selection.unresolved_inventory`` means the catalogue cannot tell
    whether the source publishes that series. RivRetrieve still requests an
    unresolved restriction during ``fetch``. Supported physical filters that match
    nothing produce an empty selection without an issue. ``fetch`` refuses such a
    selection with ``EmptySelectionError``, including the combined physical filters
    and whether the inventory establishes absence or leaves availability unresolved.

    The packaged catalogue is a snapshot. It does not establish that every
    listed series has observations for a particular period.
    """
    _ensure_default_providers_registered()
    _validate_issue_policy(on_issue)
    return _selection_find(
        _registry.iter_records(),
        provider=provider,
        station=station,
        quantity=quantity,
        frequency=frequency,
        statistic=statistic,
        temporal_support=temporal_support,
        day_definition=day_definition,
        timestamp_anchor=timestamp_anchor,
        time_zone=time_zone,
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        variant=variant,
        series_id=series_id,
        on_issue=on_issue,
    )


def pick(
    selection: _Selection | ObservationResult,
    *,
    provider: str | Sequence[str] | None = None,
    station: str | Sequence[str] | None = None,
    quantity: str | None = None,
    frequency: str | None = None,
    statistic: str | None = None,
    temporal_support: str | None = None,
    day_definition: str | None = None,
    timestamp_anchor: str | None = None,
    time_zone: str | None = None,
    vertical_reference: str | None = None,
    vertical_datum: str | None = None,
    variant: str | Sequence[str] | None = None,
    series_id: str | Sequence[str] | None = None,
    on_issue: OnIssue = "warn",
) -> _Selection | ObservationResult:
    """Filter a selection or a fetched result without contacting a source.

    Filters combine with the filters already held by ``selection``. A filter
    that conflicts with an existing one, such as a different quantity, leaves an
    empty selection or an empty result view.

    Parameters
    ----------
    selection : selection or ObservationResult
        Selection from ``find``, ``pick`` or ``from_bundle``, or a result from
        ``fetch``, ``fetch_by_provider``, ``pick`` or ``from_bundle``.
    provider, station, variant, series_id : str, sequence of str, or None, default None
        One identifier or a list of identifiers. A list keeps series matching
        any of its values. ``variant`` and ``series_id`` have the same meaning
        as in ``find``.
    quantity, frequency, statistic, temporal_support, day_definition, timestamp_anchor, time_zone, vertical_reference, vertical_datum : str or None, default None
        Exact, case-sensitive filters on established physical facts, as in ``find``.
        Quantity, frequency and statistic follow the same library-wide rules
        and ISO 8601 duration canonicalization, including when filtering a
        fetched result.
    on_issue : {"warn", "raise", "ignore"}, default "warn"
        Handling of warning and error issues relevant to the narrowed selection
        or view. See ``fetch`` for the meaning of each policy.

    Returns
    -------
    selection or ObservationResult
        The same kind of value as ``selection``.

        For a selection, the result is a new selection with the combined filters.
        Findings about explicit ``variant`` or ``series_id`` restrictions are
        recalculated for the narrowed request. Other selection issues are kept.

        For a result, the returned result keeps only observation rows whose
        series and fact segment match the combined filters. ``view_scope`` holds
        the combined filters and ``scope`` still holds the original request.
        Provenance, receipts, source-series definitions, inventories and
        outcomes are unchanged, so they can describe series and rows outside
        the view. ``issues`` keeps every original issue and adds any selection
        findings for the view. ``on_issue`` acts only on the issues relevant to
        the view.

    Raises
    ------
    TypeError
        If ``selection`` is neither a selection nor an observation result.
    UnknownProviderError
        If ``selection`` is a selection and a requested provider is not registered.
    UnknownStationError
        If ``selection`` is a selection and a requested station is not listed
        for its providers. Unknown identifiers applied to a result leave an
        empty view instead.
    ValueError
        If quantity, frequency or statistic is unsupported, ``on_issue`` is invalid,
        or an identifier filter is an empty string. Unsupported physical filters
        raise regardless of ``on_issue``.
    IssuePolicyError
        If ``on_issue="raise"`` and a relevant warning or error issue exists.
    """
    from rivretrieve._internal.selection import _intersect_scope, _selection_scope

    _validate_issue_policy(on_issue)
    filters = {
        "provider": provider,
        "station": station,
        "quantity": quantity,
        "frequency": frequency,
        "statistic": statistic,
        "temporal_support": temporal_support,
        "day_definition": day_definition,
        "timestamp_anchor": timestamp_anchor,
        "time_zone": time_zone,
        "vertical_reference": vertical_reference,
        "vertical_datum": vertical_datum,
        "variant": variant,
        "series_id": series_id,
    }
    if isinstance(selection, ObservationResult):
        scope = _intersect_scope(selection.view_scope or selection.scope, _selection_scope(**filters))
        pairs = [
            (item.series_id, facts.facts_id)
            for item in selection.source_series
            if scope.matches(item)
            for facts in item.facts
            if scope.matches_facts(facts)
        ]
        predicate = (
            pl.any_horizontal(
                [
                    (pl.col("series_id") == identifier) & (pl.col("facts_id") == facts_id)
                    for identifier, facts_id in pairs
                ]
            )
            if pairs
            else pl.lit(False)
        )
        selected = _Selection(scope=scope, known_series=selection.source_series, inventories=selection.inventories)
        from rivretrieve._internal.selection import _with_selection_diagnostics

        selected = _with_selection_diagnostics(selected, "ignore")
        current_issues = _selection_issues_for_result(selected, selection)
        mask = selection.data.select(predicate.alias("_keep"))["_keep"]
        keep_indices = [idx for idx, keep in enumerate(mask.to_list()) if keep]
        old_to_new = {old: new for new, old in enumerate(keep_indices)}
        result = ObservationResult(
            data=selection.data.filter(mask),
            provenance=selection.provenance,
            receipts=selection.receipts,
            source_series=selection.source_series,
            inventories=selection.inventories,
            outcomes=selection.outcomes,
            supporting_outcomes=selection.supporting_outcomes,
            scope=selection.scope,
            view_scope=scope,
            issues=(*selection.issues, *current_issues),
        )
        if not selection._annotations.is_empty:
            narrowed_annotations = selection._annotations.narrow(
                old_to_new=old_to_new,
                allowed_series_facts=set(pairs),
                allowed_series_ids={sid for sid, _ in pairs},
            )
            result = with_annotations(result, narrowed_annotations)
        historical_issues = tuple(issue for issue in selection.issues if _issue_applies_to_view(issue, result))
        apply_on_issue((*historical_issues, *current_issues), on_issue)
        return result
    return _selection_pick(_registry.iter_records(), selection, on_issue=on_issue, **filters)


def _issue_applies_to_view(issue: Issue, result: ObservationResult) -> bool:
    """Report only view-relevant findings while retaining original acquisition history."""
    from rivretrieve._internal.selection import _intersect_scope, _selection_scope
    from rivretrieve._internal.source_series import RequestedSelector, RestrictionKind, ScopeState, SeriesScope

    scope = result.view_scope or result.scope
    if scope.state is ScopeState.EMPTY:
        return False
    if scope.provider_ids and str(result.provenance.provider_id) not in scope.provider_ids:
        return False
    if issue.provider_id is not None and scope.provider_ids and issue.provider_id not in scope.provider_ids:
        return False
    details = issue.details or {}
    for field, allowed in (("station_id", scope.station_ids), ("product_id", scope.product_ids)):
        if allowed and isinstance(details.get(field), str) and details[field] not in allowed:
            return False
    raw_selector = details.get("requested_selector")
    if raw_selector is not None:
        selector = RequestedSelector.model_validate(raw_selector)
        if selector.kind == "variant":
            scope = _intersect_scope(scope, _selection_scope(variant=selector.value))
        else:
            scope = _intersect_scope(scope, _selection_scope(series_id=selector.value))
    recorded_scope = details.get("scope")
    if issue.code.startswith("selection.") and isinstance(recorded_scope, dict):
        scope = _intersect_scope(scope, SeriesScope.model_validate(recorded_scope))
    if scope.state is ScopeState.EMPTY:
        return False
    inventory_scope = details.get("inventory_scope")
    if (
        issue.code == "source.inventory_unresolved"
        and inventory_scope is not None
        and all(details.get(field) is None for field in ("series_id", "requested_selector", "outcome_id"))
    ):
        acquired = SeriesScope.model_validate(inventory_scope)
        if acquired.restriction is RestrictionKind.ALL:
            scope = _intersect_scope(scope, acquired)
            if scope.state is ScopeState.EMPTY:
                return False
            if scope.series_ids:
                definitions = {item.series_id: item for item in result.source_series}
                coordinates = acquired.model_copy(update={"predicates": ()})
                local_ids = tuple(
                    identifier
                    for identifier in scope.series_ids
                    if identifier not in definitions or coordinates.matches(definitions[identifier])
                )
                if not local_ids:
                    return False
                scope = scope.model_copy(update={"series_ids": local_ids})
            if _finite_view_members_represented(scope, result):
                return False
    identity_scope = scope.model_copy(update={"predicates": ()})

    def could_match(definition: SourceSeries) -> bool:
        return identity_scope.matches(definition) and any(
            all(
                getattr(facts, predicate.field).state.value != "known"
                or getattr(facts, predicate.field).value == predicate.value
                for predicate in scope.predicates
            )
            for facts in definition.facts
        )

    definitions = {item.series_id: item for item in result.source_series}
    identifier = details.get("series_id")
    if isinstance(identifier, str) and identifier in definitions:
        return could_match(definitions[identifier])
    if scope.series_ids and all(identifier in definitions for identifier in scope.series_ids):
        return any(could_match(definitions[identifier]) for identifier in scope.series_ids)
    # A finding with no narrower source attribution remains relevant to the request.
    return True


def _finite_view_members_represented(scope: SeriesScope, result: ObservationResult) -> bool:
    """Positive per-member retrieval evidence does not assert exhaustive inventory."""
    from rivretrieve._internal.source_series import OutcomeStatus, RestrictionKind, ScopeState

    if scope.state is ScopeState.EMPTY or scope.restriction is not RestrictionKind.EXPLICIT:
        return False
    members = tuple(
        scope.model_copy(update={field: (value,)})
        for field in ("variants", "series_ids")
        for value in getattr(scope, field)
    )
    if not members:
        return False
    definitions = {item.series_id: item for item in result.source_series}

    def represented(member: SeriesScope) -> bool:
        for outcome in result.outcomes:
            if outcome.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY):
                continue
            definition = definitions.get(outcome.series_id) if outcome.series_id is not None else None
            if definition is None or not member.matches(definition):
                continue
            if any(facts.facts_id in outcome.facts_ids and member.matches_facts(facts) for facts in definition.facts):
                return True
        return False

    return all(represented(member) for member in members)


def annotations(value: ObservationResult | _Selection, *, schema: str | None = None) -> pl.DataFrame:
    """Inspect attached source-annotation schemas or read one schema table.

    Parameters
    ----------
    value : ObservationResult or selection
        Result or selection whose source annotations to inspect.
    schema : str or None, default None
        When ``None``, return the eight-column field catalog across all active
        observation and series schemas. When a schema identifier is given, return
        that schema's direct table without cross-route null padding.

    Returns
    -------
    polars.DataFrame
        Either the eight-column annotation field catalog
        ``(scope, schema, name, dtype, row_count, unmeasured_count, description, reference_url)``
        or the requested schema's direct table, including ``measured=False``
        unmeasured slots for observation-scope schemas.

    Raises
    ------
    TypeError
        If ``value`` is neither an ``ObservationResult`` nor a selection.
    ValueError
        If ``schema`` is given and no matching annotation schema is attached.
    """
    if isinstance(value, ObservationResult):
        bundle = value._annotations
    else:
        _require_selection(value)
        bundle = (
            value.series_annotations
            if isinstance(value.series_annotations, AnnotationBundle)
            else AnnotationBundle.empty()
        )
    if schema is None:
        return bundle.catalog_frame()
    return bundle.schema_table(schema)


def series(value: _Selection | ObservationResult, *, annotations: AnnotationSelection = False) -> pl.DataFrame:
    """Describe each source series in a selection or result as a table.

    Parameters
    ----------
    value : selection or ObservationResult
        A selection from ``find``, ``pick`` or ``from_bundle``, or a fetched
        result. For a selection, rows describe the source series known from packaged
        evidence before retrieval. For a result, rows describe the series known
        after retrieval, including series first identified in the source
        response, together with their retrieval outcomes.
    annotations : bool, str, or sequence of str, default False
        Non-identity series-scope annotation attributes to join by ``series_id``.
        Observation-scope fields belong on ``ObservationResult.to_polars``.

    Returns
    -------
    polars.DataFrame
        One row per source series and physical-fact segment that matches the
        selection or view, plus any requested series-scope annotation columns. The base schema is shown under "Series
        inspection frame" in the API reference. Rows sort by ``provider_id``,
        ``station_id``, ``product_id``, ``series_id`` and ``facts_id``.

        Columns form these groups:

        - Identity: ``provider_id``, ``station_id``, ``product_id`` (an internal
          access route), ``series_id`` and ``facts_id`` join rows to
          observations and outcomes. ``identity_namespace``, ``published_id``,
          ``description``, ``identity_origin`` (``catalogue``, ``response`` or
          ``mapping``), ``identity_evidence`` and ``variant`` preserve the
          agency's own identity. A null ``description`` means no
          description was recorded for the series.
        - Request: ``requested_variants`` and ``requested_series_ids`` repeat
          explicit restrictions. ``requested_selector_kind`` and
          ``requested_selector_value`` are filled only on rows for an outcome
          that has no concrete series identity.
        - Matching and admission: ``physical_match`` is ``matched``,
          ``not_matched`` or ``unestablished``. ``admission`` is ``supported``
          when established quantity and unit facts allow numeric rows,
          otherwise ``unsupported`` with ``admission_reason``.
        - Units: ``source_unit`` with ``source_unit_state`` and
          ``source_unit_evidence``, ``normalized_unit``, and ``unit``, the
          harmonised unit of returned values (m3/s, m or degC). ``unit`` is null
          for unsupported series.
        - Physical facts: ``quantity``, ``frequency``, ``statistic``,
          ``temporal_support``, ``day_definition``, ``timestamp_anchor``,
          ``time_zone``, ``vertical_reference`` and ``vertical_datum``. Each has
          a ``<fact>_state`` column (``known``, ``source_silent`` or
          ``not_established``) and a ``<fact>_evidence`` list. The value is
          null unless the state is ``known``.
        - Inventory: ``inventory_ids``, ``inventory_scope`` and
          ``inventory_windows`` (JSON text), ``inventory_vintage`` (ISO
          acquisition time or catalogue check date) and ``inventory_status``
          (``complete``, ``incomplete`` or ``unresolved``). Inventory describes
          what is known about which series exist. It is not observation
          coverage.
        - Outcomes: ``outcomes`` (statuses such as ``success``, ``empty`` or
          ``failed``), ``outcome_windows`` (JSON text) and ``outcome_reasons``.
          These lists are empty for a selection.

        For a result, a series with a ``failed``, ``unsupported`` or
        ``unresolved`` outcome keeps its row even if it lies outside the
        physical filters. An outcome without a concrete series identity adds a
        row with null identity and fact columns and ``physical_match`` set to
        ``unestablished``.

    Raises
    ------
    TypeError
        If ``value`` is neither a selection nor an observation result.
    ValueError
        If a requested annotation field is unknown or collides across schemas.

    Notes
    -----
    A row with ``admission`` equal to ``unsupported`` is still listed. Retrieval
    returns no numeric observation rows for such a series.
    """
    from rivretrieve._internal.selection import _series_frame

    if isinstance(value, ObservationResult):
        frame = _series_frame(
            value.source_series,
            value.view_scope or value.scope,
            value.inventories,
            value.outcomes,
            provider_id=str(value.provenance.provider_id),
        )
        return value._annotations.join_series_columns(frame, annotations)
    return _selection_as_frame(value, annotations=annotations)


def as_frame(selection: _Selection, *, annotations: AnnotationSelection = False) -> pl.DataFrame:
    """Return the source-series table for a selection, the same table as ``series``.

    Selecting rows from the table does not change the selection. Pass chosen
    identifiers back to ``pick`` instead. Use ``to_bundle`` to save a selection
    without losing information.

    Parameters
    ----------
    selection : selection
        Selection created by ``find``, ``pick`` or ``from_bundle``.
    annotations : bool, str, or sequence of str, default False
        Non-identity series-scope annotation attributes to join by ``series_id``.
        Observation-scope fields belong on ``ObservationResult.to_polars``.

    Raises
    ------
    TypeError
        If ``selection`` is not a selection. Use ``series`` for a result.
    """
    return _selection_as_frame(selection, annotations=annotations)


def from_frame(frame: pl.DataFrame) -> _Selection:
    """Refuse to rebuild a selection from a table; use ``from_bundle`` instead.

    Every call raises ``ValueError``. An inspection frame omits request intent,
    inventory state and evidence, so it cannot be turned back into a selection.
    Use ``to_bundle`` and ``from_bundle`` to save and restore a selection.

    Raises
    ------
    ValueError
        Always.
    """
    return _selection_from_frame((), frame)


def to_bundle(value: _Selection | ObservationResult, *, include_provenance: bool = False) -> bytes:
    """Save a selection or result as bytes that ``from_bundle`` can restore.

    Parameters
    ----------
    value : selection or ObservationResult
        Selection from ``find``, ``pick`` or ``from_bundle``, or a result to
        export, including a result view from ``pick``.
    include_provenance : bool, default False
        When ``True``, embed each referenced provider's packaged Profile 3
        ``provenance.json`` and five ``provenance_*.parquet`` relation tables in
        the bundle so ``bundle_provenance`` can inspect them offline. Fails
        explicitly if packaged provenance is unavailable.

    Returns
    -------
    bytes
        ZIP archive in bundle format version 6. Write the bytes to a file to
        keep them. A selection bundle stores its request intent, issues,
        catalogue provenance fingerprint and empty-selection reason in
        ``manifest.json``, plus Parquet tables for source series, physical
        facts, inventories and station locations. A result bundle also holds
        the observation rows as Parquet, any source annotations, the outcomes,
        the view scope, provenance and any retained receipt bytes.

    Raises
    ------
    TypeError
        If ``value`` is neither a selection nor an observation result, or
        ``include_provenance`` is not a bool.
    FatalContractError
        If ``include_provenance=True`` is requested when packaged provenance
        cannot be loaded for a referenced provider.
    """
    from rivretrieve._internal.export_bundle import encode_bundle

    return encode_bundle(value, include_provenance=include_provenance)


def from_bundle(content: bytes) -> _Selection | ObservationResult:
    """Restore a selection or result saved by ``to_bundle``.

    Parameters
    ----------
    content : bytes
        Bytes produced by ``to_bundle``.

    Returns
    -------
    selection or ObservationResult
        The kind of value that was exported. Identities, physical facts,
        inventories, issues and, for results, observations, annotations,
        outcomes, provenance and receipts come from the bundle. The current
        packaged catalogue is not consulted, and embedded archival provenance
        tables are not decoded eagerly (use ``bundle_provenance`` when needed).

    Raises
    ------
    TypeError
        If ``content`` is not ``bytes``.
    ValueError
        If the bytes are not a bundle, the bundle version is not 6, or its
        contents fail validation. Bundles from other format versions must be
        exported again or re-fetched.
    ObservationDataSchemaError
        If a result bundle's observation rows contradict its source-series
        definitions or the observation frame schema, its outcomes contradict
        those definitions, or its receipt provider differs from its
        provenance provider.
    """
    from rivretrieve._internal.export_bundle import decode_bundle

    return decode_bundle(content)


def provenance(provider: str) -> CatalogueEvidence:
    """Load and validate one built-in provider's packaged Profile 3 provenance offline.

    Parameters
    ----------
    provider : str
        Built-in provider identifier.

    Returns
    -------
    CatalogueEvidence
        Validated Profile 3 catalogue evidence header, normalized relation
        tables and recorded withholding/absence markers.

    Raises
    ------
    UnknownProviderError
        If ``provider`` is not in the built-in manifest.
    FatalContractError
        If packaged provenance files, SHA-256 digests, DAG closure,
        row-locator checks or ``provider.json`` term parity fail validation.
    """
    from hashlib import sha256

    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    _ensure_default_providers_registered()
    store = _registry.get(provider)._catalogue_store
    catalogue_dir = store.catalogue_path
    if catalogue_dir is None:
        artifact = store.load_full_artifact()
        if artifact.acquisition_provenance is None:
            raise FatalContractError(f"Provider {provider} catalogue does not carry packaged provenance")
        return artifact.acquisition_provenance
    artifact = load_packaged_catalogue_artifact(catalogue_dir, on_issue="raise")
    if artifact.acquisition_provenance is None:
        raise FatalContractError(f"Provider {provider} catalogue does not carry packaged provenance")
    prov_path = catalogue_dir / "provenance.json"
    if not prov_path.is_file():
        raise FatalContractError(f"Provider {provider} catalogue does not carry packaged provenance")
    format_doc = json.loads((catalogue_dir / "format.json").read_bytes())
    expected_sha = format_doc.get("provenance_sha256")
    actual_sha = sha256(prov_path.read_bytes()).hexdigest()
    if expected_sha != actual_sha:
        raise FatalContractError(f"Provider {provider} format.json provenance_sha256 does not match provenance.json")
    return artifact.acquisition_provenance


def bundle_provenance(content: bytes) -> dict[str, CatalogueEvidence]:
    """Extract and validate archived Profile 3 catalogue provenance from bundle bytes.

    Parameters
    ----------
    content : bytes
        Bundle bytes produced by ``to_bundle``.

    Returns
    -------
    dict[str, CatalogueEvidence]
        Mapping from provider identifier to validated ``CatalogueEvidence`` for
        each provider whose archival provenance was embedded with
        ``include_provenance=True``, or ``{}`` when exported without
        provenance.

    Raises
    ------
    TypeError
        If ``content`` is not ``bytes``.
    ValueError
        If the bundle format is invalid, its version is unsupported or embedded
        provenance fails digest, schema or DAG closure validation.
    """
    from rivretrieve._internal.export_bundle import extract_bundle_provenance

    return extract_bundle_provenance(content)


def _validate_issue_policy(on_issue: OnIssue) -> None:
    if on_issue not in ("raise", "warn", "ignore"):
        raise ValueError("on_issue must be raise, warn or ignore")


def _catalogue_dir_for_provider(provider: str) -> Path:
    _ensure_default_providers_registered()
    catalogue_path = _registry.get(provider)._catalogue_store.catalogue_path
    if catalogue_path is None:
        raise FatalContractError(f"Packaged catalogue directory is unavailable for provider {provider!r}")
    return catalogue_path


def _catalogue_format_version(catalogue: object, provider: str) -> int:
    from rivretrieve._internal.catalogues.artifact import CATALOGUE_FORMAT_VERSION

    fmt_target = cast("Path", catalogue).joinpath("format.json")
    if isinstance(fmt_target, Path) and fmt_target.is_symlink():
        raise FatalContractError(f"Catalogue files cannot be symlinks: {fmt_target}")
    try:
        raw = fmt_target.read_bytes()
        doc = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise FatalContractError(f"Unsupported catalogue format for {provider!r}; rebuild catalogue") from exc
    version = doc.get("catalogue_format_version") if isinstance(doc, dict) else None
    if type(version) is not int or version != CATALOGUE_FORMAT_VERSION:
        raise FatalContractError(f"Unsupported catalogue format version {version!r} for {provider!r}")
    return version


def _read_v4_metadata_catalog(provider: str, catalogue: object) -> list[dict[str, object]]:
    from rivretrieve._internal.station_metadata import (
        METADATA_FIELD_CATALOG_FILENAME,
        metadata_fields_frame_from_catalog,
    )

    target = cast("Path", catalogue).joinpath(METADATA_FIELD_CATALOG_FILENAME)
    if isinstance(target, Path) and target.is_symlink():
        raise FatalContractError(f"Catalogue files cannot be symlinks: {target}")
    try:
        payload = target.read_bytes()
        catalog = json.loads(payload.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"Invalid metadata field catalog for {provider!r}") from exc
    if not isinstance(catalog, list):
        raise FatalContractError(f"Metadata field catalog for {provider!r} must be a JSON array")
    fields_df = metadata_fields_frame_from_catalog(catalog)
    if fields_df.height and set(fields_df["provider_id"].to_list()) != {provider}:
        raise FatalContractError(f"Metadata field catalog provider_id mismatch for {provider!r}")
    return catalog


def _normalize_metadata_extra(extra: bool | str | Sequence[str]) -> tuple[bool, tuple[str, ...] | None]:
    if isinstance(extra, bool):
        return extra, None
    if isinstance(extra, str):
        return True, (extra,)
    if isinstance(extra, Sequence) and not isinstance(extra, (bytes, bytearray)):
        names: list[str] = []
        seen: set[str] = set()
        for item in extra:
            if not isinstance(item, str):
                raise TypeError("extra sequence must contain only column-name strings")
            if item not in seen:
                seen.add(item)
                names.append(item)
        return bool(names), tuple(names)
    raise TypeError("extra must be a bool, str, or sequence of str column names")


def _resolve_provider_extra_columns(
    provider: str,
    fields_df: pl.DataFrame,
    include_extra: bool,
    requested: tuple[str, ...] | None,
) -> tuple[str, ...]:
    if not include_extra:
        return ()
    exposed = fields_df.filter(pl.col("in_extra"))["column"].to_list() if fields_df.height else []
    if requested is None:
        return tuple(exposed)
    exposed_set = set(exposed)
    lossless_by_name: dict[str, str] = {}
    if fields_df.height:
        for row in fields_df.filter(~pl.col("in_extra")).iter_rows(named=True):
            if row["core_column"] is not None:
                lossless_by_name[str(row["column"])] = str(row["core_column"])
                lossless_by_name[str(row["source_field"])] = str(row["core_column"])
    resolved: list[str] = []
    for name in requested:
        if name in exposed_set:
            resolved.append(name)
        elif name in lossless_by_name:
            raise ValueError(
                f"Field {name!r} for provider {provider!r} is already represented losslessly in core column {lossless_by_name[name]!r}"
            )
        else:
            raise ValueError(f"Unknown extra metadata column {name!r} for provider {provider!r}")
    return tuple(resolved)


def _scan_catalogue_table(
    catalogue: object, filename: str, station_ids: list[str], columns: Sequence[str] | None = None
) -> pl.DataFrame:
    target = cast("Path", catalogue).joinpath(filename)
    if isinstance(target, Path):
        if target.is_symlink():
            raise FatalContractError(f"Catalogue files cannot be symlinks: {target}")
        try:
            lf = pl.scan_parquet(target, low_memory=True)
            if columns is not None:
                lf = lf.select(columns)
            return lf.filter(pl.col("station_id").is_in(station_ids)).collect(engine="streaming")
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise FatalContractError(f"Unable to read {filename} from {catalogue}") from exc
    try:
        with target.open("rb") as stream:
            df = pl.read_parquet(stream, low_memory=True, columns=list(columns) if columns is not None else None)
            return df.filter(pl.col("station_id").is_in(station_ids))
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to read {filename} from {catalogue}") from exc


def _read_provider_metadata_frame(
    provider: str,
    selected: pl.DataFrame,
    *,
    include_extra: bool,
    requested: tuple[str, ...] | None,
) -> pl.DataFrame:
    from rivretrieve._internal.station_metadata import (
        CORE_METADATA_STORAGE_COLUMNS,
        CORE_METADATA_STORAGE_SCHEMA,
        assemble_core_metadata_frame,
        metadata_fields_frame_from_catalog,
        parse_polars_dtype,
        validate_v4_metadata_table,
    )

    catalogue = _catalogue_dir_for_provider(provider)
    _catalogue_format_version(catalogue, provider)
    station_ids = selected["station_id"].unique().sort().to_list()
    locations = _scan_catalogue_table(catalogue, "stations.parquet", station_ids)

    catalog = _read_v4_metadata_catalog(provider, catalogue)
    fields_df = metadata_fields_frame_from_catalog(catalog)
    extra_cols = _resolve_provider_extra_columns(provider, fields_df, include_extra, requested)
    meta_path = catalogue.joinpath("station_metadata.parquet")
    if isinstance(meta_path, Path) and meta_path.is_symlink():
        raise FatalContractError(f"Catalogue files cannot be symlinks: {meta_path}")
    projected_cols = [*CORE_METADATA_STORAGE_COLUMNS, *extra_cols]
    expected_all_schema = {
        **CORE_METADATA_STORAGE_SCHEMA,
        **{str(entry["column"]): parse_polars_dtype(entry["dtype"])[1] for entry in catalog if entry["in_extra"]},
    }
    try:
        if isinstance(meta_path, Path):
            actual_schema = pl.scan_parquet(meta_path, low_memory=True).collect_schema()
        else:
            with meta_path.open("rb") as stream:
                actual_schema = pl.read_parquet_schema(stream)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to read station_metadata.parquet for {provider!r}") from exc
    if actual_schema.names() != list(expected_all_schema) or dict(actual_schema) != expected_all_schema:
        raise FatalContractError(
            f"Packaged v4 station metadata schema mismatch for {provider!r}: expected {expected_all_schema}, got {dict(actual_schema)}"
        )
    storage = _scan_catalogue_table(catalogue, "station_metadata.parquet", station_ids, columns=projected_cols)
    if not extra_cols and fields_df.height == 0:
        validate_v4_metadata_table(provider, storage, [], expected_stations=selected)
    else:
        by_col = {str(entry["column"]): entry for entry in catalog if entry["in_extra"]}
        non_extra = [entry for entry in catalog if not entry["in_extra"]]
        filtered_catalog = [*non_extra, *(by_col[col] for col in extra_cols)]
        validate_v4_metadata_table(provider, storage, filtered_catalog, expected_stations=selected)
    return assemble_core_metadata_frame(selected, storage, locations, extra_columns=extra_cols)


def metadata(selection: _Selection, *, extra: bool | str | Sequence[str] = False) -> pl.DataFrame:
    """Read selected gauges' packaged station metadata offline.

    Parameters
    ----------
    selection : selection
        Selection from ``find``, ``pick``, or ``from_bundle``.
    extra : bool, str, or sequence of str, default False
        When False (or an empty sequence), returns the fixed ten-column shared
        core schema across one or more providers. When True or naming specific
        columns, attaches verbatim typed provider-specific columns and requires
        a single-provider selection.

    Returns
    -------
    polars.DataFrame
        One row per selected gauge sorted by ``provider_id`` and ``station_id``.
        Core columns are ``provider_id``, ``station_id``, ``station_name``,
        ``water_body_name``, ``latitude``, ``longitude``, ``crs``,
        ``drainage_area_km2``, ``elevation_m``, and ``elevation_datum``.

    Raises
    ------
    TypeError
        If ``selection`` is not a selection or ``extra`` has an unsupported type.
    MultiProviderSelectionError
        If ``extra`` requests provider-specific columns for multiple providers.
    ValueError
        If an explicitly requested extra column is unknown or losslessly mapped
        into a shared core column.
    FatalContractError
        If packaged metadata violates its schema, catalog, or station scope.
    """
    from rivretrieve._internal.station_metadata import empty_core_metadata_frame

    _ensure_default_providers_registered()
    stations = _selection_station_keys(selection)
    include_extra, requested = _normalize_metadata_extra(extra)
    if stations.is_empty():
        return empty_core_metadata_frame()
    provider_ids = tuple(stations["provider_id"].unique().sort().to_list())
    if include_extra and len(provider_ids) > 1:
        raise MultiProviderSelectionError(
            provider_ids,
            operation="metadata(..., extra=...)",
            companion="metadata_by_provider()",
        )
    frames = [
        _read_provider_metadata_frame(
            provider,
            stations.filter(pl.col("provider_id") == provider),
            include_extra=include_extra,
            requested=requested,
        )
        for provider in provider_ids
    ]
    return pl.concat(frames) if len(frames) > 1 else frames[0]


def metadata_by_provider(
    selection: _Selection,
    *,
    extra: bool | str | Sequence[str] = True,
) -> dict[str, pl.DataFrame]:
    """Read selected gauges' station metadata grouped by provider offline.

    Parameters
    ----------
    selection : selection
        Selection from ``find``, ``pick``, or ``from_bundle``.
    extra : bool, str, or sequence of str, default True
        Extra provider-specific column selection applied to each provider.

    Returns
    -------
    dict[str, polars.DataFrame]
        Mapping from sorted ``provider_id`` to its metadata DataFrame, or ``{}``
        for an empty selection.

    Raises
    ------
    TypeError
        If ``selection`` is not a selection or ``extra`` has an unsupported type.
    ValueError
        If an explicitly requested extra column is unknown or losslessly mapped
        into a shared core column for a selected provider.
    FatalContractError
        If packaged metadata violates its schema, catalog, or station scope.
    """
    _ensure_default_providers_registered()
    stations = _selection_station_keys(selection)
    include_extra, requested = _normalize_metadata_extra(extra)
    if stations.is_empty():
        return {}
    result: dict[str, pl.DataFrame] = {}
    for provider in stations["provider_id"].unique().sort().to_list():
        selected = stations.filter(pl.col("provider_id") == provider)
        result[provider] = _read_provider_metadata_frame(
            provider,
            selected,
            include_extra=include_extra,
            requested=requested,
        )
    return result


def metadata_fields(target: _Selection | str | None = None) -> pl.DataFrame:
    """Inspect declared station metadata fields and core mappings offline.

    Descriptions in the returned table are plain-English convenience summaries
    of official agency documentation, not official agency definitions; consult
    ``reference_url`` as the authoritative source.

    Parameters
    ----------
    target : selection, str, or None, default None
        A selection, a single built-in provider identifier, or None to inspect
        all built-in providers.

    Returns
    -------
    polars.DataFrame
        Field-guide table with ``provider_id``, ``column``, ``source_field``,
        ``core_column``, ``in_extra``, ``dtype``, ``source_unit``, ``datum``,
        ``datum_column``, ``source_scope``, ``support_fact``,
        ``datum_support_fact``, ``description``, and ``reference_url``.

    Raises
    ------
    TypeError
        If ``target`` is not None, a provider identifier string, or a selection.
    UnknownProviderError
        If ``target`` is an unregistered provider identifier string.
    FatalContractError
        If a provider's packaged metadata field catalog violates its schema.
    """
    from rivretrieve._internal.station_metadata import (
        empty_metadata_fields_frame,
        metadata_fields_frame_from_catalog,
    )

    _ensure_default_providers_registered()
    if target is None:
        provider_ids = tuple(
            pid
            for pid in _registry.list_provider_ids()
            if _registry.get(pid)._catalogue_store.catalogue_path is not None
        )
    elif isinstance(target, str):
        if target not in _registry.list_provider_ids():
            raise UnknownProviderError(target)
        provider_ids = (target,)
    else:
        stations = _selection_station_keys(target)
        if stations.is_empty():
            return empty_metadata_fields_frame()
        provider_ids = tuple(stations["provider_id"].unique().sort().to_list())

    frames: list[pl.DataFrame] = []
    for provider in provider_ids:
        catalogue = _catalogue_dir_for_provider(provider)
        _catalogue_format_version(catalogue, provider)
        frame = metadata_fields_frame_from_catalog(_read_v4_metadata_catalog(provider, catalogue))
        if frame.height:
            frames.append(frame)
    return pl.concat(frames) if frames else empty_metadata_fields_frame()


def map(selection: _Selection) -> object:
    """Render selected stations without narrowing the selection.

    Parameters
    ----------
    selection : selection
        Selection from find, pick or from_bundle. Stations with both coordinates
        are shown once. Stations with missing coordinates remain selected but
        have no marker.

    Returns
    -------
    folium.Map
        Station markers with identity, coordinates and CRS in their popups.
        Unknown CRS markers are orange and drawn as if EPSG:4326. Established
        CRS markers are blue. The rendering does not rewrite catalogue facts.

    Raises
    ------
    TypeError
        If selection is not a RivRetrieve selection.
    MissingOptionalDependencyError
        If folium is not installed. Install the rivretrieve[map] extra.
    """
    return StationMap(_selection_station_frame(selection)).render()


_provider_lookup = _registry.get


class EmptySelectionError(FatalContractError):
    """Raised by ``fetch`` when a selection routes to no station and access route.

    ``reason.code`` is ``no_match`` when the packaged evidence establishes that
    nothing matches, or ``unresolved_inventory`` when it cannot settle the
    request. ``reason`` also names the requested providers, stations and
    access routes. ``reason.physical_filters`` records all combined physical
    filters, without attributing absence to one filter. No source request is made.
    """

    def __init__(self, reason: _EmptyReason) -> None:
        self.reason = reason
        super().__init__(
            "fetch() cannot retrieve an empty selection: "
            f"code={reason.code!r}, provider_ids={reason.provider_ids!r}, "
            f"station_ids={reason.station_ids!r}, product_ids={reason.product_ids!r}, "
            f"published_products={reason.published_products!r}, "
            f"physical_filters=[{', '.join(reason.physical_filters)}]"
        )


class MultiProviderSelectionError(FatalContractError):
    """Raised when a single-provider operation receives a multi-provider selection.

    ``provider_ids`` names them. Narrow the selection with
    ``pick(selection, provider=...)`` or use the multi-provider companion.
    """

    def __init__(
        self,
        provider_ids: tuple[str, ...],
        *,
        operation: str = "fetch()",
        companion: str = "fetch_by_provider()",
    ) -> None:
        self.provider_ids = provider_ids
        super().__init__(
            f"{operation} requires one provider; selection contains providers {provider_ids!r}. "
            f"Use {companion} for multi-provider selections."
        )


def fetch(
    selection: _Selection,
    *,
    start: object = None,
    end: object = None,
    receipts: bool = False,
    cache: CacheMode = "bypass",
    on_issue: OnIssue = "warn",
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
) -> ObservationResult:
    """Download observations for a selection whose series come from one provider.

    ``fetch`` requests each station and access route in the selection and
    returns every series whose physical facts and identity match the
    selection's filters. An unrestricted selection includes matching series
    that are first identified in the source response. An explicit ``variant``
    or ``series_id`` restriction returns only those series, even when the
    catalogue could not settle whether they exist.

    Parameters
    ----------
    selection : selection
        Selection from ``find``, ``pick`` or ``from_bundle``. It must route to
        exactly one provider. Use ``fetch_by_provider`` for several providers.
    start : str or datetime.datetime
        Required first time label to include, on the source's own wall clock.
        Accepts an ISO date (``"2023-01-01"``, meaning midnight), an ISO
        date-time without a zone (``"2023-01-01T06:00"``) or a naive
        ``datetime``. Python ``date`` objects and values with a time zone are
        refused.
    end : str, datetime.datetime or None, default None
        Last time label to include, in the same forms as ``start``. A date-only
        end includes that whole date. None means the final instant of the
        caller machine's current local date. An end in the future is kept and
        adds an ``info`` issue with code ``request.future_end``.
    receipts : bool, default False
        If True, keep the source bytes behind the returned rows in
        ``result.receipts``. See ``ReceiptEntry``.
    cache : {"bypass", "reuse", "refresh"}, default "bypass"
        Local observation cache behaviour for live providers. ``bypass`` fetches
        without reading or writing the cache. ``reuse`` decides separately for
        each station and access route. It serves cached observations where the
        cache knows the matching series and successful earlier retrievals
        cover the requested interval, and fetches the whole requested interval
        again for each station and access route that is not covered.
        ``refresh`` requests the interval again, and a successful answer
        replaces the cached answer. If a request fails or its answer cannot be
        used, rows cached by earlier successful retrievals are still returned
        with the new issue and its ``failed`` or ``unsupported`` outcome. The
        earlier ``success`` or ``empty`` outcomes for those rows are also
        returned, and ``provenance.served_intervals`` shows their original
        retrieval times. The same applies when ``reuse`` has to fetch again.
        Successful answers from ``reuse`` and ``refresh`` are written to the
        cache. For a bulk provider, ``bypass`` and ``reuse`` both read its
        compiled store, and ``refresh`` is refused.
    on_issue : {"warn", "raise", "ignore"}, default "warn"
        Handling of ``warning`` and ``error`` issues after retrieval. ``warn``
        emits one ``RuntimeWarning`` per issue and returns the result.
        ``raise`` raises ``IssuePolicyError`` carrying those issues. ``ignore``
        returns the result without notification. ``info`` issues never trigger
        the policy. Every issue stays in ``result.issues`` when a result is
        returned.
    max_quota_wait : float or None, default None
        Cumulative quota wait allowance in seconds across this operation for
        known-reset quotas and HTTP 429 ``Retry-After`` cooldowns. ``None``
        inherits from ``policy``, ``RIVRETRIEVE_MAX_QUOTA_WAIT``, or the
        service default (unbounded). Pass a non-negative finite cap to fail
        early when cumulative waits would exceed it, or ``math.inf`` to
        override a lower-precedence finite cap back to unbounded. Unknown-reset
        quota exhaustion still fails immediately regardless of ``max_quota_wait``.
    policy : RequestPolicy or None, default None
        Caller operational preferences and explicit account quota allowances.

    Returns
    -------
    ObservationResult
        Observation rows in ``data`` together with ``source_series``,
        ``inventories``, ``outcomes``, ``provenance``, ``receipts`` and
        ``issues``. Values are converted to m3/s for discharge, m for stage
        and degC for water temperature, and ``source_unit`` keeps the published
        unit. Timestamps stay on the source's wall clock with a per-row
        ``time_zone``, which can be ``unknown``. Rows are clipped to the
        requested window by calendar date or by source timestamp, as recorded
        in each fact segment's ``clipping_axis``.

        A source failure for one station or access route becomes an issue and a
        ``failed`` outcome, and independent series still return their rows. Some
        providers request a series in independent parts, such as monthly files.
        A failed part is reported for its own interval: the issue's
        ``details["window"]`` holds the source interval, and the ``failed``
        outcome covers its overlap with the requested window, or the whole
        source interval when the part lies outside that window. Rows from the
        other parts are kept.

        Failed HTTP requests produce ``source.request_failed`` (error) or, for
        HTTP 404, ``source.http_not_found`` (warning). Their ``details`` keep
        the station, product, request URL, attempt count, status code and
        failure reason.

        A part requested only as padding, wholly outside the requested dates,
        produces no outcome unless its source request fails. A failed padding
        request is reported with an issue and a ``failed`` outcome over its
        source interval, except an HTTP 404 that the provider declares to mean
        no stored observations for that interval. That 404 produces no issue
        and no outcome, and its call stays in ``provenance.calls_made``. A
        padding response that cannot be used, such as a malformed one, is
        reported with an issue only.

        When every request fails, the issues and outcomes explain why. ``data``
        is then empty, except with ``cache="reuse"`` or ``cache="refresh"``
        when the cache holds rows from earlier successful retrievals. Those rows
        and their earlier outcomes are returned alongside the failures, as
        described for ``cache``. A null ``value`` means the source gives no
        value for that time, and the row is still returned. An ``empty``
        outcome means no rows were found for its series and interval. A failed
        request is reported through issues and ``failed`` outcomes.

    Raises
    ------
    TypeError
        If ``selection`` is not a selection.
    ValueError
        If ``cache`` or ``on_issue`` is invalid, or ``RIVRETRIEVE_CACHE_DIR``
        or S3 cache configuration is invalid.
    EmptySelectionError
        If the selection routes to no provider, station and access route.
    MultiProviderSelectionError
        If the selection routes to more than one provider.
    InvalidObservationRequestError
        If ``start`` is missing, either endpoint has an unsupported type,
        cannot be parsed or has a time zone, or ``start`` is after ``end``.
    MissingCredentialError
        If a required credential is not set. No source request is made.
    ObservationsUnavailableError
        If the provider only publishes a catalogue (registered with ``CatalogueOnly``).
    FatalContractError
        If ``cache="refresh"`` is requested for a bulk provider, before any
        transfer, or if a provider stage breaks its output contract. These
        errors are raised whatever ``on_issue`` is.
    ObservationStoreRefusedError
        If an existing local store is malformed or incompatible.
    IssuePolicyError
        If ``on_issue="raise"`` and the result has a warning or error issue.

    Notes
    -----
    Live providers are contacted over the network unless ``reuse`` finds every
    requested station and access route covered in the cache. Requests that are
    safe to repeat are retried for transient failures. The usage guide
    describes the retry limits.

    By default, RivRetrieve waits automatically across known-reset rolling
    quota windows and HTTP 429 ``Retry-After`` cooldowns. When a pause lasts
    5 seconds or longer, it emits one ``WARNING`` notice per pause episode per
    service on the ``rivretrieve.quota`` logger; waiting remains interruptible
    with ``KeyboardInterrupt``. Set a finite ``max_quota_wait`` cap when early
    failure is preferred over waiting.

    Credentials are read from the process environment, then from a ``.env``
    file in the working directory. They are required even when the answer
    comes from the cache. The cache location is ``RIVRETRIEVE_CACHE_DIR``
    (a local directory path or an ``s3://bucket[/prefix]`` URI), read the
    same way, or the platform's user cache directory.

    A bulk provider without a compiled store returns an empty result with a
    ``bulk.store_missing`` warning and an ``unresolved`` outcome. ``fetch``
    never starts a national download. Call ``download`` to create the store.

    Examples
    --------
    This example contacts the USGS service. The output shown was checked
    against a recorded USGS response.

    >>> import rivretrieve as rr
    >>> gauge = rr.find(
    ...     provider="usgs_nwis", station="07374000",
    ...     quantity="discharge", frequency="P1D", statistic="mean",
    ... )
    >>> result = rr.fetch(gauge, start="2023-01-01", end="2023-01-01")  # doctest: +SKIP
    >>> result.data.select("time", "time_zone", "source_unit", "unit", "value").rows()  # doctest: +SKIP
    [(datetime.datetime(2023, 1, 1, 0, 0), 'unknown', 'ft^3/s', 'm3/s', 10562.183778816001)]
    >>> [outcome.status.value for outcome in result.outcomes]  # doctest: +SKIP
    ['success']
    """
    cache = _parse_cache_mode(cache)
    _validate_issue_policy(on_issue)
    _require_selection(selection)
    partitions = _selection_routes(selection)
    if not partitions:
        if selection.empty_reason is None:
            raise FatalContractError("Selection has no executable source scope")
        raise EmptySelectionError(selection.empty_reason)
    provider_ids = tuple(partitions)
    if len(provider_ids) != 1:
        raise MultiProviderSelectionError(provider_ids)
    routes = tuple(item for values in partitions.values() for item in values)
    normalized_start, normalized_end, future_local_date = _normalize_window(routes, start=start, end=end)
    _ensure_default_providers_registered()
    _require_cache_mode_available(provider_ids, cache)
    credentials = _resolve_credentials(provider_ids, require_all=True)
    provider_id = provider_ids[0]
    cred_values = credentials[provider_id]
    active_credential_names = tuple(cred_values)
    del credentials
    service_policies = _resolve_provider_service_policies(
        provider_id,
        cred_values,
        caller_policy=policy,
        max_quota_wait=max_quota_wait,
    )
    account_key = _provider_account_key(_registry.get(provider_id), cred_values)
    account_keys = dict.fromkeys(service_policies, account_key) if account_key is not None else None
    default_service_id = next(iter(service_policies))
    if HttpClient is _RealHttpClient:
        coordinator: QuotaCoordinator | None = process_quota_coordinator()
        budget_limit = resolve_operation_quota_wait_limit(
            service_policies.values(),
            max_quota_wait=max_quota_wait,
        )
        wait_budget: CumulativeWaitBudget | None = CumulativeWaitBudget(limit_seconds=budget_limit)
        service_transports: dict[str, Transport] | None = {
            sid: _credentialed_transport(
                provider_id,
                cred_values,
                service_policy=svc_pol,
                coordinator=coordinator,
                wait_budget=wait_budget,
                account_key=account_key,
            )
            for sid, svc_pol in service_policies.items()
        }
        transport = service_transports[default_service_id]
    else:
        coordinator = None
        wait_budget = None
        service_transports = None
        transport = _credentialed_transport(provider_id, cred_values)
    del cred_values
    try:
        result = _fetch_provider_series(
            provider_id,
            partitions[provider_id],
            selection=selection,
            start=normalized_start,
            end=normalized_end,
            future_local_date=future_local_date,
            transport=transport,
            receipts=ReceiptMode.INCLUDE if receipts else ReceiptMode.OMIT,
            cache=cache,
            store=_resolve_store_root(provider_id, _registry.get(provider_id)._store_root),
            on_issue="ignore",
            credential_names=active_credential_names,
            service_policies=service_policies,
            service_transports=service_transports,
            default_service_id=default_service_id,
            coordinator=coordinator,
            wait_budget=wait_budget,
            account_keys=account_keys,
        )
    finally:
        if service_transports is not None:
            for item in service_transports.values():
                close_transport(item)
        else:
            close_transport(transport)
    result = result.model_copy(update={"issues": (*_selection_issues_for_result(selection, result), *result.issues)})
    apply_on_issue(result.issues, on_issue)
    return result


def fetch_by_provider(
    selection: _Selection,
    *,
    start: object = None,
    end: object = None,
    receipts: bool = False,
    cache: CacheMode = "bypass",
    on_issue: OnIssue = "warn",
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
) -> dict[str, ObservationResult]:
    """Download observations for a multi-provider selection, one result per provider.

    Parameters are the same as for ``fetch``. The selection can route to any
    number of providers. Active services share one cumulative quota wait
    budget; if any active service resolves to unbounded (``None``), the shared
    budget is unbounded unless overridden by a finite ``max_quota_wait``
    argument.

    Returns
    -------
    dict[str, ObservationResult]
        One result per routed provider, keyed by provider identifier. Each
        result has the same contents as a ``fetch`` result for that provider.
        An empty selection returns an empty dictionary after applying
        ``on_issue`` to the selection's issues.

    Raises
    ------
    MissingCredentialError
        If any selected provider lacks a required credential. Credentials for
        every provider are checked before any provider is contacted.
    FatalContractError
        If ``cache="refresh"`` includes a bulk provider, before any provider is
        contacted, or if a provider breaks a stage contract.
    IssuePolicyError
        If ``on_issue="raise"`` and any result has a warning or error issue.
        The policy is applied once, after every provider has been retrieved.

    Notes
    -----
    Providers are retrieved one after another. Source failures stay inside the
    affected provider's result as issues and outcomes. An exception raised
    while retrieving one provider stops the call, and results already
    retrieved for other providers are not returned. The other exceptions
    listed for ``fetch``, apart from ``EmptySelectionError`` and
    ``MultiProviderSelectionError``, can also be raised.
    """
    cache = _parse_cache_mode(cache)
    _validate_issue_policy(on_issue)
    _require_selection(selection)
    partitions = _selection_routes(selection)
    if not partitions:
        apply_on_issue(selection.issues, on_issue)
        return {}
    routes = tuple(item for values in partitions.values() for item in values)
    normalized_start, normalized_end, future_local_date = _normalize_window(routes, start=start, end=end)
    provider_ids = tuple(partitions)
    _ensure_default_providers_registered()
    _require_cache_mode_available(provider_ids, cache)
    credentials = _resolve_credentials(provider_ids, require_all=True)
    credential_names_by_provider = {pid: tuple(credentials[pid]) for pid in provider_ids}
    resolved_policies = {
        pid: _resolve_provider_service_policies(
            pid,
            credentials[pid],
            caller_policy=policy,
            max_quota_wait=max_quota_wait,
        )
        for pid in provider_ids
    }
    uses_real_client = HttpClient is _RealHttpClient
    shared_coordinator: QuotaCoordinator | None = process_quota_coordinator() if uses_real_client else None
    if uses_real_client:
        budget_limit = resolve_operation_quota_wait_limit(
            (pol for sp in resolved_policies.values() for pol in sp.values()),
            max_quota_wait=max_quota_wait,
        )
        shared_wait_budget: CumulativeWaitBudget | None = CumulativeWaitBudget(limit_seconds=budget_limit)
        service_transports_by_provider: dict[str, dict[str, Transport]] = {}
        account_keys_by_provider: dict[str, dict[str, str] | None] = {}
        transports: dict[str, Transport] = {}
        for pid in provider_ids:
            cred_values = credentials[pid]
            acct_key = _provider_account_key(_registry.get(pid), cred_values)
            account_keys_by_provider[pid] = dict.fromkeys(resolved_policies[pid], acct_key) if acct_key else None
            pid_transports = {
                sid: _credentialed_transport(
                    pid,
                    cred_values,
                    service_policy=svc_pol,
                    coordinator=shared_coordinator,
                    wait_budget=shared_wait_budget,
                    account_key=acct_key,
                )
                for sid, svc_pol in resolved_policies[pid].items()
            }
            service_transports_by_provider[pid] = pid_transports
            first_sid = next(iter(resolved_policies[pid]))
            transports[pid] = pid_transports[first_sid]
            del cred_values
    else:
        shared_wait_budget = None
        service_transports_by_provider = {}
        account_keys_by_provider = {}
        transports = {pid: _credentialed_transport(pid, credentials[pid]) for pid in provider_ids}
    del credentials
    results = {}
    try:
        for provider_id, members in partitions.items():
            pid_policies = resolved_policies[provider_id]
            result = _fetch_provider_series(
                provider_id,
                members,
                selection=selection,
                start=normalized_start,
                end=normalized_end,
                future_local_date=future_local_date,
                transport=transports[provider_id],
                receipts=ReceiptMode.INCLUDE if receipts else ReceiptMode.OMIT,
                cache=cache,
                store=_resolve_store_root(provider_id, _registry.get(provider_id)._store_root),
                on_issue="ignore",
                credential_names=credential_names_by_provider[provider_id],
                service_policies=pid_policies,
                service_transports=service_transports_by_provider.get(provider_id),
                default_service_id=next(iter(pid_policies)),
                coordinator=shared_coordinator,
                wait_budget=shared_wait_budget,
                account_keys=account_keys_by_provider.get(provider_id),
            )
            results[provider_id] = result.model_copy(
                update={"issues": (*_selection_issues_for_result(selection, result), *result.issues)}
            )
    finally:
        if service_transports_by_provider:
            for pid_transports in service_transports_by_provider.values():
                for item in pid_transports.values():
                    close_transport(item)
        else:
            for item in transports.values():
                close_transport(item)
    definitions = tuple(item for result in results.values() for item in result.source_series)
    results = {
        provider_id: _reconcile_selector_searches(result, definitions) for provider_id, result in results.items()
    }
    apply_on_issue(tuple(issue for result in results.values() for issue in result.issues), on_issue)
    return results


def _reconcile_selector_searches(result: ObservationResult, definitions: tuple[SourceSeries, ...]) -> ObservationResult:
    """A globally identified series is not missing from an unrelated search coordinate."""
    from rivretrieve._internal.source_series import RequestedSelector

    by_identity: dict[str, SourceSeries] = {}
    for definition in definitions:
        existing = by_identity.get(definition.series_id)
        if existing is not None and (existing.provider_id, existing.station_id, existing.product_id) != (
            definition.provider_id,
            definition.station_id,
            definition.product_id,
        ):
            raise FatalContractError("A global source-series identity has conflicting coordinates")
        by_identity[definition.series_id] = definition
    excluded = set()
    for outcome in result.outcomes:
        selector = outcome.requested_selector
        if outcome.series_id is not None or selector is None or selector.kind != "series_id":
            continue
        if outcome.status.value not in ("no_match", "unresolved"):
            continue
        if outcome.calls or outcome.facts_ids or outcome.retrieved_at is not None:
            continue
        definition = by_identity.get(selector.value)
        if definition is not None and (definition.provider_id, definition.station_id, definition.product_id) != (
            str(result.provenance.provider_id),
            outcome.station_id,
            outcome.product_id,
        ):
            excluded.add(outcome.outcome_id)

    def relevant(issue: Issue) -> bool:
        details = issue.details or {}
        linked_outcome = details.get("outcome_id")
        if isinstance(linked_outcome, str) and linked_outcome in excluded:
            return False
        # Offline discovery findings are scoped to the relevant provider result,
        # not copied as failures onto providers that cannot own the resolved ID.
        raw_selector = details.get("requested_selector")
        if issue.code in ("selection.no_match", "selection.unresolved_inventory") and raw_selector is not None:
            selector = RequestedSelector.model_validate(raw_selector)
            definition = by_identity.get(selector.value) if selector.kind == "series_id" else None
            if definition is not None and definition.provider_id != str(result.provenance.provider_id):
                return False
        return True

    return result.model_copy(
        update={
            "outcomes": tuple(item for item in result.outcomes if item.outcome_id not in excluded),
            "issues": tuple(item for item in result.issues if relevant(item)),
        }
    )


def _selection_issues_for_result(selection: _Selection, result: ObservationResult) -> tuple[Issue, ...]:
    """Settle each discovery restriction independently from its acquired evidence."""
    from rivretrieve._internal.source_series import SeriesScope

    def settled(issue: Issue) -> bool:
        details = issue.details or {}
        recorded_scope = details.get("scope")
        scope = SeriesScope.model_validate(recorded_scope) if isinstance(recorded_scope, dict) else selection.scope
        if any(scope.matches(item) for item in result.source_series):
            return True
        identity_scope = scope.model_copy(update={"predicates": ()})
        identities = {item.series_id for item in result.source_series if identity_scope.matches(item)}
        selector = details.get("requested_selector")
        for outcome in result.outcomes:
            if outcome.status.value == "unresolved":
                continue
            if outcome.series_id in identities:
                return True
            if (
                isinstance(selector, dict)
                and outcome.requested_selector is not None
                and outcome.requested_selector.model_dump(mode="json") == selector
            ):
                return True
        return False

    return tuple(
        issue.model_copy(
            update={
                "severity": "info",
                "code": "selection.inventory_resolved",
                "message": "The explicit source restriction was unresolved during offline discovery and was settled by acquisition.",
                "details": {"discovery_issue": issue.model_dump(mode="json")},
            }
        )
        if issue.code == "selection.unresolved_inventory" and settled(issue)
        else issue
        for issue in selection.issues
    )


def _selection_routes(selection: _Selection) -> dict[str, tuple[SourceSeries, ...]]:
    from rivretrieve._internal.selection import (
        _is_lazy_field,
        _matching_fact_ids_from_map,
        _series_df_to_tuple,
        _series_match_expr,
    )
    from rivretrieve._internal.source_series import RestrictionKind, ScopeState

    if selection.scope.state is ScopeState.EMPTY:
        return {}
    # Physical and station scope route acquisition. Explicit response-owned IDs may
    # be absent from the catalogue and therefore cannot remove their acquisition route.
    route_scope = selection.scope.model_copy(
        update={"restriction": RestrictionKind.ALL, "variants": (), "series_ids": ()}
    )
    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "known_series"):
        m_fids = _matching_fact_ids_from_map(frames.facts_by_id, route_scope)
        candidates_df = frames.series_df.filter(_series_match_expr(route_scope, m_fids))
        if selection.scope.restriction is RestrictionKind.EXPLICIT and not candidates_df.is_empty():
            sids_ok = True
            if selection.scope.series_ids:
                present_sids = set(candidates_df["series_id"].to_list())
                sids_ok = all(sid in present_sids for sid in selection.scope.series_ids)
            vars_ok = True
            if selection.scope.variants:
                present_vars = set(candidates_df["variant"].drop_nulls().to_list()) | set(
                    candidates_df["identity_published_id"].drop_nulls().to_list()
                )
                vars_ok = all(variant in present_vars for variant in selection.scope.variants)
            if sids_ok and vars_ok:
                ex_fids = _matching_fact_ids_from_map(frames.facts_by_id, selection.scope)
                candidates_df = candidates_df.filter(_series_match_expr(selection.scope, ex_fids))
        candidates = _series_df_to_tuple(candidates_df, frames.facts_by_id)
        return _partition_by_provider(candidates)

    candidates = tuple(item for item in selection.known_series if route_scope.matches(item))
    if selection.scope.restriction is RestrictionKind.EXPLICIT:
        identities_resolved = all(
            any(item.series_id == identifier for item in candidates) for identifier in selection.scope.series_ids
        ) and all(
            any(item.variant == variant or item.identity.published_id == variant for item in candidates)
            for variant in selection.scope.variants
        )
        if identities_resolved:
            candidates = tuple(item for item in candidates if selection.scope.matches(item))
    return _partition_by_provider(candidates)


def _normalize_window(
    series: tuple[SourceSeries, ...],
    *,
    start: object,
    end: object,
) -> tuple[datetime, datetime, date | None]:
    """public window normalization : InputEndpoints × LocalDate → RequestedWindow × FutureFlag."""
    local_date = date.today()
    normalized_end_input = local_date.isoformat() if end is None else end
    representative = series[0]
    request = ObservationRequest.from_inputs(
        provider_id=representative.provider_id,
        stations=(representative.station_id,),
        products=(representative.product_id,),
        start=start,
        end=normalized_end_input,
    )
    local_day_end = datetime.combine(local_date, time.max)
    future_local_date = local_date if datetime.fromisoformat(request.end.isoformat()) > local_day_end else None
    return (
        datetime.fromisoformat(request.start.isoformat()),
        datetime.fromisoformat(request.end.isoformat()),
        future_local_date,
    )


def _parse_cache_mode(value: object) -> CacheMode:
    if not isinstance(value, str) or value not in ("bypass", "reuse", "refresh"):
        raise ValueError("cache must be 'bypass', 'reuse', or 'refresh'")
    return value


def _require_cache_mode_available(provider_ids: tuple[str, ...], cache: CacheMode) -> None:
    if cache == "refresh":
        for provider_id in provider_ids:
            if _registry.get(provider_id)._is_bulk_provider:
                raise FatalContractError(
                    f"Provider {provider_id} uses a compiled store; refresh requires "
                    f'rivretrieve.download("{provider_id}"). No transfer was started.'
                )


def _resolve_store_root(provider_id: str, registered: StoreRoot | None) -> StoreRoot:
    """store location : ProviderId × RegisteredStore × Environment × WorkingDotenv → StoreRoot."""
    from rivretrieve._internal.store.remote import RemoteStoreRoot, resolve_remote_store_root

    name = "RIVRETRIEVE_CACHE_DIR"
    dotenv = dotenv_values(Path.cwd() / ".env")
    value = os.environ[name] if name in os.environ else dotenv.get(name)
    if value is not None:
        stripped = value.strip()
        if not stripped:
            raise ValueError("RIVRETRIEVE_CACHE_DIR must name a non-empty cache directory")
        if stripped.startswith("s3://") or stripped == "s3:":
            return StoreRoot(resolve_remote_store_root(stripped, provider_id, dotenv=dotenv))
        root = Path(value).expanduser().resolve()
        store = root / provider_id / "store"
    elif registered is not None:
        if isinstance(registered, RemoteStoreRoot):
            return registered
        store = Path(registered).absolute()
    else:
        store = Path(user_cache_dir("rivretrieve")).resolve() / provider_id / "store"
    if store.parent.is_symlink():
        raise FatalContractError(f'Managed provider directory must not be a symlink: "{store.parent}"')
    return StoreRoot(store.parent.resolve() / store.name)


def _resolve_credentials(
    provider_ids: tuple[str, ...] | list[str],
    *,
    require_all: bool,
) -> dict[str, dict[str, str]]:
    """credential resolution : ProviderDeclarations × Environment × WorkingDotenv → ProviderCredentialValues."""
    dotenv = dotenv_values(Path.cwd() / ".env")
    resolved: dict[str, dict[str, str]] = {}
    missing: dict[str, tuple[str, ...]] = {}
    for provider_id in provider_ids:
        handle = _registry.get(provider_id)
        names = (*handle.required_credentials, *handle.optional_credentials)
        provider_values: dict[str, str] = {}
        for name in names:
            environment_value = os.environ.get(name)
            file_value = dotenv.get(name)
            value: str | None = None
            if name in os.environ:
                if environment_value is not None and environment_value.strip():
                    value = environment_value
            elif isinstance(file_value, str) and file_value.strip():
                value = file_value
            if value is not None:
                provider_values[name] = value
        resolved[provider_id] = provider_values
        absent = tuple(name for name in handle.required_credentials if name not in provider_values)
        if absent:
            missing[provider_id] = absent
    if require_all and missing:
        raise MissingCredentialError(missing)
    return resolved


def _provider_auth_tier(
    handle: _ProviderHandle, values: Mapping[str, str], *, explicit_tier: AuthTier | None = None
) -> AuthTier:
    if explicit_tier is not None:
        return explicit_tier
    if handle.required_credentials:
        return AuthTier.KEYED if all(name in values for name in handle.required_credentials) else AuthTier.ALL
    if handle.optional_credentials:
        return AuthTier.KEYED if any(name in values for name in handle.optional_credentials) else AuthTier.ANONYMOUS
    return AuthTier.PUBLIC


def _provider_account_key(handle: _ProviderHandle, values: Mapping[str, str]) -> str | None:
    exchange = handle.credential_exchange
    bindings = exchange.credential_headers if exchange is not None else handle.credential_headers
    pairs = sorted((binding.variable, values[binding.variable]) for binding in bindings if binding.variable in values)
    if not pairs:
        return None
    raw = "\0".join(f"{name}={val}" for name, val in pairs)
    return f"sha256:{opaque_account_slot(raw)}"


def _resolve_provider_service_policies(
    provider_id: str,
    values: Mapping[str, str],
    *,
    caller_policy: RequestPolicy | None = None,
    max_quota_wait: float | None = None,
    explicit_tier: AuthTier | None = None,
) -> dict[str, EffectiveServicePolicy]:
    handle = _registry.get(provider_id)
    tier = _provider_auth_tier(handle, values, explicit_tier=explicit_tier)
    dotenv = resolve_dotenv()
    policy_env = resolve_policy_env(os.environ)
    decls = handle.service_policies or (default_service_policy_for_provider(str(handle.provider_id)),)
    return {
        decl.service_id: resolve_service_policy(
            decl,
            provider_ids=(str(handle.provider_id),),
            auth_tier=tier,
            caller_policy=caller_policy,
            max_quota_wait=max_quota_wait,
            env=policy_env,
            dotenv=dotenv,
        )
        for decl in decls
    }


def _credentialed_transport(
    provider_id: str,
    values: dict[str, str],
    *,
    service_policy: EffectiveServicePolicy | None = None,
    coordinator: QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    account_key: str | None = None,
    cancel_event: threading.Event | None = None,
) -> Transport:
    """credential transport : ProviderCredentialValues × (HeaderBindings | CredentialExchangeBinding) → Transport."""
    if HttpClient is _RealHttpClient and service_policy is not None:
        base: Transport = HttpClient(
            service_policy=service_policy,
            coordinator=coordinator,
            wait_budget=wait_budget,
            account_key=account_key,
            cancel_event=cancel_event,
        )
    else:
        base = HttpClient()
    handle = _registry.get(provider_id)
    exchange = handle.credential_exchange
    if exchange is not None:
        headers = tuple(
            CredentialHeader(binding.header, values[binding.variable], binding.origins)
            for binding in exchange.credential_headers
            if binding.variable in values
        )
        if not headers:
            return base
        return CredentialExchangeTransport(
            base,
            headers,
            exchange.spec,
            _SystemClock(),
            process_token_cache(),
        )
    bindings = tuple(binding for binding in handle.credential_headers if binding.variable in values)
    if not bindings:
        return base
    return AuthenticatedTransport(
        base,
        tuple(CredentialHeader(binding.header, values[binding.variable], binding.origins) for binding in bindings),
    )


def _public_archive_transport(
    base: Transport, access: PublicArchiveAccess, fetch_window: FetchWindow, now: datetime
) -> Transport:
    """Resolve declared public archive access using engine-padded UTC source bounds."""
    if isinstance(base, AuthenticationCapability) and base.can_authenticate(access.endpoint):
        return base
    start = datetime.fromisoformat(fetch_window.start.isoformat()).replace(tzinfo=UTC)
    if start >= now - access.recent_horizon:
        return base
    return AuthenticatedTransport(base, (access.credential,))


def _partition_by_provider(series: tuple[SourceSeries, ...]) -> dict[str, tuple[SourceSeries, ...]]:
    partitions: dict[str, list[SourceSeries]] = {}
    for selected_series in series:
        partitions.setdefault(selected_series.provider_id, []).append(selected_series)
    return {provider_id: tuple(rows) for provider_id, rows in partitions.items()}


def _fetch_provider_series(
    provider_id: str,
    series: tuple[SourceSeries, ...],
    *,
    selection: _Selection,
    start: datetime,
    end: datetime,
    future_local_date: date | None,
    transport: Transport,
    receipts: ReceiptMode,
    cache: CacheMode,
    store: StoreRoot,
    on_issue: OnIssue,
    credential_names: tuple[str, ...] | None = None,
    service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
    service_transports: Mapping[str, Transport] | None = None,
    default_service_id: str | None = None,
    coordinator: QuotaCoordinator | None = None,
    wait_budget: CumulativeWaitBudget | None = None,
    account_keys: Mapping[str, str] | None = None,
    cancel_event: threading.Event | None = None,
) -> ObservationResult:
    from rivretrieve._internal.store import StoreReader

    # The detached handle carries only this public request's store preparation.
    # Provider registration and later requests never retain the reader.
    handle = replace(_provider_lookup(provider_id), _reader=StoreReader())
    stations = tuple(dict.fromkeys(selected_series.station_id for selected_series in series))
    products = tuple(dict.fromkeys(selected_series.product_id for selected_series in series))
    pairs_by_station: dict[str, list[tuple[str, str]]] = {station: [] for station in stations}
    for selected_series in series:
        pairs_by_station[selected_series.station_id].append((selected_series.station_id, selected_series.product_id))
    station_products = tuple(dict.fromkeys(pair for station in stations for pair in pairs_by_station[station]))
    if handle.public_archive_access is not None:
        from rivretrieve._internal.coverage import RequestedInterval
        from rivretrieve._internal.driver.windows import _padded_interval

        archive_window = _padded_interval(RequestedInterval(start, end))
        archive_now = _SystemClock().utcnow()
        transport = _public_archive_transport(
            transport,
            handle.public_archive_access,
            archive_window,
            archive_now,
        )
        if service_transports is not None:
            service_transports = {
                sid: _public_archive_transport(
                    tr,
                    handle.public_archive_access,
                    archive_window,
                    archive_now,
                )
                for sid, tr in service_transports.items()
            }
    from rivretrieve._internal.selection import _is_lazy_field

    frames = selection._frames
    if frames is not None and _is_lazy_field(selection, "known_series"):
        from rivretrieve._internal.selection import _series_df_to_tuple

        known_for_provider = _series_df_to_tuple(
            frames.series_df.filter(pl.col("provider_id") == provider_id),
            frames.facts_by_id,
        )
    else:
        known_for_provider = tuple(item for item in selection.known_series if item.provider_id == provider_id)
    if frames is not None and _is_lazy_field(selection, "inventories"):
        from rivretrieve._internal.selection import _inventories_df_to_tuple

        inventories_for_provider = _inventories_df_to_tuple(
            frames.inventories_df.filter(
                (pl.col("scope_provider_ids").list.len() == 0) | pl.col("scope_provider_ids").list.contains(provider_id)
            )
        )
    else:
        inventories_for_provider = tuple(
            item
            for item in selection.inventories
            if not item.scope.provider_ids or provider_id in item.scope.provider_ids
        )

    raw_result = handle.observations(
        stations=stations,
        products=products,
        station_products=station_products,
        start=start,
        end=end,
        on_issue="ignore",
        receipts=receipts,
        transport=transport,
        cache=cache,
        store=store,
        scope=selection.scope.model_copy(update={"provider_ids": (provider_id,)}),
        known_series=known_for_provider,
        inventories=inventories_for_provider,
        credential_names=credential_names,
        service_policies=service_policies,
        service_transports=service_transports,
        default_service_id=default_service_id,
        coordinator=coordinator,
        wait_budget=wait_budget,
        account_keys=account_keys,
        cancel_event=cancel_event,
    )
    result = _finalize_provider_result(raw_result, series)
    result = _reconcile_selector_searches(result, result.source_series)
    if future_local_date is not None:
        future_issue = Issue(
            severity="info",
            code="request.future_end",
            message=(
                f"Requested window for provider {provider_id} extends past the caller's local date "
                f"{future_local_date.isoformat()}; the requested end was kept unchanged."
            ),
            details={"requested_end": end.isoformat(), "local_date": future_local_date.isoformat()},
            provider_id=handle.provider_id,
        )
        result = result.model_copy(update={"issues": (*result.issues, future_issue)})
    apply_on_issue(result.issues, on_issue)
    return result


_CANONICAL_OBSERVATION_SORT_COLUMNS: tuple[str, ...] = (
    *CANONICAL_OBSERVATION_SORT_PREFIX,
    "value",
)


def _is_canonical_observation_order(data: pl.DataFrame) -> bool:
    """Return whether ``data`` already satisfies ``_canonical_observation_order``."""
    if data.height <= 1:
        return True
    return data.select(pl.struct(_CANONICAL_OBSERVATION_SORT_COLUMNS).alias("_sort_key"))["_sort_key"].is_sorted()


def _finalize_provider_result(
    first: ObservationResult,
    series: tuple[SourceSeries, ...],
) -> ObservationResult:
    """Finalize one whole-provider result in canonical observation order."""
    from rivretrieve._internal.driver.provenance import _unique_calls

    request = first.provenance.request
    if request is None or "start" not in request or "end" not in request:
        raise FatalContractError("Observation provenance must retain the normalized requested window")
    merged_request = {
        "scope": first.scope.model_dump(mode="json"),
        "series": [
            {
                "station_id": selected_series.station_id,
                "product_id": selected_series.product_id,
                "series_id": selected_series.series_id,
            }
            for selected_series in series
        ],
        "start": request["start"],
        "end": request["end"],
    }
    issues = _merge_provider_issues((first,))
    calls_made = _unique_calls(first.provenance.calls_made)
    endpoints = tuple(dict.fromkeys(first.provenance.endpoints))
    decomposition = tuple(dict.fromkeys(first.provenance.decomposition))
    active_outcomes = {item.outcome_id: item for item in first.outcomes}
    supporting_outcomes = {item.outcome_id: item for item in first.supporting_outcomes}
    merged_outcomes = tuple(active_outcomes.values())
    merged_supporting = tuple(item for key, item in supporting_outcomes.items() if key not in active_outcomes)
    merged_series = _merge_series_definitions((first,))
    merged_inventories = tuple({item.snapshot_id: item for item in first.inventories}.values())
    if _is_canonical_observation_order(first.data):
        merged_data = first.data
        merged_annotations = first._annotations.canonicalize_for_sorted_rows()
    else:
        indexed = first.data.with_columns(
            pl.arange(0, first.data.height, eager=True, dtype=pl.Int64).alias("_rr_row_idx")
        )
        ordered = _canonical_observation_order(indexed)
        merged_data = ordered.drop("_rr_row_idx")
        if first._annotations.observation_tables:
            old_to_new = {old: new for new, old in enumerate(ordered["_rr_row_idx"].to_list())}
            merged_annotations = AnnotationBundle.merge_sorted(
                (first._annotations,),
                row_offsets=(0,),
                old_to_new=old_to_new,
            )
        else:
            merged_annotations = first._annotations.canonicalize_for_sorted_rows()
    provenance = first.provenance.model_copy(
        update={
            "request": merged_request,
            "calls_made": calls_made,
            "endpoints": endpoints,
            "decomposition": decomposition,
        }
    )
    if (
        first.view_scope is None
        and first.data.height > 0
        and merged_series == first.source_series
        and merged_outcomes == first.outcomes
        and merged_supporting == first.supporting_outcomes
        and first.receipts.provider_id == first.provenance.provider_id
    ):
        merged = first.model_copy(
            update={
                "data": merged_data,
                "inventories": merged_inventories,
                "provenance": provenance,
                "issues": issues,
            }
        )
        object.__setattr__(merged, "_annotations", merged_annotations)
        return merged
    merged = ObservationResult(
        data=merged_data,
        source_series=merged_series,
        inventories=merged_inventories,
        outcomes=merged_outcomes,
        supporting_outcomes=merged_supporting,
        scope=first.scope,
        provenance=provenance,
        issues=issues,
        receipts=Receipts(provider_id=first.provenance.provider_id, entries=first.receipts.entries),
    )
    if merged_annotations.is_empty:
        return merged
    return with_annotations(merged, merged_annotations)


def _merge_series_definitions(results: tuple[ObservationResult, ...]) -> tuple[SourceSeries, ...]:
    definitions: dict[str, SourceSeries] = {}
    for result in results:
        for item in result.source_series:
            existing = definitions.get(item.series_id)
            if existing is None:
                definitions[item.series_id] = item
                continue
            if existing.model_dump(exclude={"facts"}) != item.model_dump(exclude={"facts"}):
                raise FatalContractError("Source-series identity changed while merging result partitions")
            facts = {fact.facts_id: fact for fact in existing.facts}
            for fact in item.facts:
                if fact.facts_id in facts and facts[fact.facts_id] != fact:
                    raise FatalContractError("Physical facts changed under the same fact-segment identity")
                facts[fact.facts_id] = fact
            definitions[item.series_id] = item.model_copy(update={"facts": tuple(facts.values())})
    return tuple(definitions.values())


def _canonical_observation_order(data: pl.DataFrame) -> pl.DataFrame:
    """canonical observation order : ObservationData → ObservationData (pure)."""
    return data.sort(list(_CANONICAL_OBSERVATION_SORT_COLUMNS), maintain_order=True)


def _merge_provider_issues(results: tuple[ObservationResult, ...]) -> tuple[Issue, ...]:
    merged: list[Issue] = []
    provider_provenance_issues: list[Issue] = []
    for result in results:
        for issue in result.issues:
            if issue.code.startswith("provenance."):
                if issue not in provider_provenance_issues:
                    provider_provenance_issues.append(issue)
                    merged.append(issue)
            else:
                merged.append(issue)
    return tuple(merged)


def products(provider: str | None = None) -> list[str]:
    """Inspect source access-coordinate names recorded in packaged catalogues.

    These internal routing names do not establish physical meaning. They are not
    accepted by find or pick; use quantity and established physical facts there.

    Parameters
    ----------
    provider : str or None, default None
        Registered provider identifier. None includes every provider.

    Returns
    -------
    list[str]
        Sorted, unique access-coordinate names. Neither a name nor its wording
        establishes a series statistic, temporal support or current availability.

    Raises
    ------
    UnknownProviderError
        If provider is not registered.
    FatalContractError
        If a shipped declaration or catalogue is invalid.
    """
    _ensure_default_providers_registered()
    provider_ids = _registry.list_provider_ids()
    if provider is not None and provider not in provider_ids:
        raise UnknownProviderError(provider)
    selected_provider_ids = [provider] if provider is not None else provider_ids
    return sorted(
        {
            product_id
            for provider_id in selected_provider_ids
            for product_id in _registry.get(provider_id)._catalogue_store.read_product_ids()
        }
    )


_DEFAULT_REGISTRATION_GENERATION: int | None = None
_DEFAULT_REGISTRATION_LOCK = threading.RLock()


def _ensure_default_providers_registered() -> None:
    """Register the built-in manifest once for the registry's current lifetime."""
    global _DEFAULT_REGISTRATION_GENERATION

    if not _DEFAULT_PROVIDER_REGISTRATION_ENABLED:
        return
    if _registry.clear_generation == _DEFAULT_REGISTRATION_GENERATION:
        return

    with _DEFAULT_REGISTRATION_LOCK:
        if not _DEFAULT_PROVIDER_REGISTRATION_ENABLED:
            return
        if _registry.clear_generation == _DEFAULT_REGISTRATION_GENERATION:
            return

        from rivretrieve._internal.provider_discovery import discover_provider_ids
        from rivretrieve._internal.providers.registration import register_lazy_manifest

        register_lazy_manifest(_registry, discover_provider_ids())
        _DEFAULT_REGISTRATION_GENERATION = _registry.clear_generation


def download(
    provider: str,
    *,
    max_quota_wait: float | None = None,
    policy: RequestPolicy | None = None,
):
    """Download a bulk provider's national dataset and compile it into the local cache.

    Parameters
    ----------
    provider : str
        Registered bulk provider identifier, currently ``"ca_eccc"``,
        ``"cl_dga"``, or ``"pl_imgw"``. Calling this function is consent to
        transfer the publisher artifacts and compile them locally.
    max_quota_wait : float or None, default None
        Cumulative quota wait allowance in seconds across this operation for
        known-reset quotas and HTTP 429 ``Retry-After`` cooldowns. ``None``
        inherits from ``policy``, ``RIVRETRIEVE_MAX_QUOTA_WAIT``, or the
        service default (unbounded); ``math.inf`` overrides a lower finite cap
        back to unbounded. Substantial quota pauses emit a ``WARNING`` notice on
        ``rivretrieve.quota`` and remain interruptible with ``KeyboardInterrupt``.
    policy : RequestPolicy or None, default None
        Caller operational preferences for bulk probes and artifact transfers.

    Returns
    -------
    ValidatedStore
        Validated compiled store with its root, manifest and partition paths.
        Successful certification replaces the previous store and deletes the
        downloaded publisher artifacts. Their identities remain in the manifest.

    Raises
    ------
    TypeError
        If provider is not a nonempty string.
    UnknownProviderError
        If provider is not registered.
    BulkOperationsUnavailableError
        If provider is not a bulk provider.
    InsufficientDiskSpaceError
        If free space is below the declared requirement before any transfer.
    InsufficientPreparationSpaceError
        If estimated additional growth exceeds free space after transfer.
        This check covers each workspace filesystem and does not reserve space.
        Retained inputs or cleanup residue can wrap this in StoreTransactionError.
    FatalContractError
        If a source response or store validation violates a contract.
    StoreCertificationError
        If compilation certification fails before publication.
    StoreTransactionError
        If preparation failed and retained inputs or cleanup residue require
        recovery. ``original`` preserves the initiating exception;
        ``cleanup_errors`` and ``residue_paths`` preserve cleanup facts.
    StorePostCommitCleanupError
        If publication succeeded but cleanup failed. The new generation remains
        authoritative; the exception identifies it and any remaining paths.
    OSError
        If local file operations fail.
    ValueError
        If the provider finds the publisher's listing or artifacts
        inconsistent, or finds that the newly published history would end
        before the source vintage of the existing compiled store. The existing
        store is not replaced. Also raised if ``RIVRETRIEVE_CACHE_DIR`` is set
        to a blank value.

    Notes
    -----
    This call can transfer a national dataset. It is not needed for live
    providers. Before publication, a failed compilation preserves the previous
    store and publisher inputs. Use recover_cache for interrupted work; use
    clear_cache only when deleting all owned state is intended.
    Transport failures can also propagate rather than becoming result issues.

    SQLite-backed disk estimates (for ``"ca_eccc"`` or unsorted ``"cl_dga"``
    inputs) require ``SQLITE_TMPDIR`` and ``TMPDIR`` to be set before Python
    starts and unchanged for the process lifetime. SQLite can cache those
    settings. If they changed after startup, restart Python with the intended
    environment before downloading; admission cannot recover the old state.

    When a provider establishes a ``source_vintage``, an existing compiled
    store that passes validation supplies it so the provider can refuse a
    download whose published history would regress; undated bulk providers (such
    as ``"cl_dga"``) preserve ``source_vintage`` as ``None``. An existing store
    that fails validation does not block the call, because ``download`` is how
    such a store is rebuilt.

    The store is written under ``RIVRETRIEVE_CACHE_DIR`` when that variable is
    set in the environment or the working directory ``.env`` file, otherwise
    under the platform's user cache directory. ``cache_status`` and
    ``clear_cache`` resolve the same location.
    """
    from rivretrieve._internal.bulk import download as bulk_download

    return bulk_download(provider, max_quota_wait=max_quota_wait, policy=policy)


def cache_status(provider: str):
    """Inspect one provider's local observation store without source access.

    Parameters
    ----------
    provider : str
        Registered provider identifier, for a live or bulk store.

    Returns
    -------
    StoreStatus
        Resolved path, committed generation and metadata-checked manifest,
        interrupted paths, cleanup residue and local ownership. Observation bytes
        are not audited when recorded file witnesses match; a copied store whose
        witnesses differ is verified in full once before updating local witnesses.
        ``present`` means committed data exists; ``interrupted`` means recognized
        unfinished work exists without committed data. Only ``absent`` means
        neither exists. Coverage describes established successful intervals, not
        continuous observations or a permanent retrieval history.

    Raises
    ------
    TypeError
        If provider is not a nonempty string.
    UnknownProviderError
        If provider is not registered.
    ObservationStoreRefusedError
        If committed metadata is malformed or its publication identity changed.
    StoreLifecycleError
        If the journal is malformed or managed paths are unsafe.
    OSError
        If local file operations fail.
    ValueError
        If ``RIVRETRIEVE_CACHE_DIR`` is set to a blank value.
    """
    from rivretrieve._internal.bulk import cache_status as bulk_cache_status

    return bulk_cache_status(provider)


def clear_cache(provider: str):
    """Delete one provider's compiled observation store or accumulated live store.

    Parameters
    ----------
    provider : str
        Registered provider identifier. This call is explicit destructive consent.

    Returns
    -------
    CacheClearResult
        Provider identifier, store path, whether anything existed, total bytes
        removed and every removed path. Includes recognized pending publisher
        downloads, staging, previous generations and transaction workspaces.
        The permanent coordination file remains.

    Raises
    ------
    TypeError
        If provider is not a nonempty string.
    UnknownProviderError
        If provider is not registered.
    BulkArtifactCleanupRefusedError
        If the pending-download namespace is symlinked or contains an unsafe entry.
    StoreLifecycleError
        If ownership is active or ambiguous, or a managed provider path is unsafe.
    OSError
        If deletion fails. This operation is not transactional.
    ValueError
        If ``RIVRETRIEVE_CACHE_DIR`` is set to a blank value.

    Notes
    -----
    This destructive action also removes preserved pending publisher downloads
    and recognized staging, previous generations and transaction workspaces,
    allowing a retry after interrupted retrieval or failed compilation. It does not download replacement
    data. It removes symlinks themselves rather than following them.
    Unrelated sibling paths are not removed.
    """
    from rivretrieve._internal.bulk import clear_cache as bulk_clear_cache

    return bulk_clear_cache(provider)


def audit_cache(provider: str):
    """Check every file and observation in one committed local store.

    Parameters
    ----------
    provider : str
        Registered live or bulk provider identifier.

    Returns
    -------
    CacheAuditResult
        Provider, path, generation identity, UTC check time and counts of
        partitions, rows and bytes checked. Return means all local integrity
        and consistency checks passed for that generation.

    Raises
    ------
    ObservationStoreRefusedError
        If data is absent, incompatible, malformed or changed since publication.
    StoreLifecycleError
        If active ownership or interrupted publication prevents an unambiguous
        audit. Inspect ``cache_status`` and use ``recover_cache`` first.

    Notes
    -----
    This operation makes no source request and does not repeat certification
    against original publisher artifacts. If a copied store's local file
    witnesses have not yet been updated, successful verification records the
    new local witnesses in ``integrity.json``. It can read the whole national
    dataset. ``cache_status`` does not perform this complete check when
    recorded file witnesses already match.
    """
    from rivretrieve._internal.bulk import _cache_registration
    from rivretrieve._internal.store.integrity import audit_store
    from rivretrieve._internal.store.reader import require_readable_store

    provider_id, root = _cache_registration(provider)
    require_readable_store(root)
    return audit_store(root, provider_id)


def recover_cache(provider: str):
    """Finish interrupted local work without downloading observations.

    Parameters
    ----------
    provider : str
        Registered live or bulk provider identifier.

    Returns
    -------
    CacheRecoveryResult
        Provider, canonical path, resulting status and actions taken. Recovery
        validates committed data before preserving or restoring it. Uncommitted
        first-install staging is discarded; it is never promoted to a store.

    Raises
    ------
    StoreLifecycleError
        If ownership is active or ambiguous, or surviving paths do not establish
        which generation was committed. No guess-based restoration is performed.
    ObservationStoreRefusedError
        If the committed generation fails its complete local audit.
    OSError
        If local restoration or cleanup fails. Inspect status before retrying.

    Notes
    -----
    Recovery coordinates with writers and clear. It can read every observation
    byte. It preserves source-selection facts and never merges old and new bulk
    snapshots. Use ``clear_cache`` only when removal of all owned data is intended.
    """
    from rivretrieve._internal.bulk import _cache_registration
    from rivretrieve._internal.store.integrity import audit_store
    from rivretrieve._internal.store.lifecycle import recover_store
    from rivretrieve._internal.store.reader import CacheRecoveryResult, StoreReader

    provider_id, root = _cache_registration(provider)
    actions = recover_store(root, lambda path: audit_store(StoreRoot(path), provider_id, allow_pending=True))
    return CacheRecoveryResult(provider_id, root, StoreReader().status(root, provider_id), actions)
