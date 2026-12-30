"""Published Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) series contracts and pure parser.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and bulk observation
compilation share one deterministic contract across the six daily products
from the two admitted ``storico`` ZIP archives:

- ``discharge_daily_avgday`` (``AVGDAY``), ``discharge_daily_min`` (``MINDAY``),
  ``discharge_daily_max`` (``MAXDAY``): daily river discharge in ``mc/s``
  (normalized to ``m3/s`` via explicit ``SourceUnitCodeDefinition``).
- ``stage_daily_avgday`` (``AVGDAY``), ``stage_daily_min`` (``MINDAY``),
  ``stage_daily_max`` (``MAXDAY``): daily river stage in ``m``.

``AVGDAY`` empirically equals ``(MINDAY + MAXDAY) / 2`` (daily midrange) on
99.93% of non-flat discharge days and 97.01% of non-flat stage days rather
than a true 24-hour arithmetic mean, so its ``statistic`` remains
``NOT_ESTABLISHED`` (never ``"mean"``). ``MINDAY`` and ``MAXDAY`` carry
``statistic="min"`` and ``statistic="max"``. All six products establish
``temporal_support="calendar_day"`` while keeping ``day_definition``,
``timestamp_anchor``, and ``time_zone`` as ``SOURCE_SILENT``. Stage products
keep ``vertical_reference`` and ``vertical_datum`` as ``SOURCE_SILENT``
because no Regione Umbria CKAN resource states gauge zero or a vertical datum.
"""

from __future__ import annotations

import csv
import io
import math
import zipfile
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from typing import Literal

import polars as pl

from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    SourceUnitCodeDefinition,
    reuse_known_series,
    stable_id,
)
from rivretrieve._internal.store.compiler import ENGINE_COLUMN_TYPES, ValueState

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
CKAN_STORICO_NAMESPACE = f"{PROVIDER_ID}.ckan_storico.v1"

ArchiveKind = Literal["portata", "livello"]

# Five verified non-river stage-only stations inside livello-storico:
# 3 Lake Trasimeno gauges, 1 hydroelectric diversion canal/tunnel, 1 flood-retention basin.
EXCLUDED_NON_RIVER_IDS: frozenset[str] = frozenset(
    {
        "74200",  # Polvese 1 (Isola Polvese pier, Lake Trasimeno)
        "75000",  # S.Savino (Lake Trasimeno shoreline)
        "485300",  # Monte del Lago (Lake Trasimeno shoreline)
        "151800",  # Canale Medio Nera (hydroelectric diversion canal/tunnel)
        "407200",  # Cassa Molino di Bagni (flood-retention basin)
    }
)

STORICO_HEADER: tuple[str, ...] = (
    "ID_SENSORE_DETTAGLIO",
    "ID_TIPOLOGIA_SENSORE",
    "STRUMENTO",
    "TIPO_STRUMENTO",
    "UNITA_MISURA",
    "ID_STAZIONE",
    "COMUNE",
    "NOME_STAZIONE",
    "LATITUDINE",
    "LONGITUDINE",
    "ANNO",
    "MESE",
    "GIORNO",
    "AVGDAY",
    "MINDAY",
    "MAXDAY",
)

REQUIRED_STORICO_COLUMNS: tuple[str, ...] = (
    "ID_SENSORE_DETTAGLIO",
    "ID_TIPOLOGIA_SENSORE",
    "STRUMENTO",
    "TIPO_STRUMENTO",
    "UNITA_MISURA",
    "ID_STAZIONE",
    "ANNO",
    "MESE",
    "GIORNO",
    "AVGDAY",
    "MINDAY",
    "MAXDAY",
)

_TRACCIATO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.tracciatorecord"
_STORICO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.storico_daily"

_IDENTITY_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_UNIT_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_FREQUENCY_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_STATISTIC_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_TEMPORAL_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_VERTICAL_SILENCE_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)

_MC_PER_S_DEFINITION = SourceUnitCodeDefinition(
    provider_id=PROVIDER_ID,
    namespace=CKAN_STORICO_NAMESPACE,
    code="mc/s",
    unit="m3/s",
    evidence=_UNIT_EVIDENCE,
)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Published CKAN daily storico archive specification for one ``it_umbria`` product."""

    product_id: Literal[
        "discharge_daily_avgday",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_avgday",
        "stage_daily_min",
        "stage_daily_max",
    ]
    archive_kind: ArchiveKind
    native_id: str
    value_column: Literal["AVGDAY", "MINDAY", "MAXDAY"]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["mc/s", "m"]
    normalized_unit: Literal["m3/s", "m"]
    statistic: Literal["min", "max"] | None
    description: str


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="discharge_daily_avgday",
        archive_kind="portata",
        native_id="portata_storico:AVGDAY",
        value_column="AVGDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic=None,
        description="Published daily discharge AVGDAY column (empirically daily midrange on 99.93% of non-flat days)",
    ),
    SeriesSpec(
        product_id="discharge_daily_min",
        archive_kind="portata",
        native_id="portata_storico:MINDAY",
        value_column="MINDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="min",
        description="Daily minimum river discharge (MINDAY)",
    ),
    SeriesSpec(
        product_id="discharge_daily_max",
        archive_kind="portata",
        native_id="portata_storico:MAXDAY",
        value_column="MAXDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="max",
        description="Daily maximum river discharge (MAXDAY)",
    ),
    SeriesSpec(
        product_id="stage_daily_avgday",
        archive_kind="livello",
        native_id="livello_storico:AVGDAY",
        value_column="AVGDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic=None,
        description="Published daily stage AVGDAY column (empirically daily midrange on 97.01% of non-flat days)",
    ),
    SeriesSpec(
        product_id="stage_daily_min",
        archive_kind="livello",
        native_id="livello_storico:MINDAY",
        value_column="MINDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="min",
        description="Daily minimum river stage (MINDAY)",
    ),
    SeriesSpec(
        product_id="stage_daily_max",
        archive_kind="livello",
        native_id="livello_storico:MAXDAY",
        value_column="MAXDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="max",
        description="Daily maximum river stage (MAXDAY)",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}
SPECS_BY_ARCHIVE_KIND: dict[ArchiveKind, tuple[SeriesSpec, ...]] = {
    "portata": tuple(spec for spec in SERIES_SPECS if spec.archive_kind == "portata"),
    "livello": tuple(spec for spec in SERIES_SPECS if spec.archive_kind == "livello"),
}

_EXPECTED_BY_ARCHIVE: dict[ArchiveKind, tuple[str, str, str]] = {
    "portata": ("Idrometro", "Portata", "mc/s"),
    "livello": ("Idrometro", "Idrometro", "m"),
}


@dataclass(frozen=True, slots=True)
class ParsedStoricoBatch:
    """Native engine-input observation rows and resolved ``SourceSeries`` for one storico archive."""

    rows: pl.DataFrame
    series: tuple[SourceSeries, ...]


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported it_umbria product_id {product_id!r}")
    return spec


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one ``it_umbria`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=CKAN_STORICO_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin="mapping",
        evidence=_IDENTITY_EVIDENCE,
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return verified ``PhysicalFacts`` for one ``it_umbria`` product."""
    spec = _spec_for_product(product_id)
    unit_def = _MC_PER_S_DEFINITION if spec.source_unit == "mc/s" else None
    statistic = _known(spec.statistic, *_STATISTIC_EVIDENCE) if spec.statistic is not None else EvidenceFact()
    if spec.quantity == "stage":
        vertical_reference = _silent(*_VERTICAL_SILENCE_EVIDENCE)
        vertical_datum = _silent(*_VERTICAL_SILENCE_EVIDENCE)
    else:
        vertical_reference = EvidenceFact()
        vertical_datum = EvidenceFact()

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_IDENTITY_EVIDENCE),
        source_unit=_known(spec.source_unit, *_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=unit_def,
        frequency=_known("P1D", *_FREQUENCY_EVIDENCE),
        statistic=statistic,
        temporal_support=_known("calendar_day", *_TEMPORAL_EVIDENCE),
        day_definition=_silent(*_TEMPORAL_EVIDENCE),
        timestamp_anchor=_silent(*_TEMPORAL_EVIDENCE),
        time_zone=_silent(*_TEMPORAL_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(
    station_id: str,
    product_id: str,
    *,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one ``it_umbria`` station and product."""
    identity = product_identity(product_id)
    facts = product_facts(product_id)
    series_id = stable_id(PROVIDER_ID, station_id, identity.namespace, identity.published_id)
    definition = SourceSeries(
        series_id=series_id,
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )
    if known_series:
        return reuse_known_series(definition, known_series)
    return definition


def source_descriptions() -> SourceDescriptions:
    """Return all six catalogue ``SourceDescription`` entries for ``it_umbria``."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=spec.native_id,
                identity=product_identity(spec.product_id),
                variant=None,
                facts=(product_facts(spec.product_id),),
            )
            for spec in SERIES_SPECS
        ),
    )


def _parse_value_token(raw: str, *, column: str, station_id: str, obs_date: date) -> tuple[float | None, str]:
    token = raw.strip()
    if token == "NA":
        return None, ValueState.PUBLISHED_NULL.value
    try:
        value = float(token)
    except ValueError as err:
        raise UnsupportedSourceStructureError(
            f"it_umbria {station_id} {obs_date.isoformat()} invalid {column} token {raw!r}"
        ) from err
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(
            f"it_umbria {station_id} {obs_date.isoformat()} non-finite {column} token {raw!r}"
        )
    return value, ValueState.PUBLISHED_VALUE.value


def parse_storico_csv(
    csv_bytes: bytes,
    *,
    archive_kind: ArchiveKind,
    station_ids: Collection[str] | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> ParsedStoricoBatch:
    """Parse one daily ``storico`` CSV payload into native ``ENGINE_INPUT_COLUMNS`` rows.

    Preserves literal ``"NA"`` as ``ValueState.PUBLISHED_NULL`` (``value=None``),
    preserves finite numeric values verbatim as ``ValueState.PUBLISHED_VALUE``,
    collapses identical or ``ID_TIPOLOGIA_SENSORE``-only duplicate ``(station_id, date)``
    rows, and fails closed with ``UnsupportedSourceStructureError`` on conflicting
    duplicates or malformed structure.
    """
    if archive_kind not in _EXPECTED_BY_ARCHIVE:
        raise FatalContractError(f"Unsupported it_umbria archive_kind {archive_kind!r}")
    expected_strumento, expected_tipo, expected_unit = _EXPECTED_BY_ARCHIVE[archive_kind]
    specs = SPECS_BY_ARCHIVE_KIND[archive_kind]
    allowed_stations = frozenset(station_ids) if station_ids is not None else None

    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as err:
        raise UnsupportedSourceStructureError(f"it_umbria {archive_kind} CSV is not valid UTF-8") from err

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration as err:
        raise UnsupportedSourceStructureError(f"it_umbria {archive_kind} CSV is empty") from err

    col_index = {name.strip(): idx for idx, name in enumerate(header)}
    missing_cols = [col for col in REQUIRED_STORICO_COLUMNS if col not in col_index]
    if missing_cols:
        raise UnsupportedSourceStructureError(
            f"it_umbria {archive_kind} CSV missing required columns: {missing_cols!r}"
        )

    i_sensor = col_index["ID_SENSORE_DETTAGLIO"]
    i_tipologia = col_index["ID_TIPOLOGIA_SENSORE"]
    i_stazione = col_index["ID_STAZIONE"]
    i_strumento = col_index["STRUMENTO"]
    i_tipo = col_index["TIPO_STRUMENTO"]
    i_unit = col_index["UNITA_MISURA"]
    i_anno = col_index["ANNO"]
    i_mese = col_index["MESE"]
    i_giorno = col_index["GIORNO"]
    i_avg = col_index["AVGDAY"]
    i_min = col_index["MINDAY"]
    i_max = col_index["MAXDAY"]
    min_row_len = (
        max(
            i_sensor,
            i_tipologia,
            i_stazione,
            i_strumento,
            i_tipo,
            i_unit,
            i_anno,
            i_mese,
            i_giorno,
            i_avg,
            i_min,
            i_max,
        )
        + 1
    )

    sensor_by_station: dict[str, str] = {}
    deduped: dict[
        tuple[str, date], tuple[tuple[float | None, str], tuple[float | None, str], tuple[float | None, str]]
    ] = {}

    for line_no, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) < min_row_len:
            raise UnsupportedSourceStructureError(f"it_umbria {archive_kind} CSV truncated row at line {line_no}")
        sid = row[i_stazione].strip()
        if not sid:
            raise UnsupportedSourceStructureError(f"it_umbria {archive_kind} CSV blank ID_STAZIONE at line {line_no}")
        if allowed_stations is not None and sid not in allowed_stations:
            continue

        sensor_id = row[i_sensor].strip()
        if not sensor_id:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} CSV blank ID_SENSORE_DETTAGLIO for station {sid!r} at line {line_no}"
            )
        prev_sensor = sensor_by_station.get(sid)
        if prev_sensor is None:
            sensor_by_station[sid] = sensor_id
        elif prev_sensor != sensor_id:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} station {sid!r} carries multiple ID_SENSORE_DETTAGLIO values: "
                f"{prev_sensor!r} vs {sensor_id!r} at line {line_no}"
            )

        strumento = row[i_strumento].strip()
        if strumento != expected_strumento:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} unexpected STRUMENTO {strumento!r} at line {line_no}"
            )
        tipo = row[i_tipo].strip()
        if tipo != expected_tipo:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} unexpected TIPO_STRUMENTO {tipo!r} at line {line_no}"
            )
        unit = row[i_unit].strip()
        if unit != expected_unit:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} unexpected UNITA_MISURA {unit!r} at line {line_no}"
            )

        y_raw, m_raw, d_raw = row[i_anno].strip(), row[i_mese].strip(), row[i_giorno].strip()
        try:
            obs_date = date(int(y_raw), int(m_raw), int(d_raw))
        except ValueError as err:
            raise UnsupportedSourceStructureError(
                f"it_umbria {archive_kind} invalid calendar date ({y_raw!r}, {m_raw!r}, {d_raw!r}) at line {line_no}"
            ) from err

        parsed_triple = (
            _parse_value_token(row[i_avg], column="AVGDAY", station_id=sid, obs_date=obs_date),
            _parse_value_token(row[i_min], column="MINDAY", station_id=sid, obs_date=obs_date),
            _parse_value_token(row[i_max], column="MAXDAY", station_id=sid, obs_date=obs_date),
        )
        key = (sid, obs_date)
        existing = deduped.get(key)
        if existing is not None:
            if existing != parsed_triple:
                raise UnsupportedSourceStructureError(
                    f"it_umbria {archive_kind} conflicting duplicate for station {sid!r} on {obs_date.isoformat()}: "
                    f"{existing!r} vs {parsed_triple!r}"
                )
            continue
        deduped[key] = parsed_triple

    if not deduped:
        return ParsedStoricoBatch(rows=pl.DataFrame(schema=ENGINE_COLUMN_TYPES), series=())

    resolved_series: dict[tuple[str, str], SourceSeries] = {}
    unique_stations = sorted({sid for sid, _ in deduped})
    for sid in unique_stations:
        for spec in specs:
            resolved_series[(sid, spec.product_id)] = source_series(sid, spec.product_id, known_series=known_series)

    col_product: list[str] = []
    col_station: list[str] = []
    col_time: list[datetime] = []
    col_tz: list[str] = []
    col_value: list[float | None] = []
    col_state: list[str] = []
    col_series_id: list[str] = []
    col_facts_id: list[str] = []
    col_source_unit: list[str] = []

    sorted_keys = sorted(deduped.keys())
    for spec_idx, spec in enumerate(specs):
        for sid, obs_date in sorted_keys:
            val, state = deduped[(sid, obs_date)][spec_idx]
            ser = resolved_series[(sid, spec.product_id)]
            col_product.append(spec.product_id)
            col_station.append(sid)
            col_time.append(datetime(obs_date.year, obs_date.month, obs_date.day))
            col_tz.append("unknown")
            col_value.append(val)
            col_state.append(state)
            col_series_id.append(ser.series_id)
            col_facts_id.append(ser.facts[0].facts_id)
            col_source_unit.append(spec.source_unit)

    frame = pl.DataFrame(
        {
            "product": col_product,
            "station_id": col_station,
            "time": col_time,
            "time_zone": col_tz,
            "value": col_value,
            "value_state": col_state,
            "series_id": col_series_id,
            "facts_id": col_facts_id,
            "source_unit": col_source_unit,
        },
        schema=ENGINE_COLUMN_TYPES,
    )
    ordered_series = tuple(resolved_series[(sid, spec.product_id)] for sid in unique_stations for spec in specs)
    return ParsedStoricoBatch(rows=frame, series=ordered_series)


def parse_storico_zip(
    zip_bytes: bytes,
    *,
    archive_kind: ArchiveKind,
    station_ids: Collection[str] | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> ParsedStoricoBatch:
    """Extract and parse the single CSV member from one daily ``storico`` ZIP archive."""
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            members = [info.filename for info in zf.infolist() if not info.is_dir()]
            if len(members) != 1:
                raise UnsupportedSourceStructureError(
                    f"it_umbria {archive_kind} ZIP expected 1 CSV member, found {members!r}"
                )
            csv_bytes = zf.read(members[0])
    except zipfile.BadZipFile as err:
        raise UnsupportedSourceStructureError(f"it_umbria {archive_kind} payload is not a valid ZIP archive") from err
    return parse_storico_csv(
        csv_bytes,
        archive_kind=archive_kind,
        station_ids=station_ids,
        known_series=known_series,
    )


__all__ = [
    "CKAN_STORICO_NAMESPACE",
    "EXCLUDED_NON_RIVER_IDS",
    "PROVIDER_ID",
    "REQUIRED_STORICO_COLUMNS",
    "SERIES_SPECS",
    "SPECS_BY_ARCHIVE_KIND",
    "SPECS_BY_PRODUCT_ID",
    "STORICO_HEADER",
    "ArchiveKind",
    "ParsedStoricoBatch",
    "SeriesSpec",
    "parse_storico_csv",
    "parse_storico_zip",
    "product_facts",
    "product_identity",
    "source_descriptions",
    "source_series",
]
