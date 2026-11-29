"""Ireland EPA HydroNet series definitions and their physical facts.

Each product is one HydroNet station parameter (``S`` water level, ``Q``
discharge) read from one full-history file (``complete_daymean.zip`` or
``complete_15min.zip``). A series is one published value column of that file.

Stage
    ``stage_15min`` has two variants. ``relative`` is ``Value``, the level above
    the gauge zero; HydroNet does not name what that zero is referenced to.
    ``absolute`` is ``Absolute Value``, the level plus the gauge datum. The datum
    changed over time at many stations and the files name only today's, so its
    vertical reference and datum stay ``not_established``. ``stage_daily`` is the
    published daily mean of ``Absolute Value`` and has the same unknowns. The
    current datum label is kept as a series annotation on absolute series.

Time
    Labels state no offset. They follow the historical UK clock rules
    (``Europe/London``), which equal Irish clock time from 18 April 1948. Every
    series has three fact segments that differ only in fixed offset: ``+00:00``
    (Greenwich Mean Time), ``+01:00`` (summer time) and ``+02:00`` (the double
    summer time of 1943-45 and 1947). Rows take the offset the UK rules used at
    their instant, with each repeated hour resolved by file order
    (``clock.label_offsets``). A parser sets each row's ``time_zone`` and its
    ``facts_id`` (``facts_for_offset``) from that one result, because row
    validation does not check that the two agree. ``Europe/London`` itself is
    not used as the row zone because its repeated hours are ambiguous.

Daily means
    Mean over the GMT day 00:00-24:00 UTC, labelled at its start: local 00:00 in
    the ``+00:00`` segment, 01:00 in the ``+01:00`` segment and 02:00 in the
    ``+02:00`` segment. HydroNet also
    publishes discharge means for partial days.

15-minute files
    Instantaneous readings at their measurement time. Early records are chart
    digitisations at irregular intervals, so frequency stays ``not_established``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.ie_epa.annotations import IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA
from rivretrieve._internal.providers.ie_epa.clock import DOUBLE_SUMMER_TIME, GMT, SUMMER_TIME
from rivretrieve._internal.source_annotations import AnnotationSchema
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    stable_id,
)

PROVIDER_ID = "ie_epa"

_SERIES_FIELDS = "catalogue:ie_epa:source.series.fields"
_ASSOCIATIONS = "catalogue:ie_epa:source.station_product.associations"
_STAGE_REFERENCES = "catalogue:ie_epa:source.series.stage_references"
_TIME_LABELS = "catalogue:ie_epa:source.series.time_labels"
_DAILY_MEANS = "catalogue:ie_epa:source.series.daily_means"
_INSTANTANEOUS_VALUES = "catalogue:ie_epa:source.series.instantaneous_values"

type Parameter = Literal["S", "Q"]
type FullHistoryFile = Literal["complete_daymean", "complete_15min"]
type RollingFile = Literal["1year_daymean", "3_months"]
type ClockOffset = Literal["+00:00", "+01:00", "+02:00"]

FULL_HISTORY_FILES: tuple[FullHistoryFile, ...] = ("complete_daymean", "complete_15min")
ROLLING_FILES: tuple[RollingFile, ...] = ("1year_daymean", "3_months")
PARAMETERS: tuple[Parameter, ...] = ("S", "Q")
GAUGINGS_FILE = "Q/complete_gaugings.zip"
CLOCK_OFFSETS: tuple[ClockOffset, ...] = (GMT, SUMMER_TIME, DOUBLE_SUMMER_TIME)
DAILY_LABEL_TIMES: dict[str, str] = {GMT: "00:00", SUMMER_TIME: "01:00", DOUBLE_SUMMER_TIME: "02:00"}


@dataclass(frozen=True, slots=True)
class FileLayout:
    """Header ``#Timeseries Name`` and column header of one hosted HydroNet file."""

    timeseries_name: str
    columns: tuple[str, ...]


_INSTANT_STAGE = FileLayout("Cmd.Base", ("Timestamp", "Value", "Absolute Value", "Quality Code Name"))
_INSTANT_DISCHARGE = FileLayout("Cmd.Base", ("Timestamp", "Value", "Quality Code Name"))
FILE_LAYOUTS: dict[tuple[str, str], FileLayout] = {
    ("S", "complete_15min"): _INSTANT_STAGE,
    ("S", "3_months"): _INSTANT_STAGE,
    ("Q", "complete_15min"): _INSTANT_DISCHARGE,
    ("Q", "3_months"): _INSTANT_DISCHARGE,
    # The trailing absolute columns of the full daily stage file are always empty.
    ("S", "complete_daymean"): FileLayout(
        "Day.Mean.Abs", ("Timestamp", "Value", "Quality Code Name", "Absolute Value", "AV Quality Code Name")
    ),
    ("S", "1year_daymean"): FileLayout("Day.Mean.Abs", ("Timestamp", "Value", "Quality Code Name")),
    ("Q", "complete_daymean"): FileLayout("Day.Mean", ("Timestamp", "Value", "Quality Code Name")),
    ("Q", "1year_daymean"): FileLayout("Day.Mean", ("Timestamp", "Value", "Quality Code Name")),
}
"""Every layout the port supports; any other file layout is refused."""


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One HydroNet parameter at the resolution of one full-history file."""

    product_id: str
    parameter: Parameter
    file: FullHistoryFile
    parameter_name: str
    quantity: Literal["stage", "discharge"]
    source_unit: Literal["m", "m³/s"]
    normalized_unit: Literal["m", "m3/s"]

    @property
    def native_coordinate(self) -> str:
        """Station-relative HydroNet path whose listing sets availability."""
        return f"{self.parameter}/{self.file}.zip"

    @property
    def namespace(self) -> str:
        return f"ie_epa.hydronet.{self.parameter}.{self.file}"

    @property
    def daily(self) -> bool:
        return self.file == "complete_daymean"


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec("discharge_15min", "Q", "complete_15min", "River Discharge", "discharge", "m³/s", "m3/s"),
    ProductSpec("discharge_daily", "Q", "complete_daymean", "River Discharge", "discharge", "m³/s", "m3/s"),
    ProductSpec("stage_15min", "S", "complete_15min", "Stage", "stage", "m", "m"),
    ProductSpec("stage_daily", "S", "complete_daymean", "Stage", "stage", "m", "m"),
)
PRODUCT_BY_FILE: dict[tuple[str, str], ProductSpec] = {(spec.parameter, spec.file): spec for spec in PRODUCT_SPECS}
PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _unknown(*evidence: str) -> EvidenceFact:
    return EvidenceFact(evidence=evidence)


@dataclass(frozen=True, slots=True)
class SeriesDefinition:
    """One published value column of one product.

    ``reference`` is ``gauge_zero`` for a level above the gauge zero,
    ``gauge_datum`` for a level plus the station's gauge datum, and ``None``
    for discharge.
    """

    product_id: str
    column: Literal["Value", "Absolute Value"]
    variant: str | None
    reference: Literal["gauge_zero", "gauge_datum"] | None

    @property
    def spec(self) -> ProductSpec:
        return PRODUCT_BY_ID[self.product_id]

    @property
    def annotation_schemas(self) -> tuple[AnnotationSchema, ...]:
        """Observation annotations for every series; the current datum on absolute stage."""
        if self.reference == "gauge_datum":
            return (IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA)
        return (IE_EPA_OBSERVATION_SCHEMA,)

    def identity(self) -> SourceIdentity:
        return SourceIdentity(
            namespace=self.spec.namespace, published_id=self.column, origin="mapping", evidence=(_ASSOCIATIONS,)
        )

    def segments(self) -> tuple[PhysicalFacts, ...]:
        """Physical facts for ``+00:00``, ``+01:00`` and ``+02:00`` rows, in ``CLOCK_OFFSETS`` order."""
        return tuple(self.facts_for_offset(offset) for offset in CLOCK_OFFSETS)

    def facts_for_offset(self, offset: str) -> PhysicalFacts:
        """Physical facts of rows whose clock offset is ``offset``."""
        if offset not in DAILY_LABEL_TIMES:
            raise FatalContractError(f"EPA HydroNet rows have no {offset!r} fact segment")
        spec = self.spec
        if spec.daily:
            temporal: dict[str, object] = {
                "frequency": _known("P1D", _DAILY_MEANS),
                "statistic": _known("mean", _DAILY_MEANS),
                "temporal_support": _known("calendar_day", _DAILY_MEANS),
                "day_definition": _known("+00:00", _DAILY_MEANS),
                "timestamp_anchor": _known("start", _DAILY_MEANS, _TIME_LABELS),
                "clipping_axis": ClippingAxis.CALENDAR_DATE,
                "label_time": DAILY_LABEL_TIMES[offset],
            }
        else:
            temporal = {
                "frequency": _unknown(_INSTANTANEOUS_VALUES),
                "statistic": _known("instantaneous", _INSTANTANEOUS_VALUES),
                "temporal_support": _known("instantaneous", _INSTANTANEOUS_VALUES),
                "timestamp_anchor": _known("measurement_time", _INSTANTANEOUS_VALUES),
                "clipping_axis": ClippingAxis.SOURCE_TIMESTAMP,
            }
        if self.reference == "gauge_zero":
            vertical = {
                "vertical_reference": _known("gauge_zero", _STAGE_REFERENCES),
                "vertical_datum": EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(_STAGE_REFERENCES,)),
            }
        elif self.reference == "gauge_datum":
            vertical = {
                "vertical_reference": _unknown(_STAGE_REFERENCES),
                "vertical_datum": _unknown(_STAGE_REFERENCES),
            }
        else:
            vertical = {}
        facts = PhysicalFacts.model_validate(
            {
                "facts_id": "unidentified",
                "quantity": _known(spec.quantity, _SERIES_FIELDS),
                "source_unit": _known(spec.source_unit, _SERIES_FIELDS),
                "normalized_unit": spec.normalized_unit,
                "time_zone": _known(offset, _TIME_LABELS),
                **temporal,
                **vertical,
            }
        )
        return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


SERIES_DEFINITIONS: tuple[SeriesDefinition, ...] = (
    SeriesDefinition("discharge_15min", "Value", None, None),
    SeriesDefinition("discharge_daily", "Value", None, None),
    SeriesDefinition("stage_15min", "Value", "relative", "gauge_zero"),
    SeriesDefinition("stage_15min", "Absolute Value", "absolute", "gauge_datum"),
    # The daily stage file's `Value` holds the mean of `Absolute Value`.
    SeriesDefinition("stage_daily", "Value", None, "gauge_datum"),
)


def catalogue_product_rows() -> list[dict[str, object]]:
    """Build one product row per product from its first series' ``+00:00`` segment.

    Product rows hold only facts shared by every segment and variant of a
    product, so the segment chosen does not change the row.
    """
    rows = []
    for spec in PRODUCT_SPECS:
        definition = next(item for item in SERIES_DEFINITIONS if item.product_id == spec.product_id)
        rows.append(
            product_row(
                provider_id=PROVIDER_ID,
                product_id=spec.product_id,
                native_id=spec.native_coordinate,
                facts=definition.facts_for_offset(GMT),
            )
        )
    return rows


def describe_associations() -> SourceDescriptions:
    """Describe each published value column with its three clock-offset fact segments."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=item.product_id,
                native_coordinate=item.spec.native_coordinate,
                identity=item.identity(),
                variant=item.variant,
                facts=item.segments(),
            )
            for item in SERIES_DEFINITIONS
        ),
    )
