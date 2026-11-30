from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.store import CatalogueStore, MemoryCatalogueStore
from rivretrieve._internal.primitives import OnIssue, ProviderId
from rivretrieve._internal.results import CatalogResult


@dataclass(frozen=True)
class CatalogueReader:
    source: PackagedCatalogArtifact | CatalogueStore
    provider_id: ProviderId | None = None

    def __init__(
        self,
        source: PackagedCatalogArtifact | CatalogueStore | None = None,
        provider_id: ProviderId | str | None = None,
        *,
        artifact: PackagedCatalogArtifact | None = None,
    ) -> None:
        if artifact is not None:
            if source is not None:
                raise TypeError("CatalogueReader accepts either source or artifact, not both")
            resolved_source: PackagedCatalogArtifact | CatalogueStore = artifact
        elif source is not None:
            resolved_source = source
        else:
            raise TypeError("CatalogueReader requires a source or artifact")
        if provider_id is None:
            resolved_provider = (
                resolved_source.provider_info.get("provider_id")
                if isinstance(resolved_source, PackagedCatalogArtifact)
                else resolved_source.provider_id
            )
            pid_obj = ProviderId(str(resolved_provider)) if isinstance(resolved_provider, str) else None
        else:
            pid_obj = ProviderId(str(provider_id))
        object.__setattr__(self, "source", resolved_source)
        object.__setattr__(self, "provider_id", pid_obj)

    @property
    def artifact(self) -> PackagedCatalogArtifact:
        if isinstance(self.source, PackagedCatalogArtifact):
            return self.source
        return self.source.load_full_artifact()

    def _store(self) -> CatalogueStore:
        if isinstance(self.source, PackagedCatalogArtifact):
            return MemoryCatalogueStore(self.source)
        return self.source

    def _with_provider_id[T](self, result: CatalogResult[T]) -> CatalogResult[T]:
        if self.provider_id is None or result.provenance.provider_id == self.provider_id:
            return result
        return result.model_copy(
            update={"provenance": result.provenance.model_copy(update={"provider_id": self.provider_id})}
        )

    def read_products(
        self,
        *,
        observed_property: str | None = None,
        frequency: str | None = None,
        statistic: str | None = None,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return self._with_provider_id(
            self._store().read_products(
                observed_property=observed_property,
                frequency=frequency,
                statistic=statistic,
                on_issue=on_issue,
            )
        )

    def read_stations(
        self,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return self._with_provider_id(self._store().read_stations(on_issue=on_issue))

    def read_station_products(
        self,
        stations: Sequence[str] | None = None,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        return self._with_provider_id(
            self._store().read_station_products(
                None if stations is None else list(stations),
                on_issue=on_issue,
            )
        )
