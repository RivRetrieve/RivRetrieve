"""Official Germany (Rhineland-Palatinate) LfU RLP Wasserportal (``de_rlp``) series identity and physical facts.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and future live parsing share one
deterministic contract across the four admitted REST v01 products
(``P15_Q``, ``P15_W``, ``PTM_Q``, ``PTM_W``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    stable_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = f"{PROVIDER_ID}.restdienste_v01"

# Evidence handles bound in origins.py / declarations/de_rlp/catalogue.json.
EV_REST_ROUTES = f"catalogue:{PROVIDER_ID}:source.product.rest_v01_routes"
EV_SERIES_MEANING = f"catalogue:{PROVIDER_ID}:source.product.series_meaning_witnesses"
EV_PEGELNULLPUNKT = f"catalogue:{PROVIDER_ID}:source.station.pegelnullpunkt"

_PRODUCT_EVIDENCE: tuple[str, ...] = (EV_REST_ROUTES, EV_SERIES_MEANING)
_PNP_DATUM_EVIDENCE: tuple[str, ...] = (EV_PEGELNULLPUNKT,)

_SILENT = EvidenceFact(state=EvidenceState.SOURCE_SILENT)
_NOT_ESTABLISHED = EvidenceFact()

VALID_PNP_DATUMS: frozenset[str] = frozenset({"DHHN2016", "DHHN92"})


def _known(value: str, evidence: tuple[str, ...] = _PRODUCT_EVIDENCE) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


@dataclass(frozen=True, slots=True)
class DeRlpProductSpec:
    """Verified LfU RLP REST v01 product coordinates, physical facts, and clipping rule."""

    product_id: Literal["P15_Q", "P15_W", "PTM_Q", "PTM_W"]
    native_id: Literal["P15/Q", "P15/W", "PTM/Q", "PTM/W"]
    observed_property: Literal["discharge", "stage"]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m³/s", "cm"]
    normalized_unit: Literal["m3/s", "cm"]
    target_unit: Literal["m3/s", "m"]
    frequency: Literal["PT15M", "P1D"]
    statistic: Literal["mean"] | None
    clipping_axis: ClippingAxis
    membership_column: Literal["has_p15_q", "has_p15_w", "has_ptm_q", "has_ptm_w"]
    available_reason: str
    unknown_reason: str
    description: str


PRODUCT_SPECS: tuple[DeRlpProductSpec, ...] = (
    DeRlpProductSpec(
        product_id="P15_Q",
        native_id="P15/Q",
        observed_property="discharge",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency="PT15M",
        statistic=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_p15_q",
        available_reason="Non-null 15-minute discharge witnessed in retained REST v01 P15/Q captures.",
        unknown_reason="No non-null 15-minute discharge witnessed in retained REST v01 P15/Q full-rolling-span capture.",
        description="LfU RLP REST v01 15-minute river discharge (15-Minutenwerte, Abfluss Q)",
    ),
    DeRlpProductSpec(
        product_id="P15_W",
        native_id="P15/W",
        observed_property="stage",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency="PT15M",
        statistic=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_p15_w",
        available_reason="Non-null 15-minute stage witnessed in retained REST v01 P15/W captures.",
        unknown_reason="No non-null 15-minute stage witnessed in retained REST v01 P15/W full-rolling-span capture.",
        description="LfU RLP REST v01 15-minute river stage above gauge zero (15-Minutenwerte, Wasserstand W)",
    ),
    DeRlpProductSpec(
        product_id="PTM_Q",
        native_id="PTM/Q",
        observed_property="discharge",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_ptm_q",
        available_reason="Non-null daily discharge witnessed in retained REST v01 PTM/Q full-rolling-span capture.",
        unknown_reason="No non-null daily discharge witnessed in retained REST v01 PTM/Q full-rolling-span capture.",
        description="LfU RLP REST v01 daily mean river discharge (Tagesmittel, Abfluss Q)",
    ),
    DeRlpProductSpec(
        product_id="PTM_W",
        native_id="PTM/W",
        observed_property="stage",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_ptm_w",
        available_reason="Non-null daily stage witnessed in retained REST v01 PTM/W full-rolling-span capture.",
        unknown_reason="No non-null daily stage witnessed in retained REST v01 PTM/W full-rolling-span capture.",
        description="LfU RLP REST v01 daily mean river stage above gauge zero (Tagesmittel, Wasserstand W)",
    ),
)

SPECS_BY_PRODUCT_ID: Mapping[str, DeRlpProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def validate_station_id(station_id: str) -> str:
    """Validate a 10-digit ``de_rlp`` gauge identifier (``messstelleNr``)."""
    if not isinstance(station_id, str):
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a string, got {station_id!r}")
    clean = station_id.strip()
    if len(clean) != 10 or not clean.isdigit():
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a 10-digit numeric string, got {station_id!r}")
    return clean


def validate_pnp_datum(pnp_datum: str | None) -> str | None:
    """Validate an optional LfU RLP Pegelnullpunkt vertical datum token."""
    if pnp_datum is None:
        return None
    if not isinstance(pnp_datum, str) or pnp_datum not in VALID_PNP_DATUMS:
        raise FatalContractError(
            f"Unsupported {PROVIDER_ID} pnp_datum {pnp_datum!r}; expected one of {sorted(VALID_PNP_DATUMS)} or None"
        )
    return pnp_datum


@lru_cache(maxsize=64)
def physical_facts(
    spec: DeRlpProductSpec,
    *,
    pnp_datum: str | None = None,
) -> PhysicalFacts:
    """Construct verified immutable ``PhysicalFacts`` for one ``de_rlp`` product and optional stage datum."""
    checked_datum = validate_pnp_datum(pnp_datum)
    if spec.quantity == "stage":
        vertical_reference = _known("gauge_zero", _PRODUCT_EVIDENCE)
        vertical_datum = (
            _known(checked_datum, _PNP_DATUM_EVIDENCE)
            if checked_datum is not None
            else EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=_PNP_DATUM_EVIDENCE)
        )
    else:
        vertical_reference = _NOT_ESTABLISHED
        vertical_datum = _NOT_ESTABLISHED

    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known(spec.quantity),
        source_unit=_known(spec.source_unit),
        normalized_unit=spec.normalized_unit,
        frequency=_known(spec.frequency),
        statistic=_known(spec.statistic) if spec.statistic is not None else _SILENT,
        temporal_support=_SILENT,
        day_definition=_SILENT,
        timestamp_anchor=_SILENT,
        time_zone=_SILENT,
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=spec.clipping_axis,
        label_time=None,
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


def _source_identity(
    spec: DeRlpProductSpec,
    *,
    origin: Literal["catalogue", "response", "mapping"],
) -> SourceIdentity:
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin=origin,
        evidence=_PRODUCT_EVIDENCE,
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    pnp_datum: str | None = None,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Build the canonical ``SourceSeries`` for one ``(station_id, product_id)`` pair."""
    clean_station = validate_station_id(station_id)
    try:
        spec = SPECS_BY_PRODUCT_ID[product_id]
    except KeyError as exc:
        raise FatalContractError(f"Unknown {PROVIDER_ID} product_id: {product_id!r}") from exc
    effective_datum = validate_pnp_datum(pnp_datum) if spec.quantity == "stage" else None
    identity = _source_identity(spec, origin=origin)
    facts = physical_facts(spec, pnp_datum=effective_datum)
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), clean_station, identity.namespace, identity.published_id),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def build_source_descriptions(
    station_products: tuple[tuple[str, str], ...],
    *,
    pnp_datum_by_station: Mapping[str, str | None],
) -> SourceDescriptions:
    """Build compact ``SourceDescriptions`` grouped by ``(product_id, vertical_datum)``."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions

    grouped: dict[tuple[str, str | None], list[str]] = {}
    for station_id, product_id in station_products:
        clean_station = validate_station_id(station_id)
        try:
            spec = SPECS_BY_PRODUCT_ID[product_id]
        except KeyError as exc:
            raise FatalContractError(f"Unknown {PROVIDER_ID} product_id: {product_id!r}") from exc
        if clean_station not in pnp_datum_by_station:
            raise FatalContractError(f"Missing pnp_datum entry for {PROVIDER_ID} station {clean_station!r}")
        datum = validate_pnp_datum(pnp_datum_by_station[clean_station]) if spec.quantity == "stage" else None
        grouped.setdefault((spec.product_id, datum), []).append(clean_station)

    descriptions: list[SourceDescription] = []
    for (product_id, datum), station_ids in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        spec = SPECS_BY_PRODUCT_ID[product_id]
        identity = _source_identity(spec, origin="catalogue")
        facts = physical_facts(spec, pnp_datum=datum)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=tuple(sorted(set(station_ids))),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.native_id,
                identity=identity,
                variant=None,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


__all__ = [
    "EV_PEGELNULLPUNKT",
    "EV_REST_ROUTES",
    "EV_SERIES_MEANING",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "SPECS_BY_PRODUCT_ID",
    "VALID_PNP_DATUMS",
    "DeRlpProductSpec",
    "build_source_descriptions",
    "physical_facts",
    "source_series",
    "validate_pnp_datum",
    "validate_station_id",
]
