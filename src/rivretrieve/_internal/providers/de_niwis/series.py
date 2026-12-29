"""Published Germany BfG/LAWA NIWIS (``de_niwis``) series identities, physical facts, and row classification."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Literal

from rivretrieve._internal.catalogues.products import product_row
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
    known,
    stable_id,
)

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = f"{PROVIDER_ID}.daten"
MISSING_SENTINEL = -777.0

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATION_ID_RE = re.compile(r"^DESM_[A-Za-z0-9._-]+$")

_ROUTES_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.niwis_daily_routes"
_SERIES_MEANING_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.series_meaning_witnesses"
_VERTICAL_DATUM_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station.pegelnullpunkt_unit_and_datum"


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Verified physical contract for one NIWIS daily surface-water product."""

    product_id: Literal["abfluss", "wasserstand"]
    native_id: str
    quantity: Literal["discharge", "stage"]
    source_unit: str
    normalized_unit: str
    membership_column: str
    available_reason: str
    unknown_reason: str


PRODUCT_SPECS: Mapping[str, ProductSpec] = {
    "abfluss": ProductSpec(
        product_id="abfluss",
        native_id="abfluss",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        membership_column="has_abfluss",
        available_reason="Non-sentinel daily discharge witnessed in retained NIWIS two-pass /api/daten/abfluss captures.",
        unknown_reason="No finite non-sentinel discharge witnessed in retained NIWIS two-pass /api/daten/abfluss captures.",
    ),
    "wasserstand": ProductSpec(
        product_id="wasserstand",
        native_id="wasserstand",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        membership_column="has_wasserstand",
        available_reason="Non-sentinel daily stage witnessed in retained NIWIS two-pass /api/daten/wasserstand captures.",
        unknown_reason="No finite non-sentinel stage witnessed in retained NIWIS two-pass /api/daten/wasserstand captures.",
    ),
}


@dataclass(frozen=True, slots=True)
class ClassifiedObservationRow:
    """Validated NIWIS daily observation slot after ``-777.0`` / ``null`` sentinel classification."""

    observation_date: datetime
    measured: bool
    value: float | None
    flag: str | None


@lru_cache(maxsize=64)
def physical_facts(product_id: str, *, vertical_datum: str | None = None) -> PhysicalFacts:
    """Build verified Step 3 ``PhysicalFacts`` for one NIWIS product (and stage vertical datum)."""
    spec = PRODUCT_SPECS.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")

    silent_temporal = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(_SERIES_MEANING_EVIDENCE,))
    if spec.quantity == "stage":
        if not isinstance(vertical_datum, str) or not vertical_datum.strip():
            raise FatalContractError(
                f"{PROVIDER_ID} stage product {product_id!r} requires non-blank station hoehensystem datum"
            )
        vertical_reference = EvidenceFact(
            value="gauge_zero",
            state=EvidenceState.KNOWN,
            evidence=(_VERTICAL_DATUM_EVIDENCE, _SERIES_MEANING_EVIDENCE),
        )
        datum_fact = known(vertical_datum, _VERTICAL_DATUM_EVIDENCE)
    else:
        if vertical_datum is not None:
            raise FatalContractError(f"{PROVIDER_ID} discharge product {product_id!r} does not accept vertical_datum")
        vertical_reference = EvidenceFact()
        datum_fact = EvidenceFact()

    fact = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(
            value=spec.quantity,
            state=EvidenceState.KNOWN,
            evidence=(_ROUTES_EVIDENCE, _SERIES_MEANING_EVIDENCE),
        ),
        source_unit=known(spec.source_unit, _SERIES_MEANING_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=known("P1D", _SERIES_MEANING_EVIDENCE),
        statistic=known("mean", _SERIES_MEANING_EVIDENCE),
        time_zone=silent_temporal,
        day_definition=silent_temporal,
        temporal_support=silent_temporal,
        timestamp_anchor=silent_temporal,
        label_time=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        vertical_reference=vertical_reference,
        vertical_datum=datum_fact,
    )
    return fact.model_copy(update={"facts_id": stable_id(fact.model_dump_json(exclude={"facts_id"}))})


def validate_station_id(station_id: str) -> str:
    """Validate one NIWIS ``messstelleNr`` surface-water identifier before request dispatch."""
    if (
        not isinstance(station_id, str)
        or not station_id
        or station_id != station_id.strip()
        or ".." in station_id
        or _STATION_ID_RE.fullmatch(station_id) is None
    ):
        raise FatalContractError(f"Invalid {PROVIDER_ID} station_id: {station_id!r}")
    return station_id


def series_identity(product_id: str, *, origin: Literal["catalogue", "response"] = "catalogue") -> SourceIdentity:
    """Build the published ``SourceIdentity`` for one NIWIS daily product route."""
    spec = PRODUCT_SPECS.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        origin=origin,
        evidence=(_ROUTES_EVIDENCE,),
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    vertical_datum: str | None = None,
    origin: Literal["catalogue", "response"] = "catalogue",
) -> SourceSeries:
    """Build a canonical ``SourceSeries`` for one NIWIS ``(station_id, product_id)`` pair."""
    identity = series_identity(product_id, origin=origin)
    facts = physical_facts(product_id, vertical_datum=vertical_datum if product_id == "wasserstand" else None)
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), station_id, identity.namespace, identity.published_id),
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Project verified Step 3 ``PhysicalFacts`` into canonical ``products.parquet`` rows."""
    rows: list[dict[str, object]] = []
    for product_id in sorted(PRODUCT_SPECS):
        spec = PRODUCT_SPECS[product_id]
        # Representative facts for products.parquet (unit/frequency/statistic are identical across datums).
        rep_facts = physical_facts(product_id, vertical_datum="DHHN2016" if product_id == "wasserstand" else None)
        rows.append(product_row(str(PROVIDER_ID), spec.product_id, spec.native_id, rep_facts))
    return rows


def describe_associations(station_datums: Mapping[str, str | None]) -> SourceDescriptions:
    """Build compact ``SourceDescriptions``: 1 product-wide ``abfluss`` + per-``hoehensystem`` ``wasserstand`` groups."""
    if not station_datums:
        raise FatalContractError(f"{PROVIDER_ID} describe_associations requires at least one surface-water station")

    descriptions: list[SourceDescription] = [
        SourceDescription(
            product_id="abfluss",
            identity=series_identity("abfluss", origin="catalogue"),
            variant=None,
            facts=(physical_facts("abfluss"),),
        )
    ]

    by_datum: dict[str, list[str]] = defaultdict(list)
    for station_id in sorted(station_datums):
        datum = station_datums[station_id]
        if not isinstance(datum, str) or not datum.strip():
            raise FatalContractError(
                f"{PROVIDER_ID} station {station_id!r} requires non-blank hoehensystem for wasserstand vertical_datum"
            )
        by_datum[datum].append(station_id)

    w_identity = series_identity("wasserstand", origin="catalogue")
    for datum in sorted(by_datum):
        descriptions.append(
            SourceDescription(
                product_id="wasserstand",
                station_ids=tuple(by_datum[datum]),
                identity=w_identity,
                variant=None,
                facts=(physical_facts("wasserstand", vertical_datum=datum),),
            )
        )

    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


def classify_observation_row(row: Mapping[str, object], *, product_id: str) -> ClassifiedObservationRow:
    """Validate one NIWIS observation JSON object and classify ``-777.0`` / ``null`` sentinel slots."""
    spec = PRODUCT_SPECS.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")
    if not isinstance(row, Mapping):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} row must be a JSON object")

    raw_date = row.get("datum")
    if not isinstance(raw_date, str) or _DATE_RE.fullmatch(raw_date) is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} row has invalid datum: {raw_date!r}")
    try:
        obs_date = datetime.strptime(raw_date, "%Y-%m-%d")
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row has invalid calendar datum: {raw_date!r}"
        ) from exc

    raw_unit = row.get("einheit")
    if raw_unit != spec.source_unit:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} {product_id} row has unexpected einheit {raw_unit!r}, expected {spec.source_unit!r}"
        )

    raw_flag = row.get("flag")
    if raw_flag is not None and not isinstance(raw_flag, str):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} row has non-string flag: {raw_flag!r}")

    raw_val = row.get("messwert")
    if raw_val is None:
        return ClassifiedObservationRow(observation_date=obs_date, measured=False, value=None, flag=raw_flag)
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} row has non-numeric messwert: {raw_val!r}")
    fval = float(raw_val)
    if not math.isfinite(fval):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} {product_id} row has non-finite messwert: {raw_val!r}")
    if fval == MISSING_SENTINEL:
        return ClassifiedObservationRow(observation_date=obs_date, measured=False, value=None, flag=raw_flag)
    return ClassifiedObservationRow(observation_date=obs_date, measured=True, value=fval, flag=raw_flag)


__all__ = [
    "MISSING_SENTINEL",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "ClassifiedObservationRow",
    "ProductSpec",
    "catalogue_product_rows",
    "classify_observation_row",
    "describe_associations",
    "physical_facts",
    "series_identity",
    "source_series",
    "validate_station_id",
]
