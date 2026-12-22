"""Generate the Environment Agency Hydrology API (``uk_ea``) offline station catalogue.

The build reads one retained full station listing and the retained measure
inventories for flow, level and temperature. It makes no live calls.

- **Membership:** every listed station with at least one in-scope measure, whatever
  its status.
- **Identity:** ``station_id`` is the station ``notation`` exactly as published.
- **Associations:** only each station's own embedded ``measures``. Each in-scope
  measure is classified from the published fields of its inventory record
  (``parameter``, ``period``, ``valueStatistic``, ``unitName`` and
  ``observationType``), never from its notation. An embedded measure of an
  in-scope parameter that no retained inventory classifies fails the build.
- **Availability:** a listing does not show that readings exist, so every
  station-product is ``unknown`` with no record dates.
- **Series:** each listed measure is one source series identified by its ``@id``.
  An in-scope measure that carries a ``qualifier`` fails the build rather than
  being merged with, or chosen over, another publication.
- **Station metadata:** agency fields keep every published value, in published
  order. A field that any station publishes more than once is a list throughout.
- **Physical facts:** each product's evidenced facts come from
  :mod:`rivretrieve._internal.providers.uk_ea.series`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_original_recording,
    read_selection_document,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import (
    NativeTable,
    RetrievedAt,
    read_native_table,
    stamp_native_table,
)
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.uk_ea.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.uk_ea.series import physical_facts
from rivretrieve._internal.source_series import SourceIdentity

__all__ = [
    "INVENTORY_KINDS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedUkEaCatalogue",
    "ProductSpec",
    "UkEaCatalogueSources",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("uk_ea")
PROVIDER_NAME = "Environment Agency (England), Hydrology API"
MEASURE_NAMESPACE = "uk_ea/measures"

_CORE = "http://environment.data.gov.uk/reference/def/core/"
_QUALIFIED = _CORE + "Qualified"
_MEASURED = _CORE + "Measured"

AVAILABILITY_REASON = (
    "The Environment Agency station listing lists this measure for the station; readings were not checked."
)

#: Selection capture kinds for the measure inventories, in build order.
INVENTORY_KINDS = ("measures_waterflow", "measures_level", "measures_temperature")


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One published product, keyed by the inventory fields that classify a measure."""

    product_id: str
    parameter: str
    period: int
    value_statistic: str
    unit_name: str
    observation_type: str

    @property
    def native_id(self) -> str:
        """Published classifying fields: parameter|period|valueStatistic|unitName|observationType."""
        statistic = self.value_statistic.removeprefix(_CORE)
        observation = self.observation_type.removeprefix(_CORE)
        return f"{self.parameter}|{self.period}|{statistic}|{self.unit_name}|{observation}"

    @property
    def measure_column(self) -> str:
        return f"measure_{self.product_id}"

    @property
    def key(self) -> tuple[str, int, str, str, str]:
        return (self.parameter, self.period, self.value_statistic, self.unit_name, self.observation_type)


def _spec(product_id: str, parameter: str, period: int, statistic: str, unit_name: str) -> ProductSpec:
    return ProductSpec(product_id, parameter, period, _CORE + statistic, unit_name, _QUALIFIED)


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    _spec("discharge_15min_instantaneous", "flow", 900, "instantaneous", "m3/s"),
    _spec("discharge_daily_max", "flow", 86400, "maximum", "m3/s"),
    _spec("discharge_daily_mean", "flow", 86400, "mean", "m3/s"),
    _spec("discharge_daily_min", "flow", 86400, "minimum", "m3/s"),
    _spec("stage_15min_instantaneous", "level", 900, "instantaneous", "m"),
    _spec("stage_daily_max", "level", 86400, "maximum", "m"),
    _spec("stage_daily_min", "level", 86400, "minimum", "m"),
    _spec("water_temperature_15min_instantaneous", "TEMPERATURE", 900, "instantaneous", "°C"),
    _spec("water_temperature_daily_max", "TEMPERATURE", 86400, "maximum", "°C"),
    _spec("water_temperature_daily_mean", "TEMPERATURE", 86400, "mean", "°C"),
    _spec("water_temperature_daily_min", "TEMPERATURE", 86400, "minimum", "°C"),
)
_SPEC_BY_KEY = {spec.key: spec for spec in PRODUCT_SPECS}

#: Embedded ``parameter`` values whose measures can be in scope; all others are out of scope.
IN_SCOPE_PARAMETERS = frozenset({"flow", "level", "TEMPERATURE"})


def _is_published_out_of_scope(inventory: Mapping[str, object]) -> bool:
    """Published measures of in-scope parameters that the agreed scope excludes.

    Groundwater level is published in ``mAOD``; Measured water temperature comes
    from water-quality sites. Any other unrecognised combination fails the build.
    """
    parameter = inventory.get("parameter")
    if parameter == "level" and inventory.get("unitName") == "mAOD":
        return True
    return parameter == "TEMPERATURE" and _reference_id(inventory.get("observationType")) == _MEASURED


NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "notation": pl.String,
        "label": pl.List(pl.String),
        "riverName": pl.List(pl.String),
        "lat": pl.Float64,
        "long": pl.Float64,
        "catchmentArea": pl.Float64,
        "dateOpened": pl.Date,
        "dateClosed": pl.List(pl.Date),
        "stationGuid": pl.List(pl.String),
        "wiskiID": pl.List(pl.String),
        "stationReference": pl.String,
        "RLOIid": pl.List(pl.String),
        "nrfaStationID": pl.String,
        "colocatedStation": pl.List(pl.String),
        "status": pl.List(pl.String),
        "statusReason": pl.String,
        "dataQualityMessage": pl.String,
        **{spec.measure_column: pl.String for spec in PRODUCT_SPECS},
    }
)


@dataclass(frozen=True)
class UkEaCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True)
class GeneratedUkEaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _reference_id(value: object) -> str | None:
    if isinstance(value, dict):
        identity = cast("dict[str, object]", value).get("@id")
        return identity if isinstance(identity, str) else None
    return None


def _items(payload: object, *, label: str) -> list[dict[str, object]]:
    """Return a complete listing's items, refusing a response the page limit may have truncated."""
    if not isinstance(payload, dict):
        raise FatalContractError(f"uk_ea {label} must be a JSON object")
    payload = cast("dict[str, object]", payload)
    items, meta = payload.get("items"), payload.get("meta")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise FatalContractError(f"uk_ea {label} requires an items list of objects")
    limit = cast("dict[str, object]", meta).get("limit") if isinstance(meta, dict) else None
    if type(limit) is not int or len(items) >= limit:
        raise FatalContractError(f"uk_ea {label} may be truncated by its page limit")
    return cast("list[dict[str, object]]", items)


def measure_inventory(payloads: Sequence[object]) -> dict[str, dict[str, object]]:
    """Index retained measure inventory records by their published ``@id``."""
    inventory: dict[str, dict[str, object]] = {}
    for payload in payloads:
        for record in _items(payload, label="measure inventory"):
            identity = record.get("@id")
            if not isinstance(identity, str) or not identity:
                raise FatalContractError("uk_ea measure inventory record requires an @id")
            if identity in inventory and inventory[identity] != record:
                raise FatalContractError(f"uk_ea measure inventories disagree about {identity!r}")
            inventory[identity] = record
    return inventory


def _classify(measure: dict[str, object], station: str, inventory: Mapping[str, dict[str, object]]):
    """Return the product for one embedded measure, ``None`` when published but out of scope."""
    identity = measure.get("@id")
    if not isinstance(identity, str) or not identity:
        raise FatalContractError(f"uk_ea station {station!r} lists a measure without an @id")
    if not isinstance(measure.get("parameter"), str):
        raise FatalContractError(f"uk_ea measure {identity!r} is listed without a parameter")
    record = inventory.get(identity)
    if record is None:
        if measure["parameter"] in IN_SCOPE_PARAMETERS:
            raise FatalContractError(f"uk_ea measure {identity!r} is not classified by a retained inventory")
        # Only the flow, level and temperature inventories are retained; other parameters are out of scope.
        return None
    if (
        record.get("parameter") != measure.get("parameter")
        or record.get("period") != measure.get("period")
        or _reference_id(record.get("valueStatistic")) != _reference_id(measure.get("valueStatistic"))
    ):
        raise FatalContractError(f"uk_ea measure {identity!r} disagrees with its inventory record")
    if _reference_id(record.get("station")) != station:
        raise FatalContractError(f"uk_ea inventory places measure {identity!r} at another station")
    if _is_published_out_of_scope(record):
        return None
    if record.get("qualifier") is not None:
        raise FatalContractError(f"uk_ea in-scope measure {identity!r} carries a qualifier")
    if record.get("datumType") is not None:
        # Stage datum is recorded as source_silent only while no in-scope measure names one.
        raise FatalContractError(f"uk_ea in-scope measure {identity!r} carries a datumType")
    period = record.get("period")
    key = (
        record.get("parameter"),
        period if type(period) is int else None,
        _reference_id(record.get("valueStatistic")),
        record.get("unitName"),
        _reference_id(record.get("observationType")),
    )
    spec = _SPEC_BY_KEY.get(cast("tuple[str, int, str, str, str]", key))
    if spec is None:
        raise FatalContractError(f"uk_ea measure {identity!r} has unrecognised published fields {key!r}")
    return spec, identity


def _published_strings(
    station: Mapping[str, object], field: str, notation: str, *, key: str | None
) -> list[str] | None:
    """Return every published string of a field in published order, ``None`` when it is absent.

    ``key`` names the member that holds the string where the source publishes objects.
    """
    value = station.get(field)
    if value is None:
        return None
    items = value if isinstance(value, list) else [value]
    if key is not None:
        items = [cast("dict[str, object]", item).get(key) if isinstance(item, dict) else None for item in items]
    if not items or any(not isinstance(item, str) for item in items):
        raise FatalContractError(f"uk_ea station {notation!r} has an unsupported {field} value")
    return cast("list[str]", items)


def _published_dates(station: Mapping[str, object], field: str, notation: str) -> list[date] | None:
    values = _published_strings(station, field, notation, key=None)
    if values is None:
        return None
    try:
        return [datetime.strptime(value, "%Y-%m-%d").date() for value in values]
    except ValueError as error:
        raise FatalContractError(f"uk_ea station {notation!r} has an unsupported {field} value") from error


def _single[T](values: list[T] | None, field: str, notation: str) -> T | None:
    if values is None:
        return None
    if len(values) != 1:
        raise FatalContractError(f"uk_ea station {notation!r} has an unsupported {field} value")
    return values[0]


def _colocated_stations(
    station: Mapping[str, object], notation: str, notations: Mapping[object, object]
) -> list[object] | None:
    """Return the published ``notation`` of each station that a co-location link names."""
    links = _published_strings(station, "colocatedStation", notation, key="@id")
    if links is None:
        return None
    if any(link not in notations for link in links):
        raise FatalContractError(f"uk_ea station {notation!r} links to an unlisted station")
    return [notations[link] for link in links]


def _descriptive_values(station: Mapping[str, object], notation: str) -> dict[str, object]:
    """Read the descriptive station fields without choosing, joining or dropping a value."""
    listed_keys = {
        "label": None,
        "riverName": None,
        "stationGuid": None,
        "wiskiID": None,
        "RLOIid": None,
        "status": "label",
    }
    return {
        **{field: _published_strings(station, field, notation, key=key) for field, key in listed_keys.items()},
        **{
            field: _single(_published_strings(station, field, notation, key=None), field, notation)
            for field in ("stationReference", "nrfaStationID", "statusReason", "dataQualityMessage")
        },
        "dateOpened": _single(_published_dates(station, "dateOpened", notation), "dateOpened", notation),
        "dateClosed": _published_dates(station, "dateClosed", notation),
    }


def _number(value: object, *, field: str, station: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise FatalContractError(f"uk_ea station {station!r} has a non-numeric {field}")
    return float(value)


def station_native_table(listing: object, inventories: Sequence[object], *, retrieved_at: RetrievedAt) -> NativeTable:
    """Derive one native row per listed station with at least one in-scope measure."""
    inventory = measure_inventory(inventories)
    rows: dict[str, dict[str, object]] = {}
    seen: set[str] = set()
    listed = _items(listing, label="station listing")
    notations = {station.get("@id"): station.get("notation") for station in listed}
    for station in listed:
        notation = station.get("notation")
        if not isinstance(notation, str) or not notation.strip():
            raise FatalContractError("uk_ea station requires a nonblank notation")
        if notation in seen:
            raise FatalContractError(f"uk_ea station listing repeats notation {notation!r}")
        seen.add(notation)
        identity = station.get("@id")
        if not isinstance(identity, str):
            raise FatalContractError(f"uk_ea station {notation!r} requires an @id")
        measures = station.get("measures")
        if measures is None:
            measures = []
        if not isinstance(measures, list) or any(not isinstance(item, dict) for item in measures):
            raise FatalContractError(f"uk_ea station {notation!r} requires a measures list")
        selected: dict[str, str] = {}
        for measure in cast("list[dict[str, object]]", measures):
            classified = _classify(measure, identity, inventory)
            if classified is None:
                continue
            spec, measure_id = classified
            if spec.product_id in selected:
                raise FatalContractError(
                    f"uk_ea station {notation!r} lists two measures for product {spec.product_id!r}"
                )
            selected[spec.product_id] = measure_id
        if not selected:
            continue
        lat = _number(station.get("lat"), field="lat", station=notation)
        lon = _number(station.get("long"), field="long", station=notation)
        if (lat is None) != (lon is None):
            raise FatalContractError(f"uk_ea station {notation!r} publishes only one coordinate")
        rows[notation] = {
            "notation": notation,
            "lat": lat,
            "long": lon,
            "catchmentArea": _number(station.get("catchmentArea"), field="catchmentArea", station=notation),
            **_descriptive_values(station, notation),
            "colocatedStation": _colocated_stations(station, notation, notations),
            **{spec.measure_column: selected.get(spec.product_id) for spec in PRODUCT_SPECS},
        }
    frame = pl.DataFrame(list(rows.values()), schema=NATIVE_SOURCE_SCHEMA).sort("notation")
    return stamp_native_table(frame, retrieved_at)


def _build_products() -> ProductCatalog:
    rows = [
        product_row(str(PROVIDER_ID), spec.product_id, spec.native_id, physical_facts(spec.product_id))
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_stations(native_table: NativeTable) -> StationCatalog:
    return (
        native_table.data.select(
            pl.lit(str(PROVIDER_ID)).alias("provider_id"),
            pl.col("notation").alias("station_id"),
            pl.col("lat").alias("latitude"),
            pl.col("long").alias("longitude"),
            pl.lit("unknown").alias("crs"),
        )
        .cast(STATION_CATALOG_SCHEMA.polars_schema)
        .sort("station_id")
    )


def _measure_pairs(native_table: NativeTable) -> list[tuple[str, ProductSpec, str]]:
    pairs = []
    for row in native_table.data.iter_rows(named=True):
        for spec in PRODUCT_SPECS:
            measure = row[spec.measure_column]
            if measure is not None:
                pairs.append((cast("str", row["notation"]), spec, cast("str", measure)))
    return pairs


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": station,
            "product_id": spec.product_id,
            "availability": "unknown",
            "availability_reason": AVAILABILITY_REASON,
            "published_record_start_date": None,
            "published_record_end_date": None,
            "last_catalogue_check": checked_on,
        }
        for station, spec, _ in _measure_pairs(native_table)
    ]
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )


def _measure_descriptions(native_table: NativeTable) -> SourceDescriptions:
    """Describe each listed measure as its own source series, keyed by its published ``@id``."""
    descriptions = tuple(
        SourceDescription(
            product_id=spec.product_id,
            station_id=station,
            native_coordinate=measure,
            identity=SourceIdentity(
                namespace=MEASURE_NAMESPACE,
                published_id=measure,
                origin="catalogue",
                evidence=(f"catalogue:{PROVIDER_ID}:source.station.listing",),
            ),
            facts=(physical_facts(spec.product_id),),
        )
        for station, spec, measure in sorted(
            _measure_pairs(native_table), key=lambda item: (item[0], item[1].product_id)
        )
    )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=descriptions)


def _build_provider_info(checked_on: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }


def build_catalogue(
    native_table: NativeTable,
    station_origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedUkEaCatalogue:
    """Build validated ``uk_ea`` catalogue tables from the derived native table."""
    if provenance.provider_id != str(PROVIDER_ID):
        raise FatalContractError("uk_ea catalogue requires its selected acquisition provenance")
    if native_table.data["retrieved_at"].dt.date().unique().to_list() != [checked_on]:
        raise FatalContractError("uk_ea last catalogue check must be the retained listing's retrieval date")
    stations = _build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    products = _build_products()
    station_products = _build_station_products(native_table, checked_on)
    provider_info = _build_provider_info(checked_on, provenance)
    source_descriptions = _measure_descriptions(native_table)
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedUkEaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedUkEaCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified ``uk_ea`` catalogue artifacts to ``destination``."""
    publish_catalogue_dir(
        Path(destination),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=tuple(metadata_fields),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="uk_ea"),
    )
    recordings: list[RecordingReference] = []
    bodies: dict[str, tuple[object, RecordingReference]] = {}
    for capture in cast("list[dict[str, object]]", selection["captures"]):
        kind = str(capture["kind"])
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture["body"]:
            raise FatalContractError(f"uk_ea selected body disagrees with recording identity for {kind!r}")
        content = read_original_recording(evidence_root, reference, input_receipt=input_receipt, label="uk_ea original")
        recordings.append(reference)
        if kind in ("stations", *INVENTORY_KINDS):
            if kind in bodies:
                raise FatalContractError(f"uk_ea selection requires exactly one {kind!r} capture")
            bodies[kind] = (json.loads(content), reference)
        elif kind not in ("reference", "attribution", "water_day", "time_zone"):
            raise FatalContractError(f"Unsupported uk_ea capture kind {kind!r}")
    missing = {"stations", *INVENTORY_KINDS} - bodies.keys()
    if missing:
        raise FatalContractError(f"uk_ea selection lacks captures {sorted(missing)!r}")
    listing, listing_reference = bodies["stations"]
    reconstructed = station_native_table(
        listing,
        [bodies[kind][0] for kind in INVENTORY_KINDS],
        retrieved_at=RetrievedAt(listing_reference.retrieved_at),
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct the native table offline from verified selected originals."""
    return _read_selection_and_originals(evidence_root, selection_path=selection_path, input_receipt=input_receipt)[2]


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> UkEaCatalogueSources:
    """Read an explicitly selected offline ``uk_ea`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.uk_ea.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"uk_ea required input {native_path!r} is absent from selected inputs")
    member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path, expected_sha256=member.sha256, expected_byte_size=member.byte_size
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("uk_ea retained native table differs from selected original reconstruction")
    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=cast("str", selection["native_revision"]),
            sha256=member.sha256,
            byte_size=member.byte_size,
        ),
        recordings,
        acquisitions=tuple(
            AcquisitionRecord.model_validate(item)
            for item in cast("list[object]", selection["publication_acquisitions"])
        ),
        source_bindings=tuple(
            FactBinding.model_validate(item) for item in cast("list[object]", selection["source_bindings"])
        ),
        statements=tuple(
            SourceStatement.model_validate(item) for item in cast("list[object]", selection["statements"])
        ),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    checked_on = date.fromisoformat(cast("str", selection["checked_on"]))
    return UkEaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``uk_ea`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance, cast("list[dict[str, object]]", selection["captures"]), require_receipt=False
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or the ``uk_ea`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/uk_ea/official/selection.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(args.out, evidence_root)
    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0
    if args.build_inputs is None:
        raise FatalContractError("uk_ea catalogue publication requires explicit --build-inputs")
    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table, STATION_CATALOGUE_ORIGINS, checked_on=sources.checked_on, provenance=sources.provenance
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
