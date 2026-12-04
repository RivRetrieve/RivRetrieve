"""Official Bavaria LfU GKD Bayern (``de_bayern``) series identities and physical facts contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and response parsing share one
deterministic contract across GKD Bayern's two stateless HTML ``tblsort`` streams:

1. ``.../jahreswerte/tabelle``: daily river tables (``P1D``) exposing ``mean``,
   ``max``, and ``min`` across ``discharge`` (``m³/s``), ``stage`` (``cm`` above
   gauge zero, ``v="W"``), and ``temperature`` (``°C``);
2. ``.../messwerte/tabelle``: sub-daily ``Einzelwerte`` river tables across all
   three quantities (``variant="einzelwerte"``), where sampling cadence varies
   across and within stations (15-minute and hourly) and HTML timestamps omit a
   UTC offset label.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Literal

from rivretrieve._internal.frequency import canonicalize_frequency
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    admission,
    stable_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescription

NAMESPACE_DAILY = "gkd.bayern.jahreswerte"
NAMESPACE_SUBDAILY = "gkd.bayern.messwerte"

UNITS: dict[str, str] = {
    "m3/s": "m3/s",
    "m³/s": "m3/s",
    "cm": "cm",
    "°C": "degC",
}

TARGET_UNITS: dict[str, str] = {
    "discharge": "m3/s",
    "stage": "m",
    "temperature": "degC",
}

_DAILY_EVIDENCE = (
    "catalogue:de_bayern:source.station_product.daily_table_witnesses",
    "catalogue:de_bayern:source.product.download_methodology",
)
_SUBDAILY_EVIDENCE = (
    "catalogue:de_bayern:source.station_product.subdaily_table_witnesses",
    "catalogue:de_bayern:source.product.download_methodology",
)
_GAUGE_ZERO_EVIDENCE = ("catalogue:de_bayern:source.station.pegelnullpunkt_definition",)

_PEGELNULLPUNKT_RE = re.compile(r"^\s*([+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?)\s*(.+?)\s*$")
_DRAINAGE_AREA_RE = re.compile(r"^\s*([+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?)\s*km(?:2|²)\s*$")


def _known_many(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(value=None, state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@dataclass(frozen=True, slots=True)
class DeBayernProductSpec:
    """Verified GKD Bayern HTML stream product coordinates, physical facts, and clipping rule."""

    product_id: str
    theme: Literal["abfluss", "wasserstand", "wassertemperatur"]
    stream: Literal["jahreswerte", "messwerte"]
    column_header: str
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    normalized_unit: str
    target_unit: str
    frequency: str | None
    statistic: Literal["mean", "max", "min"] | None
    temporal_support: str | None
    clipping_axis: ClippingAxis
    variant: str | None


PRODUCT_SPECS: tuple[DeBayernProductSpec, ...] = (
    # 1. Discharge (abfluss)
    DeBayernProductSpec(
        product_id="discharge_daily_mean",
        theme="abfluss",
        stream="jahreswerte",
        column_header="Mittelwert [m³/s]",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="discharge_daily_max",
        theme="abfluss",
        stream="jahreswerte",
        column_header="Maximum [m³/s]",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency="P1D",
        statistic="max",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="discharge_daily_min",
        theme="abfluss",
        stream="jahreswerte",
        column_header="Minimum [m³/s]",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency="P1D",
        statistic="min",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="discharge_subdaily",
        theme="abfluss",
        stream="messwerte",
        column_header="Abfluss [m³/s]",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency=None,
        statistic=None,
        temporal_support=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        variant="einzelwerte",
    ),
    # 2. Stage (wasserstand, v="W" only)
    DeBayernProductSpec(
        product_id="stage_daily_mean",
        theme="wasserstand",
        stream="jahreswerte",
        column_header="Mittelwert [cm]",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="stage_daily_max",
        theme="wasserstand",
        stream="jahreswerte",
        column_header="Maximum [cm]",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency="P1D",
        statistic="max",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="stage_daily_min",
        theme="wasserstand",
        stream="jahreswerte",
        column_header="Minimum [cm]",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency="P1D",
        statistic="min",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="stage_subdaily",
        theme="wasserstand",
        stream="messwerte",
        column_header="Wasserstand [cm]",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency=None,
        statistic=None,
        temporal_support=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        variant="einzelwerte",
    ),
    # 3. Water temperature (wassertemperatur)
    DeBayernProductSpec(
        product_id="temperature_daily_mean",
        theme="wassertemperatur",
        stream="jahreswerte",
        column_header="Wassertemperatur [°C]",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        target_unit="degC",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="temperature_daily_max",
        theme="wassertemperatur",
        stream="jahreswerte",
        column_header="Maximum [°C]",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        target_unit="degC",
        frequency="P1D",
        statistic="max",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="temperature_daily_min",
        theme="wassertemperatur",
        stream="jahreswerte",
        column_header="Minimum [°C]",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        target_unit="degC",
        frequency="P1D",
        statistic="min",
        temporal_support=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        variant=None,
    ),
    DeBayernProductSpec(
        product_id="temperature_subdaily",
        theme="wassertemperatur",
        stream="messwerte",
        column_header="Wassertemperatur [°C]",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        target_unit="degC",
        frequency=None,
        statistic=None,
        temporal_support=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        variant="einzelwerte",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, DeBayernProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPECS_BY_ROUTE_COLUMN: dict[tuple[str, str, str], DeBayernProductSpec] = {
    (spec.theme, spec.stream, spec.column_header): spec for spec in PRODUCT_SPECS
}


def validate_station_id(station: str) -> str:
    """Validate canonical 8-digit ASCII GKD Bayern gauging station identifier."""
    if len(station) != 8 or not station.isascii() or not station.isdigit():
        raise FatalContractError(f"de_bayern station_id must be an 8-digit ASCII code: {station!r}")
    return station


def parse_pegelnullpunkt(raw: str | None) -> tuple[float | None, str | None]:
    """Split verbatim Stammdaten ``Pegelnullpunktshöhe`` into ``(height_m, unit_datum_suffix)``.

    Examples
    --------
    - ``"437,85 m NHN (DHHN2016)"`` -> ``(437.85, "m NHN (DHHN2016)")``
    - ``"286,44 m ü. NN"`` -> ``(286.44, "m ü. NN")``
    - ``"--"`` or ``None`` -> ``(None, None)``
    """
    if raw is None:
        return None, None
    cleaned = " ".join(raw.split())
    if not cleaned or cleaned == "--":
        return None, None
    match = _PEGELNULLPUNKT_RE.match(cleaned)
    if match is None:
        raise FatalContractError(f"de_bayern Pegelnullpunktshöhe could not be parsed: {raw!r}")
    num_token, suffix = match.group(1), match.group(2)
    value = float(num_token.replace(".", "").replace(",", "."))
    if not isfinite(value):
        raise FatalContractError(f"de_bayern Pegelnullpunktshöhe is non-finite: {raw!r}")
    if not suffix.startswith("m"):
        raise FatalContractError(f"de_bayern Pegelnullpunktshöhe unit is not metres: {raw!r}")
    return value, suffix


def parse_drainage_area_km2(raw: str | None) -> float | None:
    """Parse Stammdaten ``Einzugsgebiet`` (for example ``'359,10 km2'``) into ``km²``."""
    if raw is None:
        return None
    cleaned = " ".join(raw.split())
    if not cleaned or cleaned == "--":
        return None
    match = _DRAINAGE_AREA_RE.match(cleaned)
    if match is None:
        raise FatalContractError(f"de_bayern Einzugsgebiet could not be parsed: {raw!r}")
    value = float(match.group(1).replace(".", "").replace(",", "."))
    if not isfinite(value) or value < 0.0:
        raise FatalContractError(f"de_bayern Einzugsgebiet must be non-negative finite: {raw!r}")
    return value


def product_native_coordinate(spec: DeBayernProductSpec) -> str:
    """Return canonical native coordinate identifier for ``products.parquet`` and descriptors."""
    return f"{spec.theme}:{spec.stream}:{spec.column_header}"


def product_identity(
    spec: DeBayernProductSpec,
    *,
    origin: Literal["catalogue", "response"] = "catalogue",
    evidence: tuple[str, ...] | None = None,
) -> SourceIdentity:
    """Construct the ``SourceIdentity`` distinguishing GKD daily and sub-daily streams."""
    default_ev = _DAILY_EVIDENCE if spec.stream == "jahreswerte" else _SUBDAILY_EVIDENCE
    evs = evidence if evidence is not None else default_ev
    namespace = NAMESPACE_DAILY if spec.stream == "jahreswerte" else NAMESPACE_SUBDAILY
    return SourceIdentity(
        namespace=namespace,
        published_id=spec.column_header,
        origin=origin,
        evidence=evs,
    )


def product_physical_facts(
    product_id: str,
    *,
    source_unit: str | None = None,
    vertical_datum: str | None = None,
    evidence: tuple[str, ...] | None = None,
    stage_reference_evidence: tuple[str, ...] = _GAUGE_ZERO_EVIDENCE,
) -> PhysicalFacts:
    """Construct admission-validated ``PhysicalFacts`` for one ``de_bayern`` product."""
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported de_bayern product_id: {product_id!r}")

    resolved_unit = spec.source_unit if source_unit is None else source_unit.strip()
    if resolved_unit != spec.source_unit:
        raise FatalContractError(
            f"de_bayern product {product_id!r} requires source unit {spec.source_unit!r}, got {resolved_unit!r}"
        )

    canonical_frequency = canonicalize_frequency(spec.frequency) if spec.frequency is not None else None
    default_ev = _DAILY_EVIDENCE if spec.stream == "jahreswerte" else _SUBDAILY_EVIDENCE
    evs = evidence if evidence is not None else default_ev

    datum_fact = (
        _known_many(vertical_datum, *stage_reference_evidence)
        if spec.quantity == "stage" and vertical_datum
        else EvidenceFact()
    )
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known_many(spec.quantity, *evs),
        source_unit=_known_many(resolved_unit, *evs),
        normalized_unit=spec.normalized_unit,
        frequency=_known_many(canonical_frequency, *evs) if canonical_frequency is not None else EvidenceFact(),
        statistic=_known_many(spec.statistic, *evs) if spec.statistic is not None else EvidenceFact(),
        temporal_support=(
            _known_many(spec.temporal_support, *evs) if spec.temporal_support is not None else EvidenceFact()
        ),
        day_definition=EvidenceFact(),
        timestamp_anchor=EvidenceFact(),
        time_zone=_source_silent(*evs),
        vertical_reference=(
            _known_many("gauge_zero", *stage_reference_evidence) if spec.quantity == "stage" else EvidenceFact()
        ),
        vertical_datum=datum_fact,
        clipping_axis=spec.clipping_axis,
    )
    facts = facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})
    decision = admission(facts)
    if decision.status != "supported" or decision.target_unit != spec.target_unit:
        raise FatalContractError(f"de_bayern product {product_id!r} failed admission: {decision.reason}")
    return facts


def route_product_facts(product_id: str) -> PhysicalFacts:
    """Return canonical route-level physical facts for ``products.parquet``."""
    return product_physical_facts(product_id)


def source_series(
    station: str,
    product_id: str,
    *,
    source_unit: str | None = None,
    vertical_datum: str | None = None,
    origin: Literal["catalogue", "response"] = "catalogue",
    identity_evidence: tuple[str, ...] | None = None,
    fact_evidence: tuple[str, ...] | None = None,
    stage_reference_evidence: tuple[str, ...] = _GAUGE_ZERO_EVIDENCE,
) -> SourceSeries:
    """Resolve one witnessed GKD Bayern ``SourceSeries`` with separated identity and physical facts."""
    clean_station = validate_station_id(station)
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported de_bayern product_id: {product_id!r}")
    identity = product_identity(spec, origin=origin, evidence=identity_evidence)
    facts = product_physical_facts(
        product_id,
        source_unit=source_unit,
        vertical_datum=vertical_datum,
        evidence=fact_evidence if fact_evidence is not None else identity_evidence,
        stage_reference_evidence=stage_reference_evidence,
    )
    return SourceSeries(
        series_id=stable_id(
            "de_bayern",
            clean_station,
            spec.product_id,
            identity.namespace,
            identity.published_id,
            spec.variant or "",
        ),
        provider_id="de_bayern",
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        variant=spec.variant,
        facts=(facts,),
    )


def build_source_descriptions(
    grouped_stations: Sequence[tuple[str, str | None, Sequence[str]]],
) -> tuple[SourceDescription, ...]:
    """Construct compact station-grouped ``SourceDescription`` records for ``de_bayern``."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    descriptions = []
    for product_id, vertical_datum, station_ids in grouped_stations:
        spec = SPECS_BY_PRODUCT_ID.get(product_id)
        if spec is None:
            raise FatalContractError(f"Unsupported de_bayern product_id in associations: {product_id!r}")
        if not station_ids:
            raise FatalContractError(f"Empty station group for de_bayern product {product_id!r}")
        identity = product_identity(spec, origin="catalogue")
        facts = product_physical_facts(product_id, vertical_datum=vertical_datum)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=tuple(sorted(station_ids)),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=product_native_coordinate(spec),
                identity=identity,
                variant=spec.variant,
                facts=(facts,),
            )
        )
    return tuple(descriptions)
