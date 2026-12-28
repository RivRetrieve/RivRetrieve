"""provider dispatch : ProviderRegistration × ObservationRequest → ObservationResult."""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import polars as pl

from rivretrieve._internal.catalogue_reader import CatalogueReader
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.store import CatalogueStore, MemoryCatalogueStore
from rivretrieve._internal.driver import (
    PlannedAcquisitionProvider,
    drive,
    drive_store,
)
from rivretrieve._internal.driver.reuse import _finite_selector_assessments
from rivretrieve._internal.engine import CanonicalRowsSchema, ProductWindowDeclarations, ProviderConfig, RequestedWindow
from rivretrieve._internal.engine import ObservationRequest as EngineObservationRequest
from rivretrieve._internal.issues import (
    FatalContractError,
    Issue,
    ObservationsUnavailableError,
    apply_on_issue,
)
from rivretrieve._internal.observations import (
    ObservationProvenance,
    ObservationResult,
    ReceiptMode,
    Receipts,
)
from rivretrieve._internal.observations import ObservationRequest as LegacyObservationRequest
from rivretrieve._internal.primitives import CacheMode, OnIssue, ProductId, ProviderId
from rivretrieve._internal.provider_info import ProviderInfo
from rivretrieve._internal.provider_module import ProviderModule
from rivretrieve._internal.quota import CumulativeWaitBudget, QuotaCoordinator
from rivretrieve._internal.request_policy import EffectiveServicePolicy
from rivretrieve._internal.results import CatalogResult
from rivretrieve._internal.source_annotations import with_annotations
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.store import StoreReader, StoreRoot
from rivretrieve._internal.transport import _SystemClock

if TYPE_CHECKING:
    from rivretrieve._internal.providers.registration import (
        BulkStore,
        CredentialExchangeBinding,
        CredentialHeaderBinding,
        LiveStages,
        PublicArchiveAccess,
    )
    from rivretrieve._internal.request_policy import PublisherServicePolicy
    from rivretrieve._internal.transport import Transport

_PROVIDER_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class _PlannedProviderModule(PlannedAcquisitionProvider, Protocol):
    window_declarations: ProductWindowDeclarations
    observation_source: str


type EngineProviderModule = _PlannedProviderModule


class UnknownProviderError(FatalContractError):
    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        super().__init__(f"Provider is not registered: {provider_id}")


def _unestablished_terms_issues(
    provider_id: ProviderId, license: str | None, citation: str | None
) -> tuple[Issue, ...]:
    """unestablished terms : ProviderId × OptionalLicense × OptionalCitation → Issues (pure)."""
    return tuple(
        Issue(
            severity="info",
            code=f"provenance.{kind}_not_established",
            message=f"RivRetrieve has not yet established the {kind} for provider {provider_id}.",
            details={"field": kind},
            provider_id=provider_id,
        )
        for kind, value in (("license", license), ("citation", citation))
        if value is None
    )


@dataclass(frozen=True)
class _ProviderHandle:
    provider_id: ProviderId
    _catalogue_store: CatalogueStore
    _module: ProviderModule | None = None
    _eager_stages: PlannedAcquisitionProvider | None = None
    _eager_observation_source: str | None = None
    _live_spec: LiveStages | None = None
    _eager_store_config: ProviderConfig | None = None
    _store_root: StoreRoot | None = None
    _bulk_operations: BulkStore | None = None
    required_credentials: tuple[str, ...] = ()
    optional_credentials: tuple[str, ...] = ()
    credential_headers: tuple[CredentialHeaderBinding, ...] = ()
    credential_exchange: CredentialExchangeBinding | None = None
    public_archive_access: PublicArchiveAccess | None = None
    service_policies: tuple[PublisherServicePolicy, ...] = ()
    countries: tuple[str, ...] = ()
    _reader: StoreReader | None = None
    _validation_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False, compare=False)
    _validated_live: list[PlannedAcquisitionProvider] = field(
        default_factory=list, init=False, repr=False, compare=False
    )
    _validated_store: list[ProviderConfig] = field(default_factory=list, init=False, repr=False, compare=False)

    @property
    def _artifact(self) -> PackagedCatalogArtifact:
        return self._catalogue_store.load_full_artifact()

    @property
    def _stages(self) -> PlannedAcquisitionProvider | None:
        if self._live_spec is not None:
            if not self._validated_live:
                with self._validation_lock:
                    if not self._validated_live:
                        from rivretrieve._internal.providers.registration import _validate_live_stages_contract

                        stages = self._live_spec.stages
                        _validate_live_stages_contract(
                            str(self.provider_id),
                            stages,
                            public_archive_access=self.public_archive_access,
                        )
                        self._validated_live.append(stages)
            return self._validated_live[0]
        return self._eager_stages

    @property
    def _observation_source(self) -> str | None:
        if self._live_spec is not None:
            stages = self._stages
            assert stages is not None
            return self._live_spec.stages.observation_source
        return self._eager_observation_source

    @property
    def _store_config(self) -> ProviderConfig | None:
        if self._bulk_operations is not None:
            if not self._validated_store:
                with self._validation_lock:
                    if not self._validated_store:
                        from rivretrieve._internal.providers.registration import _validate_bulk_store_contract

                        config = self._bulk_operations.config
                        _validate_bulk_store_contract(config)
                        self._validated_store.append(config)
            return self._validated_store[0]
        return self._eager_store_config

    @property
    def _is_bulk_provider(self) -> bool:
        return self._bulk_operations is not None or self._eager_store_config is not None

    def info(self) -> ProviderInfo:
        return ProviderInfo.from_row(self._catalogue_store.provider_info())

    def products(
        self,
        *,
        observed_property: str | None = None,
        frequency: str | None = None,
        statistic: str | None = None,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return CatalogueReader(self._catalogue_store, self.provider_id).read_products(
            observed_property=observed_property,
            frequency=frequency,
            statistic=statistic,
            on_issue=on_issue,
        )

    def stations(
        self,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return CatalogueReader(self._catalogue_store, self.provider_id).read_stations(on_issue=on_issue)

    def station_products(
        self,
        stations: Sequence[str] | None = None,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return CatalogueReader(self._catalogue_store, self.provider_id).read_station_products(
            stations,
            on_issue=on_issue,
        )

    def observations(
        self,
        *,
        stations: str | Sequence[str],
        products: str | Sequence[str],
        start: object,
        end: object,
        on_issue: OnIssue = "warn",
        receipts: ReceiptMode = ReceiptMode.OMIT,
        transport: Transport | None = None,
        cache: CacheMode = "bypass",
        store: StoreRoot | None = None,
        scope: SeriesScope | None = None,
        known_series: tuple[SourceSeries, ...] = (),
        inventories: tuple[InventorySnapshot, ...] = (),
        station_products: tuple[tuple[str, str], ...] | None = None,
        credential_names: tuple[str, ...] | None = None,
        service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
        service_transports: Mapping[str, Transport] | None = None,
        default_service_id: str | None = None,
        coordinator: QuotaCoordinator | None = None,
        wait_budget: CumulativeWaitBudget | None = None,
        account_keys: Mapping[str, str] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ObservationResult:
        if self._stages is None and self._store_config is None:
            if self._module is not None:
                raise ObservationsUnavailableError(f"Provider {self.provider_id} has no observation stages registered")
            raise ObservationsUnavailableError(f"Provider {self.provider_id} has no observations registered")
        request = LegacyObservationRequest.from_inputs(
            provider_id=self.provider_id,
            stations=stations,
            products=products,
            start=start,
            end=end,
        )
        if self._stages is not None:
            if self._observation_source is None:
                raise FatalContractError(f"Provider {self.provider_id} has engine stages without an observation source")
            result = self._drive_engine(
                request,
                self._stages,
                self._observation_source,
                receipts=receipts,
                transport=transport,
                cache=cache,
                store=store,
                scope=scope,
                known_series=known_series,
                inventories=inventories,
                station_products=station_products,
                credential_names=credential_names,
                service_policies=service_policies,
                service_transports=service_transports,
                default_service_id=default_service_id,
                coordinator=coordinator,
                wait_budget=wait_budget,
                account_keys=account_keys,
                cancel_event=cancel_event,
            )
        elif self._store_config is not None and self._store_root is not None:
            if cache == "refresh":
                raise FatalContractError(
                    f"Provider {self.provider_id} uses a compiled store; refresh requires "
                    f'rivretrieve.download("{self.provider_id}"). No transfer was started.'
                )
            from rivretrieve._internal.store.reader import _canonical_store_root

            target_store = _canonical_store_root(self._store_root if store is None else store)
            result = self._drive_store(
                request,
                self._store_config,
                target_store,
                receipts=receipts,
                scope=scope,
                known_series=known_series,
                inventories=inventories,
                station_products=station_products,
            )
        else:
            raise ObservationsUnavailableError(f"Provider {self.provider_id} has no observation stages registered")
        apply_on_issue(result.issues, on_issue)
        return result

    def _drive_engine(
        self,
        request: LegacyObservationRequest,
        stages: PlannedAcquisitionProvider,
        observation_source: str,
        *,
        receipts: ReceiptMode = ReceiptMode.OMIT,
        transport: Transport | None = None,
        cache: CacheMode = "bypass",
        store: StoreRoot | None = None,
        scope: SeriesScope | None = None,
        known_series: tuple[SourceSeries, ...] = (),
        inventories: tuple[InventorySnapshot, ...] = (),
        station_products: tuple[tuple[str, str], ...] | None = None,
        credential_names: tuple[str, ...] | None = None,
        service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
        service_transports: Mapping[str, Transport] | None = None,
        default_service_id: str | None = None,
        coordinator: QuotaCoordinator | None = None,
        wait_budget: CumulativeWaitBudget | None = None,
        account_keys: Mapping[str, str] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ObservationResult:
        engine_request = EngineObservationRequest(
            provider_id=self.provider_id,
            stations=request.stations,
            products=tuple(ProductId(product_id) for product_id in request.products),
            window=RequestedWindow(
                start=request.start,
                end=request.end,
            ),
            scope=scope,
            known_series=known_series,
            inventories=inventories,
            station_products=(
                None
                if station_products is None
                else tuple((station, ProductId(product_id)) for station, product_id in station_products)
            ),
        )
        requested_at = _SystemClock().utcnow()
        provider_info = self.info()
        provenance_issues = _unestablished_terms_issues(self.provider_id, provider_info.license, provider_info.citation)
        assembled = drive(
            engine_request,
            stages,
            provenance=ObservationProvenance(
                source=observation_source,
                provider_id=self.provider_id,
                catalogue_version=provider_info.catalogue_version,
                catalogue_provenance_sha256=self._catalogue_store.provenance_sha256(),
                license=provider_info.license,
                citation=provider_info.citation,
                requested_at=requested_at,
                request={
                    "stations": list(request.stations),
                    "products": list(request.products),
                    "start": request.start.isoformat(),
                    "end": request.end.isoformat(),
                },
            ),
            receipts=receipts,
            transport=transport,
            credential_names=self.required_credentials if credential_names is None else credential_names,
            cache=cache,
            store=store,
            reader=self._reader,
            service_policies=service_policies,
            service_transports=service_transports,
            default_service_id=default_service_id,
            coordinator=coordinator,
            wait_budget=wait_budget,
            account_keys=account_keys,
            cancel_event=cancel_event,
        )
        return with_annotations(
            ObservationResult(
                data=assembled.canonical_rows,
                source_series=assembled.source_series,
                inventories=assembled.inventories,
                outcomes=assembled.outcomes,
                supporting_outcomes=assembled.supporting_outcomes,
                scope=assembled.scope,
                provenance=assembled.provenance,
                issues=(*assembled.issues, *provenance_issues),
                receipts=assembled.receipts,
            ),
            assembled.annotations,
        )

    def _drive_store(
        self,
        request: LegacyObservationRequest,
        config: ProviderConfig,
        store: StoreRoot,
        *,
        receipts: ReceiptMode = ReceiptMode.OMIT,
        scope: SeriesScope | None = None,
        known_series: tuple[SourceSeries, ...] = (),
        inventories: tuple[InventorySnapshot, ...] = (),
        station_products: tuple[tuple[str, str], ...] | None = None,
        service_policies: Mapping[str, EffectiveServicePolicy] | None = None,
        service_transports: Mapping[str, Transport] | None = None,
        default_service_id: str | None = None,
        coordinator: QuotaCoordinator | None = None,
        wait_budget: CumulativeWaitBudget | None = None,
        account_keys: Mapping[str, str] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ObservationResult:
        engine_request = EngineObservationRequest(
            provider_id=self.provider_id,
            stations=request.stations,
            products=tuple(ProductId(product_id) for product_id in request.products),
            window=RequestedWindow(start=request.start, end=request.end),
            scope=scope,
            known_series=known_series,
            inventories=inventories,
            station_products=(
                None
                if station_products is None
                else tuple((station, ProductId(product_id)) for station, product_id in station_products)
            ),
        )
        requested_at = _SystemClock().utcnow()
        provider_info = self.info()
        from rivretrieve._internal.store.reader import require_readable_store

        require_readable_store(store)
        if not Path(store).exists():
            issue = Issue(
                severity="warning",
                code="bulk.store_missing",
                message=(
                    f"No compiled observation store exists for {self.provider_id}. "
                    f'Run rivretrieve.download("{self.provider_id}") to download and compile it.'
                ),
                details={
                    "command": f'rivretrieve.download("{self.provider_id}")',
                    "store": str(store),
                },
                provider_id=self.provider_id,
            )
            requested_scope = scope or SeriesScope(
                provider_ids=(str(self.provider_id),), station_ids=request.stations, product_ids=request.products
            )
            window = SeriesWindow(
                start=datetime.fromisoformat(request.start.isoformat()),
                end=datetime.fromisoformat(request.end.isoformat()),
            )
            outcomes: list[RetrievalOutcome] = []
            assessments: list[tuple[SeriesScope, SeriesWindow]] = []
            issues = [
                issue,
                *_unestablished_terms_issues(self.provider_id, provider_info.license, provider_info.citation),
            ]
            for station, product_id in engine_request.pairs:
                product = str(product_id)
                assessments.append(
                    (
                        requested_scope.model_copy(
                            update={
                                "provider_ids": (str(self.provider_id),),
                                "station_ids": (station,),
                                "product_ids": (product,),
                            }
                        ),
                        window,
                    )
                )
                members = tuple(
                    definition
                    for definition in known_series
                    if definition.station_id == station
                    and definition.product_id == product
                    and requested_scope.matches(definition)
                )
                # Explicit missing members are accounted for by the shared
                # finite-selector assessment, not an anonymous duplicate.
                targets = members or ((None,) if requested_scope.restriction is RestrictionKind.ALL else ())
                for definition in targets:
                    series_id = definition.series_id if definition is not None else None
                    outcomes.append(
                        RetrievalOutcome(
                            outcome_id=stable_id(
                                str(self.provider_id),
                                station,
                                product,
                                series_id,
                                window.model_dump_json(),
                                requested_at.isoformat(),
                                issue.code,
                            ),
                            series_id=series_id,
                            station_id=station,
                            product_id=product,
                            window=window,
                            status=OutcomeStatus.UNRESOLVED,
                            facts_ids=tuple(
                                facts.facts_id for facts in definition.facts if requested_scope.matches_facts(facts)
                            )
                            if definition is not None
                            else (),
                            reason=issue.message,
                        )
                    )
            _finite_selector_assessments(
                self.provider_id,
                assessments,
                {definition.series_id: definition for definition in known_series},
                [],  # No compiled inventory was acquired from a missing store.
                outcomes,
                issues,
            )
            return ObservationResult(
                data=pl.DataFrame(schema=CanonicalRowsSchema.polars_schema),
                source_series=known_series,
                inventories=inventories,
                outcomes=tuple(outcomes),
                scope=requested_scope,
                provenance=ObservationProvenance(
                    source="local",
                    provider_id=self.provider_id,
                    catalogue_version=provider_info.catalogue_version,
                    catalogue_provenance_sha256=self._catalogue_store.provenance_sha256(),
                    license=provider_info.license,
                    citation=provider_info.citation,
                    requested_at=requested_at,
                    request={
                        "stations": list(request.stations),
                        "products": list(request.products),
                        "start": request.start.isoformat(),
                        "end": request.end.isoformat(),
                    },
                ),
                issues=tuple(issues),
                receipts=Receipts(provider_id=self.provider_id, entries=()),
            )
        assembled = drive_store(
            engine_request,
            config,
            store,
            provenance=ObservationProvenance(
                source="local",
                provider_id=self.provider_id,
                catalogue_version=provider_info.catalogue_version,
                catalogue_provenance_sha256=self._catalogue_store.provenance_sha256(),
                license=provider_info.license,
                citation=provider_info.citation,
                requested_at=requested_at,
                request={
                    "stations": list(request.stations),
                    "products": list(request.products),
                    "start": request.start.isoformat(),
                    "end": request.end.isoformat(),
                },
            ),
            receipts=receipts,
            reader=self._reader,
        )
        provenance_issues = _unestablished_terms_issues(self.provider_id, provider_info.license, provider_info.citation)
        return with_annotations(
            ObservationResult(
                data=assembled.canonical_rows,
                source_series=assembled.source_series,
                inventories=assembled.inventories,
                outcomes=assembled.outcomes,
                supporting_outcomes=assembled.supporting_outcomes,
                scope=assembled.scope,
                provenance=assembled.provenance,
                issues=(*assembled.issues, *provenance_issues),
                receipts=assembled.receipts,
            ),
            assembled.annotations,
        )

    def __getattr__(self, name: str) -> object:
        """Forward provider-specific extras to the module.

        Protocol methods are resolved normally (defined above).
        Any other attribute is delegated to the provider module when it exists,
        allowing provider-specific methods such as ``cache_status()`` or
        ``refresh_cache()`` to be called through the handle without adding them
        to the shared Protocol.
        """
        module = object.__getattribute__(self, "_module")
        if module is not None and hasattr(module, name):
            return getattr(module, name)
        raise AttributeError(f"Provider '{object.__getattribute__(self, 'provider_id')}' has no attribute '{name}'")


@dataclass(frozen=True)
class _ProviderRecord:
    provider_id: ProviderId
    catalogue_store: CatalogueStore
    handle: _ProviderHandle

    @property
    def artifact(self) -> PackagedCatalogArtifact:
        return self.catalogue_store.load_full_artifact()


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, _ProviderRecord] = {}
        self._clear_generation = 0

    @property
    def clear_generation(self) -> int:
        """Return a token that changes whenever all registrations are cleared."""
        return self._clear_generation

    def register_lazy(
        self,
        provider_id: str,
        catalogue_store: CatalogueStore,
        *,
        live_spec: LiveStages | None = None,
        observation_store: StoreRoot | None = None,
        bulk_operations: BulkStore | None = None,
        countries: tuple[str, ...] = (),
        required_credentials: tuple[str, ...] = (),
        optional_credentials: tuple[str, ...] = (),
        credential_headers: tuple[CredentialHeaderBinding, ...] = (),
        credential_exchange: CredentialExchangeBinding | None = None,
        public_archive_access: PublicArchiveAccess | None = None,
        service_policies: tuple[PublisherServicePolicy, ...] = (),
    ) -> _ProviderHandle:
        if not _PROVIDER_ID_PATTERN.fullmatch(provider_id):
            raise FatalContractError(f"Provider ID has invalid format: {provider_id}")
        if provider_id in self._providers:
            raise FatalContractError(f"Provider ID is already registered: {provider_id}")
        if live_spec is not None and bulk_operations is not None:
            raise FatalContractError("Register either provider stages or an observation store, not both")
        if (bulk_operations is None) != (observation_store is None):
            raise FatalContractError("Bulk registration requires both config and observation store")
        typed_provider_id = ProviderId(provider_id)
        handle = _ProviderHandle(
            provider_id=typed_provider_id,
            _catalogue_store=catalogue_store,
            _live_spec=live_spec,
            _store_root=observation_store,
            _bulk_operations=bulk_operations,
            countries=countries,
            required_credentials=required_credentials,
            optional_credentials=optional_credentials,
            credential_headers=credential_headers,
            credential_exchange=credential_exchange,
            public_archive_access=public_archive_access,
            service_policies=service_policies,
        )
        self._providers[provider_id] = _ProviderRecord(
            provider_id=typed_provider_id,
            catalogue_store=catalogue_store,
            handle=handle,
        )
        return handle

    def register(
        self,
        provider_id: str,
        packaged_artifact: PackagedCatalogArtifact,
        provider_module: ProviderModule | None = None,
        *,
        engine_provider_module: EngineProviderModule | None = None,
        bulk_config: ProviderConfig | None = None,
        observation_store: StoreRoot | None = None,
        bulk_operations: BulkStore | None = None,
        countries: tuple[str, ...] = (),
        required_credentials: tuple[str, ...] = (),
        optional_credentials: tuple[str, ...] = (),
        credential_headers: tuple[CredentialHeaderBinding, ...] = (),
        credential_exchange: CredentialExchangeBinding | None = None,
        public_archive_access: PublicArchiveAccess | None = None,
        service_policies: tuple[PublisherServicePolicy, ...] = (),
    ) -> _ProviderHandle:
        if not _PROVIDER_ID_PATTERN.fullmatch(provider_id):
            raise FatalContractError(f"Provider ID has invalid format: {provider_id}")

        artifact_provider_id = packaged_artifact.provider_info["provider_id"]
        if artifact_provider_id != provider_id:
            raise FatalContractError(
                f"Registered provider ID {provider_id} does not match artifact provider_id {artifact_provider_id}"
            )

        if provider_id in self._providers:
            raise FatalContractError(f"Provider ID is already registered: {provider_id}")

        if provider_module is not None and engine_provider_module is not None:
            raise FatalContractError("Register either provider_module or engine_provider_module, not both")
        if (bulk_config is None) != (observation_store is None):
            raise FatalContractError("Bulk registration requires both config and observation store")
        if bulk_operations is not None and bulk_config is None:
            raise FatalContractError("Bulk operations require config and observation store")
        if engine_provider_module is not None and bulk_config is not None:
            raise FatalContractError("Register either provider stages or an observation store, not both")
        if bulk_config is not None and (bulk_config.cache is None or bulk_config.cache.store is None):
            raise FatalContractError("Bulk provider config must declare an observation store")

        typed_provider_id = ProviderId(provider_id)
        registered_module: ProviderModule | None
        stages: PlannedAcquisitionProvider | None
        observation_source: str | None
        if engine_provider_module is not None:
            registered_module = None
            stages = engine_provider_module
            observation_source = engine_provider_module.observation_source
        else:
            registered_module = provider_module
            stages = None
            observation_source = None
        store = MemoryCatalogueStore(packaged_artifact)
        handle = _ProviderHandle(
            provider_id=typed_provider_id,
            _catalogue_store=store,
            _module=registered_module,
            _eager_stages=stages,
            _eager_observation_source=observation_source,
            _eager_store_config=bulk_config,
            _store_root=observation_store,
            _bulk_operations=bulk_operations,
            countries=countries,
            required_credentials=required_credentials,
            optional_credentials=optional_credentials,
            credential_headers=credential_headers,
            credential_exchange=credential_exchange,
            public_archive_access=public_archive_access,
            service_policies=service_policies,
        )
        self._providers[provider_id] = _ProviderRecord(
            provider_id=typed_provider_id,
            catalogue_store=store,
            handle=handle,
        )
        return handle

    def get(self, provider_id: str) -> _ProviderHandle:
        try:
            return self._providers[provider_id].handle
        except KeyError as exc:
            raise UnknownProviderError(provider_id) from exc

    def list_provider_ids(self) -> list[str]:
        return sorted(self._providers)

    def iter_records(self) -> tuple[_ProviderRecord, ...]:
        return tuple(self._providers[provider_id] for provider_id in self.list_provider_ids())

    def unregister(self, provider_id: str) -> None:
        if provider_id not in self._providers:
            raise UnknownProviderError(provider_id)
        del self._providers[provider_id]

    def clear(self) -> None:
        self._providers.clear()
        self._clear_generation += 1


_registry = ProviderRegistry()
