"""Published Italy (Lombardy) ARPA Lombardia (``it_lombardia``) series identities, physical facts, and pure parsing.

Kept free of network, filesystem, and runtime configuration I/O so Step 2
offline catalogue publication, private source certification, and Steps 4–5
Socrata SODA observation parsing share one deterministic contract across
ARPA Lombardia's four in-scope products:

1. ``stage_validated``: validated historical river/lake stage (``cm`` above
   conventional staff-gauge zero) from ``xubc-puka``, ``gsyu-uxt3``, and
   ``3e8b-w7ay``; ``statistic`` and ``vertical_datum`` stay ``SOURCE_SILENT``.
2. ``stage_live``: near-real-time rolling stage (``cm`` above conventional
   staff-gauge zero) from ``647i-nhxk`` with ``idoperatore="1"`` (*Valore
   medio* → ``statistic="mean"``); ``vertical_datum`` stays ``SOURCE_SILENT``.
3. ``discharge_validated``: validated historical river discharge (``m3/s``)
   from ``3iu8-z7xf``, ``rdbp-83r6``, and ``ujnt-2rtf``; ``statistic`` stays
   ``SOURCE_SILENT``.
4. ``discharge_live``: near-real-time rolling river discharge (``m3/s``) from
   ``647i-nhxk`` with ``idoperatore="1"`` (*Valore medio* → ``statistic="mean"``).

All four products share fixed CET ``+01:00`` (*ora solare*, DST-verified)
period-ending interval timestamps and ``frequency=NOT_ESTABLISHED`` due to
mixed 5-min and 10-min sensors plus pre-2011 irregular intervals.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Literal

import polars as pl

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.engine import RowsSchema
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    AnnotationField,
    AnnotationSchema,
    AnnotationScope,
    ObservationAnnotationTable,
)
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

from .plugin import PROVIDER_ID

SOCRATA_NAMESPACE = f"{PROVIDER_ID}.socrata.v1"
FIXED_CET_TIME_ZONE = "+01:00"

VALIDATED_QUALITY_DOCS_URL = "https://www.dati.lombardia.it/d/3e8b-w7ay"
LIVE_DATASET_DOCS_URL = "https://www.dati.lombardia.it/d/647i-nhxk"

_CATALOGUE_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.catalogue.nf78_nj6b"
_ARCHIVE_VIEWS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.archive_views"
_LIVE_VIEW_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.live_647i_nhxk"
_QUALITY_CODES_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.codici_qualita"
_SEMANTIC_WITNESS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.semantic_witnesses"

_IDENTITY_EVIDENCE: tuple[str, ...] = (
    _CATALOGUE_EVIDENCE,
    _ARCHIVE_VIEWS_EVIDENCE,
    _LIVE_VIEW_EVIDENCE,
)
_UNIT_EVIDENCE: tuple[str, ...] = (
    _CATALOGUE_EVIDENCE,
    _ARCHIVE_VIEWS_EVIDENCE,
    _SEMANTIC_WITNESS_EVIDENCE,
)
_TEMPORAL_EVIDENCE: tuple[str, ...] = (
    _ARCHIVE_VIEWS_EVIDENCE,
    _LIVE_VIEW_EVIDENCE,
    _SEMANTIC_WITNESS_EVIDENCE,
)
_LIVE_MEAN_EVIDENCE: tuple[str, ...] = (
    _LIVE_VIEW_EVIDENCE,
    _SEMANTIC_WITNESS_EVIDENCE,
)
_VALIDATED_STATISTIC_SILENCE_EVIDENCE: tuple[str, ...] = (
    _ARCHIVE_VIEWS_EVIDENCE,
    _QUALITY_CODES_EVIDENCE,
)
_GAUGE_ZERO_EVIDENCE: tuple[str, ...] = (
    _ARCHIVE_VIEWS_EVIDENCE,
    _SEMANTIC_WITNESS_EVIDENCE,
)
_VERTICAL_DATUM_SILENCE_EVIDENCE: tuple[str, ...] = (
    _CATALOGUE_EVIDENCE,
    _ARCHIVE_VIEWS_EVIDENCE,
)

# Official ARPA Lombardia archive quality codes that denote missing, unrecorded,
# unavailable, invalid, or out-of-range placeholder rows (all observed rows carry
# placeholder valore=0 / 0.0 and are emitted as unmeasured slots).
VALIDATED_UNMEASURED_STATUS_CODES: frozenset[str] = frozenset(
    {
        "141",  # Supporto cartaceo non disponibile
        "151",  # Dato mancante
        "152",  # Dato sospetto da automatico: da verificare (placeholder 0)
        "153",  # Dato cartaceo non digitalizzabile
        "155",  # codice da cancellare (placeholder 0)
        "160",  # Fuori scala (placeholder 0 / 0.0)
        "161",  # portata invalida per fenomeni di rigurgito idraulico
        "201",  # Dato non registrato (placeholder 0 / 0.0)
        "202",  # Dato anomalo da operatore (placeholder 0 / 0.0)
        "254",  # Tabella di conversione non disponibile
        "255",  # Dato non presente in database (placeholder 0 / 0.0)
    }
)

LIVE_UNMEASURED_STATUS_CODES: frozenset[str] = frozenset({"NA", "NV", "NC", "ND"})
LIVE_MEASURED_STATUS_CODES: frozenset[str] = frozenset({"VA", "VV", "NI"})
LIVE_EXPECTED_OPERATOR_CODE = "1"
LIVE_LEGEND_MISSING_SENTINEL = -9999.0
LIVE_DISCHARGE_SENTINEL = -999.0

VALIDATED_STATO_FIELD = AnnotationField(
    name="stato",
    dtype="String",
    description=(
        "Verbatim ARPA Lombardia numeric quality code from 'codici_qualità_livello_idrometrico.csv' / "
        "'codici_qualità.csv' (e.g., '1' recorded good quality, '2' processed/reconstructed, '7' dry "
        "riverbed / alveo in asciutta, '70' estimated, '77' station-correlated, '82' linearly "
        "interpolated, '130' rough estimate, '149' below detection threshold; unmeasured placeholder "
        "codes '141', '151', '152', '153', '155', '160', '161', '201', '202', '254', '255' are "
        "excluded from ObservationResult.data and preserved as measured=False slots)."
    ),
    reference_url=VALIDATED_QUALITY_DOCS_URL,
)

VALIDATED_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.validated_observation",
    provider_id=PROVIDER_ID,
    scope=AnnotationScope.OBSERVATION,
    fields=(VALIDATED_STATO_FIELD,),
)

LIVE_STATO_FIELD = AnnotationField(
    name="stato",
    dtype="String",
    description=(
        "Verbatim ARPA Lombardia operational status code from Dati sensori meteo (647i-nhxk): "
        "'VA'/'VV' (valid), 'NI' (uncertain) are retained as measured observations; "
        "'NA'/'NV'/'NC' (invalid) and 'ND' (unavailable) are excluded from ObservationResult.data "
        "and preserved as measured=False slots."
    ),
    reference_url=LIVE_DATASET_DOCS_URL,
)

LIVE_IDOPERATORE_FIELD = AnnotationField(
    name="idoperatore",
    dtype="String",
    description=(
        "Verbatim ARPA Lombardia aggregation operator code from Dati sensori meteo (647i-nhxk): "
        "'1' (Valore medio / interval mean). Live hydrometric products enforce idoperatore='1'."
    ),
    reference_url=LIVE_DATASET_DOCS_URL,
)

LIVE_OBSERVATION_SCHEMA = AnnotationSchema(
    schema_id=f"{PROVIDER_ID}.live_observation",
    provider_id=PROVIDER_ID,
    scope=AnnotationScope.OBSERVATION,
    fields=(LIVE_STATO_FIELD, LIVE_IDOPERATORE_FIELD),
)

type LombardyProductId = Literal[
    "stage_validated",
    "stage_live",
    "discharge_validated",
    "discharge_live",
]


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Published Socrata coordinate and verified Step 3 physical contract for one product."""

    product_id: LombardyProductId
    native_id: LombardyProductId
    native_coordinate: str
    source_title: str
    quantity: Literal["stage", "discharge"]
    source_unit: Literal["cm", "m3/s"]
    normalized_unit: Literal["cm", "m3/s"]
    statistic: Literal["mean"] | None
    vertical_reference: Literal["gauge_zero"] | None
    is_live: bool


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="stage_validated",
        native_id="stage_validated",
        native_coordinate="resource/xubc-puka,gsyu-uxt3,3e8b-w7ay",
        source_title="Livello idrometrico validato (archivi Socrata xubc-puka, gsyu-uxt3, 3e8b-w7ay)",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        statistic=None,
        vertical_reference="gauge_zero",
        is_live=False,
    ),
    SeriesSpec(
        product_id="stage_live",
        native_id="stage_live",
        native_coordinate="resource/647i-nhxk?idoperatore=1&tipologia=Livello+Idrometrico",
        source_title="Livello idrometrico in tempo reale (Dati sensori meteo 647i-nhxk, idOperatore=1)",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        statistic="mean",
        vertical_reference="gauge_zero",
        is_live=True,
    ),
    SeriesSpec(
        product_id="discharge_validated",
        native_id="discharge_validated",
        native_coordinate="resource/3iu8-z7xf,rdbp-83r6,ujnt-2rtf",
        source_title="Portata fiume validata (archivi Socrata 3iu8-z7xf, rdbp-83r6, ujnt-2rtf)",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        statistic=None,
        vertical_reference=None,
        is_live=False,
    ),
    SeriesSpec(
        product_id="discharge_live",
        native_id="discharge_live",
        native_coordinate="resource/647i-nhxk?idoperatore=1&tipologia=Portata+fiume",
        source_title="Portata fiume in tempo reale (Dati sensori meteo 647i-nhxk, idOperatore=1)",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        statistic="mean",
        vertical_reference=None,
        is_live=True,
    ),
)

PRODUCT_IDS: tuple[LombardyProductId, ...] = tuple(spec.product_id for spec in SERIES_SPECS)
SERIES_SPECS_BY_PRODUCT: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}


@dataclass(frozen=True, slots=True)
class ParsedSocrataRows:
    """Pure offline parsing output for one station-product Socrata row batch."""

    series: SourceSeries
    rows: pl.DataFrame
    annotations: AnnotationBundle


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SERIES_SPECS_BY_PRODUCT.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
    return spec


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one in-scope ``it_lombardia`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=SOCRATA_NAMESPACE,
        published_id=spec.native_id,
        description=spec.source_title,
        origin="mapping",
        evidence=_IDENTITY_EVIDENCE,
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return the independently evidenced ``PhysicalFacts`` for one in-scope ``it_lombardia`` product."""
    spec = _spec_for_product(product_id)
    statistic = (
        _known(spec.statistic, *_LIVE_MEAN_EVIDENCE)
        if spec.statistic is not None
        else _silent(*_VALIDATED_STATISTIC_SILENCE_EVIDENCE)
    )
    if spec.vertical_reference is not None:
        vertical_reference = _known(spec.vertical_reference, *_GAUGE_ZERO_EVIDENCE)
        vertical_datum = _silent(*_VERTICAL_DATUM_SILENCE_EVIDENCE)
    else:
        vertical_reference = EvidenceFact()
        vertical_datum = EvidenceFact()

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_IDENTITY_EVIDENCE),
        source_unit=_known(spec.source_unit, *_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=EvidenceFact(),
        statistic=statistic,
        temporal_support=_known("interval", *_TEMPORAL_EVIDENCE),
        day_definition=EvidenceFact(),
        timestamp_anchor=_known("end", *_TEMPORAL_EVIDENCE),
        time_zone=_known(FIXED_CET_TIME_ZONE, *_TEMPORAL_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the deterministic 1:1 ``SourceSeries`` for one ``(station_id, product_id)`` pair."""
    spec = _spec_for_product(product_id)
    identity = product_identity(product_id)
    facts = product_facts(product_id)
    return SourceSeries(
        series_id=stable_id(PROVIDER_ID, station_id, identity.namespace, identity.published_id),
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=spec.product_id,
        identity=identity,
        variant=spec.product_id,
        facts=(facts,),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Project the four admitted ``it_lombardia`` products into canonical ``products.parquet`` rows."""
    return [
        product_row(str(PROVIDER_ID), spec.product_id, spec.native_id, product_facts(spec.product_id))
        for spec in SERIES_SPECS
    ]


@lru_cache(maxsize=1)
def source_descriptions() -> SourceDescriptions:
    """Return stable source descriptions matching the four ``it_lombardia`` products."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=spec.native_coordinate,
                identity=product_identity(spec.product_id),
                variant=spec.product_id,
                facts=(product_facts(spec.product_id),),
            )
            for spec in SERIES_SPECS
        ),
    )


def _parse_floating_timestamp(raw: object, *, row_index: int, product_id: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} missing or non-string 'data' timestamp: {raw!r}"
        )
    text = raw.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} invalid ISO timestamp {raw!r}"
        ) from exc
    if parsed.tzinfo is not None:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} expected naive CET floating_timestamp, got {raw!r}"
        )
    return parsed


def _parse_optional_float(raw: object, *, row_index: int, product_id: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} unexpected boolean 'valore': {raw!r}"
        )
    if isinstance(raw, (int, float)):
        try:
            numeric = float(raw)
        except OverflowError as exc:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} row {row_index} out-of-range 'valore': {raw!r}"
            ) from exc
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            numeric = float(text)
        except ValueError as exc:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {product_id} row {row_index} non-numeric 'valore': {raw!r}"
            ) from exc
    else:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} unsupported 'valore' type: {type(raw).__name__}"
        )
    if not math.isfinite(numeric):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} non-finite 'valore': {raw!r}"
        )
    return numeric


def _require_nonempty_str(raw: object, *, field: str, row_index: int, product_id: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} missing or invalid {field!r}: {raw!r}"
        )
    return raw.strip()


def _optional_str(raw: object, *, field: str, row_index: int, product_id: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row {row_index} non-string {field!r}: {raw!r}"
        )
    text = raw.strip()
    return text or None


def parse_socrata_rows(
    raw_rows: Sequence[Mapping[str, object]],
    *,
    station_id: str,
    product_id: str,
    expected_sensor_id: str | None = None,
    known_series: Sequence[SourceSeries] = (),
) -> ParsedSocrataRows:
    """Parse raw Socrata JSON rows into native ``+01:00`` rows and ``from_slot_rows`` annotations.

    Keeps validated archive and live operational rules strictly separate:
    - Omitted or ``None`` ``valore`` (Socrata's representation of SQL ``NULL``)
      produces an unmeasured slot rather than failing structurally.
    - Validated archives emit ``VALIDATED_UNMEASURED_STATUS_CODES`` as
      ``measured=False`` slots, while keeping ``stato="7"`` (dry riverbed) and
      all real-valued quality codes measured with verbatim values.
    - Live products enforce ``idoperatore == "1"`` (failing closed otherwise),
      emit ``LIVE_UNMEASURED_STATUS_CODES`` or ``-9999`` (and ``-999`` on
      ``discharge_live`` only) as ``measured=False`` slots, and preserve
      ``-999 cm`` on ``stage_live`` when ``stato`` is measured (``VA``/``VV``/``NI``).
    """
    spec = _spec_for_product(product_id)
    definition = reuse_known_series(source_series(station_id, spec.product_id), tuple(known_series))
    facts = definition.facts[0]

    if not raw_rows:
        return ParsedSocrataRows(
            series=definition,
            rows=pl.DataFrame(schema=RowsSchema.polars_schema),
            annotations=AnnotationBundle.empty(),
        )

    classified: list[tuple[datetime, float | None, bool, str | None, str | None]] = []
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, Mapping):
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {spec.product_id} row {idx} must be a mapping, got {type(row).__name__}"
            )
        sensor_id = _require_nonempty_str(
            row.get("idsensore"), field="idsensore", row_index=idx, product_id=spec.product_id
        )
        if expected_sensor_id is not None and sensor_id != expected_sensor_id:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} {spec.product_id} row {idx} idsensore {sensor_id!r} != expected {expected_sensor_id!r}"
            )
        obs_time = _parse_floating_timestamp(row.get("data"), row_index=idx, product_id=spec.product_id)
        numeric = _parse_optional_float(row.get("valore"), row_index=idx, product_id=spec.product_id)

        if spec.is_live:
            operator = _require_nonempty_str(
                row.get("idoperatore"), field="idoperatore", row_index=idx, product_id=spec.product_id
            )
            if operator != LIVE_EXPECTED_OPERATOR_CODE:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {spec.product_id} row {idx} unexpected idoperatore {operator!r}; expected {LIVE_EXPECTED_OPERATOR_CODE!r}"
                )
            stato = _require_nonempty_str(row.get("stato"), field="stato", row_index=idx, product_id=spec.product_id)
            if stato in LIVE_UNMEASURED_STATUS_CODES:
                is_measured = False
                value_out: float | None = None
            elif stato in LIVE_MEASURED_STATUS_CODES:
                if (
                    numeric is None
                    or numeric == LIVE_LEGEND_MISSING_SENTINEL
                    or spec.quantity == "discharge"
                    and numeric == LIVE_DISCHARGE_SENTINEL
                ):
                    is_measured = False
                    value_out = None
                else:
                    is_measured = True
                    value_out = numeric
            else:
                raise UnsupportedSourceStructureError(
                    f"{PROVIDER_ID} {spec.product_id} row {idx} undocumented live stato code {stato!r}"
                )
            classified.append((obs_time, value_out, is_measured, stato, operator))
        else:
            stato = _optional_str(row.get("stato"), field="stato", row_index=idx, product_id=spec.product_id)
            if numeric is None or (stato is not None and stato in VALIDATED_UNMEASURED_STATUS_CODES):
                is_measured = False
                value_out = None
            else:
                is_measured = True
                value_out = numeric
            classified.append((obs_time, value_out, is_measured, stato, None))

    classified.sort(key=lambda item: item[0])

    meas_times: list[datetime] = []
    meas_values: list[float] = []
    slot_times: list[datetime] = []
    slot_measured: list[bool] = []
    slot_indices: list[int | None] = []
    slot_stato: list[str | None] = []
    slot_operator: list[str | None] = []

    for obs_time, value_out, is_measured, stato, operator in classified:
        slot_times.append(obs_time)
        slot_measured.append(is_measured)
        slot_stato.append(stato)
        slot_operator.append(operator)
        if is_measured:
            if value_out is None:
                raise FatalContractError(f"{PROVIDER_ID} {spec.product_id} measured row missing numeric value")
            slot_indices.append(len(meas_times))
            meas_times.append(obs_time)
            meas_values.append(value_out)
        else:
            slot_indices.append(None)

    rows_df = build_rows_frame(
        station_id=station_id,
        product_id=spec.product_id,
        times=meas_times,
        values=meas_values,
        time_zone=FIXED_CET_TIME_ZONE,
        series_id=definition.series_id,
        facts_id=facts.facts_id,
        source_unit=spec.source_unit,
    )

    if spec.is_live:
        schema = LIVE_OBSERVATION_SCHEMA
        columns: dict[str, list[str | None]] = {"stato": slot_stato, "idoperatore": slot_operator}
    else:
        schema = VALIDATED_OBSERVATION_SCHEMA
        columns = {"stato": slot_stato}

    ann_table = ObservationAnnotationTable.from_slot_rows(
        schema=schema,
        series_id=definition.series_id,
        facts_id=facts.facts_id,
        station_id=station_id,
        product_id=spec.product_id,
        times=slot_times,
        time_zone=FIXED_CET_TIME_ZONE,
        measured=slot_measured,
        measurement_indices=slot_indices,
        columns=columns,
    )
    return ParsedSocrataRows(
        series=definition,
        rows=rows_df,
        annotations=AnnotationBundle(observation_tables={schema.schema_id: ann_table}),
    )


__all__ = [
    "FIXED_CET_TIME_ZONE",
    "LIVE_DATASET_DOCS_URL",
    "LIVE_DISCHARGE_SENTINEL",
    "LIVE_EXPECTED_OPERATOR_CODE",
    "LIVE_IDOPERATORE_FIELD",
    "LIVE_LEGEND_MISSING_SENTINEL",
    "LIVE_MEASURED_STATUS_CODES",
    "LIVE_OBSERVATION_SCHEMA",
    "LIVE_STATO_FIELD",
    "LIVE_UNMEASURED_STATUS_CODES",
    "LombardyProductId",
    "PRODUCT_IDS",
    "PROVIDER_ID",
    "ParsedSocrataRows",
    "SERIES_SPECS",
    "SERIES_SPECS_BY_PRODUCT",
    "SOCRATA_NAMESPACE",
    "SeriesSpec",
    "VALIDATED_OBSERVATION_SCHEMA",
    "VALIDATED_QUALITY_DOCS_URL",
    "VALIDATED_STATO_FIELD",
    "VALIDATED_UNMEASURED_STATUS_CODES",
    "catalogue_product_rows",
    "parse_socrata_rows",
    "product_facts",
    "product_identity",
    "source_descriptions",
    "source_series",
]
