"""Project established physical facts into canonical product catalogue rows."""

from __future__ import annotations

from typing import overload

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import PhysicalFacts, admission


@overload
def product_row(
    provider_id: str,
    product_id: str,
    native_id: str | None,
    facts: PhysicalFacts,
) -> dict[str, object]: ...


@overload
def product_row(
    provider_id: str,
    product_id: str,
    native_id: str | None,
    facts: None = None,
    *,
    observed_property: str,
    unit: str,
    frequency: str = "unknown",
    statistic: str = "unknown",
    period_type: str = "unknown",
    period_anchor: str = "unknown",
) -> dict[str, object]: ...


def product_row(
    provider_id: str,
    product_id: str,
    native_id: str | None,
    facts: PhysicalFacts | None = None,
    *,
    observed_property: str | None = None,
    unit: str | None = None,
    frequency: str = "unknown",
    statistic: str = "unknown",
    period_type: str = "unknown",
    period_anchor: str = "unknown",
) -> dict[str, object]:
    """Keep access coordinates separate from scientific facts and target units."""
    if facts is not None:
        if (
            observed_property is not None
            or unit is not None
            or frequency != "unknown"
            or statistic != "unknown"
            or period_type != "unknown"
            or period_anchor != "unknown"
        ):
            raise FatalContractError("Cannot combine PhysicalFacts with explicit product_row fields")
        decision = admission(facts)
        if decision.status != "supported":
            raise FatalContractError(
                f"Cannot advertise unsupported product {provider_id}/{product_id}: {decision.reason}"
            )
        quantity = facts.quantity.value
        return {
            "provider_id": provider_id,
            "product_id": product_id,
            "observed_property": "water_temperature" if quantity == "temperature" else quantity,
            "frequency": facts.frequency.value or "unknown",
            "statistic": facts.statistic.value or "unknown",
            "period_type": "instant"
            if facts.temporal_support.value == "instantaneous"
            else facts.temporal_support.value or "unknown",
            "period_anchor": facts.timestamp_anchor.value or "unknown",
            "unit": decision.target_unit,
            "native_id": native_id,
        }
    if observed_property is None or unit is None:
        raise FatalContractError("product_row requires either PhysicalFacts or explicit observed_property and unit")
    return {
        "provider_id": provider_id,
        "product_id": product_id,
        "observed_property": observed_property,
        "frequency": frequency,
        "statistic": statistic,
        "period_type": period_type,
        "period_anchor": period_anchor,
        "unit": unit,
        "native_id": native_id,
    }
