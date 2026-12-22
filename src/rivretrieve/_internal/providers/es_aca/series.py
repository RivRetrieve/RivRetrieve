"""Official Spain (Catalonia) ACA (``es_aca``) series identity, physical facts, and row parsing.

Kept free of network, filesystem, and catalogue-builder I/O so offline catalogue
generation, private source certification, and future Step 4–5 Socrata retrieval
share one deterministic contract across the three admitted Generalitat de
Catalunya Socrata views:

- ``hprm-xuw7``: daily mean river discharge (``Cabal riu``, ``m³/s``) and stage
  (``Nivell riu``, ``m``), 2000–present.
- ``mmzz-keb8`` (1996–2009) + ``9evs-b5nk`` (2010–2019): unified 5-minute
  river discharge and stage sharing one continuous ``_BDX`` ``codi_variable``
  identity namespace across the 2009/2010 view boundary.

Every published ``codi_variable`` is preserved as a distinct 1:N ``SourceSeries``
(``published_id=codi_variable``, ``variant=codi_variable``) so parallel streams
(such as main-channel vs. fish ladder, canal total, or spillway) are never
collapsed. Every published row is preserved verbatim in source order without
deduplicating, dropping, or ranking ``nivell_qualitat``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from typing import TYPE_CHECKING, Literal, cast

import polars as pl

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.providers.es_aca.annotations import ES_ACA_QUALITY_SCHEMA
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

PROVIDER_ID = "es_aca"
DAILY_NAMESPACE = "es_aca.socrata.hprm_xuw7.codi_variable"
FIVE_MIN_NAMESPACE = "es_aca.socrata.five_min.codi_variable"

CATALOGUE_VIEWS_EVIDENCE = "catalogue:es_aca:source.product.socrata_views"
CATALOGUE_SERIES_FACTS_EVIDENCE = "catalogue:es_aca:source.product.series_physical_meaning"
CATALOGUE_SERIES_IDENTITY_EVIDENCE = "catalogue:es_aca:source.series.identity_and_quality"

_ISO_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T00:00:00(?:\.000)?)?$")
_HORA_RE = re.compile(r"^(\d{2}):(\d{2})$")


@dataclass(frozen=True, slots=True)
class EsAcaProductSpec:
    """Verified ACA Socrata product coordinate, unit, and temporal contract."""

    product_id: Literal["daily_discharge", "daily_stage", "5min_discharge", "5min_stage"]
    native_id: str
    namespace: str
    tipus_variable: Literal["Cabal riu", "Nivell riu"]
    observed_property: Literal["discharge", "stage"]
    source_unit: Literal["m³/s", "m"]
    normalized_unit: Literal["m3/s", "m"]
    target_unit: Literal["m3/s", "m"]
    cadence: Literal["daily", "5min"]
    catalogue_description: str
    avail_col: str
    start_col: str
    end_col: str
    reason_prefix: str


PRODUCT_SPECS: tuple[EsAcaProductSpec, ...] = (
    EsAcaProductSpec(
        product_id="daily_discharge",
        native_id="hprm-xuw7:Cabal riu",
        namespace=DAILY_NAMESPACE,
        tipus_variable="Cabal riu",
        observed_property="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        cadence="daily",
        catalogue_description="ACA daily mean river discharge (Cabal riu) from Socrata view hprm-xuw7",
        avail_col="daily_discharge_available",
        start_col="daily_discharge_start",
        end_col="daily_discharge_end",
        reason_prefix="Empirical hprm-xuw7 daily census (Cabal riu)",
    ),
    EsAcaProductSpec(
        product_id="daily_stage",
        native_id="hprm-xuw7:Nivell riu",
        namespace=DAILY_NAMESPACE,
        tipus_variable="Nivell riu",
        observed_property="stage",
        source_unit="m",
        normalized_unit="m",
        target_unit="m",
        cadence="daily",
        catalogue_description="ACA daily mean river stage (Nivell riu) from Socrata view hprm-xuw7",
        avail_col="daily_stage_available",
        start_col="daily_stage_start",
        end_col="daily_stage_end",
        reason_prefix="Empirical hprm-xuw7 daily census (Nivell riu)",
    ),
    EsAcaProductSpec(
        product_id="5min_discharge",
        native_id="mmzz-keb8+9evs-b5nk:Cabal riu",
        namespace=FIVE_MIN_NAMESPACE,
        tipus_variable="Cabal riu",
        observed_property="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        cadence="5min",
        catalogue_description=(
            "ACA 5-minute river discharge (Cabal riu) unified across Socrata views mmzz-keb8 (1996-2009) "
            "and 9evs-b5nk (2010-2019)"
        ),
        avail_col="5min_discharge_available",
        start_col="5min_discharge_start",
        end_col="5min_discharge_end",
        reason_prefix="Empirical mmzz-keb8/9evs-b5nk 5-min census (Cabal riu)",
    ),
    EsAcaProductSpec(
        product_id="5min_stage",
        native_id="mmzz-keb8+9evs-b5nk:Nivell riu",
        namespace=FIVE_MIN_NAMESPACE,
        tipus_variable="Nivell riu",
        observed_property="stage",
        source_unit="m",
        normalized_unit="m",
        target_unit="m",
        cadence="5min",
        catalogue_description=(
            "ACA 5-minute river stage (Nivell riu) unified across Socrata views mmzz-keb8 (1996-2009) "
            "and 9evs-b5nk (2010-2019)"
        ),
        avail_col="5min_stage_available",
        start_col="5min_stage_start",
        end_col="5min_stage_end",
        reason_prefix="Empirical mmzz-keb8/9evs-b5nk 5-min census (Nivell riu)",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, EsAcaProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def product_spec(product_id: str) -> EsAcaProductSpec:
    """Resolve one admitted ``es_aca`` product specification by ``product_id``."""
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported es_aca product_id {product_id!r}")
    return spec


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@lru_cache(maxsize=16)
def physical_facts(product_id: str) -> PhysicalFacts:
    """Return content-addressed verified ``PhysicalFacts`` for one admitted ``es_aca`` product."""
    spec = product_spec(product_id)
    not_established = EvidenceFact(state=EvidenceState.NOT_ESTABLISHED)
    silent_temporal = _source_silent(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)

    if spec.cadence == "daily":
        frequency = _known("P1D", CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
        statistic = _known("mean", CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
        temporal_support = _known("calendar_day", CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
        clipping_axis = ClippingAxis.CALENDAR_DATE
    else:
        frequency = _known("PT5M", CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
        statistic = silent_temporal
        temporal_support = silent_temporal
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP

    if spec.observed_property == "stage":
        vertical_reference = _source_silent(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
        vertical_datum = _source_silent(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE)
    else:
        vertical_reference = not_established
        vertical_datum = not_established

    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known(spec.observed_property, CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE),
        source_unit=_known(spec.source_unit, CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_FACTS_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=None,
        frequency=frequency,
        statistic=statistic,
        temporal_support=temporal_support,
        day_definition=silent_temporal,
        timestamp_anchor=silent_temporal,
        time_zone=silent_temporal,
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=clipping_axis,
        label_time=None,
    )
    facts_id = stable_id(draft.model_dump_json(exclude={"facts_id"}))
    return draft.model_copy(update={"facts_id": facts_id})


def catalogue_source_descriptions() -> SourceDescriptions:
    """Return the four verified product-level catalogue ``SourceDescription`` entries for ``es_aca``."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions

    descriptions = tuple(
        SourceDescription(
            product_id=spec.product_id,
            station_id=None,
            station_ids=(),
            identity_key=(spec.product_id, spec.namespace),
            native_coordinate=spec.native_id,
            identity=SourceIdentity(
                namespace=spec.namespace,
                published_id=None,
                description=spec.catalogue_description,
                origin="catalogue",
                evidence=(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_IDENTITY_EVIDENCE),
            ),
            variant=None,
            facts=(physical_facts(spec.product_id),),
        )
        for spec in PRODUCT_SPECS
    )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=descriptions)


def response_series(
    *,
    station_id: str,
    product_id: str,
    codi_variable: str,
    descripcio_variable: str | None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceSeries:
    """Build or reuse one concrete response-level ``SourceSeries`` keyed on ``codi_variable``."""
    spec = product_spec(product_id)
    facts = physical_facts(spec.product_id)
    identity = SourceIdentity(
        namespace=spec.namespace,
        published_id=codi_variable,
        description=descripcio_variable,
        origin="response",
        evidence=(CATALOGUE_VIEWS_EVIDENCE, CATALOGUE_SERIES_IDENTITY_EVIDENCE),
    )
    series_id = stable_id(
        PROVIDER_ID,
        station_id,
        spec.product_id,
        identity.namespace,
        codi_variable,
    )
    definition = SourceSeries(
        series_id=series_id,
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=spec.product_id,
        identity=identity,
        variant=codi_variable,
        facts=(facts,),
    )
    return reuse_known_series(definition, known_series)


@dataclass(frozen=True, slots=True)
class ParsedSocrataRows:
    """Pure decoded rows, concrete 1:N series definitions, and row-aligned ``es_aca.quality`` annotations."""

    rows: pl.DataFrame
    series: tuple[SourceSeries, ...]
    annotations: AnnotationBundle


def _parse_dia(raw: object) -> date:
    if not isinstance(raw, str) or not _ISO_DATE_PREFIX_RE.fullmatch(raw.strip()):
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has malformed dia {raw!r}")
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has invalid calendar dia {raw!r}") from exc


def _parse_hora(raw: object) -> tuple[int, int]:
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"es_aca 5-minute Socrata row missing string hora: {raw!r}")
    match = _HORA_RE.fullmatch(raw.strip())
    if match is None:
        raise UnsupportedSourceStructureError(f"es_aca 5-minute Socrata row has malformed hora {raw!r}")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise UnsupportedSourceStructureError(f"es_aca 5-minute Socrata row has out-of-range hora {raw!r}")
    return hour, minute


def _parse_valor(raw: object) -> float:
    if raw is None or isinstance(raw, bool):
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has null or boolean valor {raw!r}")
    if isinstance(raw, int | float):
        value = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise UnsupportedSourceStructureError("es_aca Socrata row has blank valor")
        try:
            value = float(text)
        except ValueError as exc:
            raise UnsupportedSourceStructureError(f"es_aca Socrata row has non-numeric valor {raw!r}") from exc
    else:
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has unexpected valor type {type(raw).__name__}")
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has non-finite valor {raw!r}")
    return value


def _parse_nivell_qualitat(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"es_aca Socrata row has non-string nivell_qualitat {type(raw).__name__}")
    text = raw.strip()
    return text or None


def parse_socrata_rows(
    raw_rows: Sequence[object],
    *,
    station_id: str,
    product_id: str,
    known_series: tuple[SourceSeries, ...] = (),
) -> ParsedSocrataRows:
    """Decode raw ACA Socrata JSON rows for one ``(station_id, product_id)`` into canonical rows and annotations.

    Preserves every published ``codi_variable`` as a distinct 1:N ``SourceSeries``
    and preserves every published row verbatim in source order without
    deduplicating, dropping, or ranking ``nivell_qualitat``.
    """
    spec = product_spec(product_id)
    if not raw_rows:
        return ParsedSocrataRows(
            rows=build_rows_frame(
                station_id=station_id,
                product_id=spec.product_id,
                times=[],
                values=[],
                time_zone="unknown",
                series_id="",
                facts_id="",
                source_unit=spec.source_unit,
            ),
            series=(),
            annotations=AnnotationBundle.empty(),
        )

    times: list[datetime] = []
    values: list[float] = []
    series_ids: list[str] = []
    facts_ids: list[str] = []
    qualities: list[str | None] = []
    series_by_code: dict[str, SourceSeries] = {}

    for item in raw_rows:
        if not isinstance(item, Mapping):
            raise UnsupportedSourceStructureError(
                f"es_aca Socrata row must be a JSON object mapping, got {type(item).__name__}"
            )
        row = cast("Mapping[str, object]", item)
        row_station = row.get("codi_estacio")
        if not isinstance(row_station, str) or row_station.strip() != station_id:
            raise UnsupportedSourceStructureError(
                f"es_aca Socrata row codi_estacio {row_station!r} does not match expected {station_id!r}"
            )
        row_var = row.get("tipus_variable")
        if not isinstance(row_var, str) or row_var.strip() != spec.tipus_variable:
            raise UnsupportedSourceStructureError(
                f"es_aca Socrata row tipus_variable {row_var!r} does not match expected {spec.tipus_variable!r}"
            )
        row_unit = row.get("unitat_mesura")
        if not isinstance(row_unit, str) or row_unit.strip() != spec.source_unit:
            raise UnsupportedSourceStructureError(
                f"es_aca Socrata row unitat_mesura {row_unit!r} does not match expected {spec.source_unit!r}"
            )
        raw_code = row.get("codi_variable")
        if not isinstance(raw_code, str) or not raw_code.strip():
            raise UnsupportedSourceStructureError(f"es_aca Socrata row missing/blank codi_variable: {raw_code!r}")
        codi_variable = raw_code.strip()

        raw_desc = row.get("descripcio_variable")
        if raw_desc is not None and not isinstance(raw_desc, str):
            raise UnsupportedSourceStructureError(
                f"es_aca Socrata row has non-string descripcio_variable {type(raw_desc).__name__}"
            )
        descripcio_variable = raw_desc.strip() if isinstance(raw_desc, str) and raw_desc.strip() else None

        day = _parse_dia(row.get("dia"))
        if spec.cadence == "daily":
            timestamp = datetime(day.year, day.month, day.day)
        else:
            hour, minute = _parse_hora(row.get("hora"))
            timestamp = datetime(day.year, day.month, day.day, hour, minute)

        numeric_value = _parse_valor(row.get("valor"))
        quality_code = _parse_nivell_qualitat(row.get("nivell_qualitat"))

        series = series_by_code.get(codi_variable)
        if series is None:
            series = response_series(
                station_id=station_id,
                product_id=spec.product_id,
                codi_variable=codi_variable,
                descripcio_variable=descripcio_variable,
                known_series=known_series,
            )
            if descripcio_variable is not None:
                existing_desc = series.identity.description
                if existing_desc is None:
                    series = series.model_copy(
                        update={"identity": series.identity.model_copy(update={"description": descripcio_variable})}
                    )
                elif existing_desc != descripcio_variable:
                    raise UnsupportedSourceStructureError(
                        f"es_aca Socrata row has conflicting descripcio_variable for codi_variable {codi_variable!r}: "
                        f"{existing_desc!r} != {descripcio_variable!r}"
                    )
            series_by_code[codi_variable] = series
        elif descripcio_variable is not None:
            existing_desc = series.identity.description
            if existing_desc is None:
                series = series.model_copy(
                    update={"identity": series.identity.model_copy(update={"description": descripcio_variable})}
                )
                series_by_code[codi_variable] = series
            elif existing_desc != descripcio_variable:
                raise UnsupportedSourceStructureError(
                    f"es_aca Socrata row has conflicting descripcio_variable for codi_variable {codi_variable!r}: "
                    f"{existing_desc!r} != {descripcio_variable!r}"
                )

        times.append(timestamp)
        values.append(numeric_value)
        series_ids.append(series.series_id)
        facts_ids.append(series.facts[0].facts_id)
        qualities.append(quality_code)

    rows = build_rows_frame(
        station_id=station_id,
        product_id=spec.product_id,
        times=times,
        values=values,
        time_zone="unknown",
        series_id=series_ids,
        facts_id=facts_ids,
        source_unit=spec.source_unit,
    )
    quality_table = ObservationAnnotationTable.from_measured_rows(
        schema=ES_ACA_QUALITY_SCHEMA,
        rows=rows,
        columns={"nivell_qualitat": qualities},
    )
    annotations = AnnotationBundle(
        observation_tables={ES_ACA_QUALITY_SCHEMA.schema_id: quality_table},
    )
    ordered_series = tuple(series_by_code[code] for code in sorted(series_by_code))
    return ParsedSocrataRows(rows=rows, series=ordered_series, annotations=annotations)


__all__ = [
    "CATALOGUE_SERIES_FACTS_EVIDENCE",
    "CATALOGUE_SERIES_IDENTITY_EVIDENCE",
    "CATALOGUE_VIEWS_EVIDENCE",
    "DAILY_NAMESPACE",
    "FIVE_MIN_NAMESPACE",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SPECS_BY_PRODUCT_ID",
    "EsAcaProductSpec",
    "ParsedSocrataRows",
    "catalogue_source_descriptions",
    "parse_socrata_rows",
    "physical_facts",
    "product_spec",
    "response_series",
]
