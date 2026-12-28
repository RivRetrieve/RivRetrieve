"""Public cache contract with authored mixed facts around a synthetic live parser.

The second fact segment is an engine-contract control, not claimed agency evidence.
"""

from dataclasses import replace
from datetime import datetime

import polars as pl
import polars.testing as pt

import rivretrieve as rr
from rivretrieve._internal.source_series import known
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def test_precise_refresh_preserves_same_series_sibling_fact_rows(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _add_second_segment(parsed, payload, config):
        del payload, config
        original = parsed.series[0]
        fact = original.facts[0]
        second = fact.model_copy(
            update={
                "facts_id": fact.facts_id + "/authored-instantaneous",
                "statistic": known("instantaneous", "authored engine-contract source segment"),
            }
        )
        definition = original.model_copy(update={"facts": (fact, second)})
        extra = parsed.rows.with_columns(
            pl.lit(second.facts_id).alias("facts_id"), (pl.col("value") * 2).alias("value")
        )
        return replace(
            parsed,
            series=(definition,),
            rows=pl.concat([parsed.rows, extra]),
            inventories=tuple(
                snapshot.model_copy(
                    update={"member_facts": ((definition.series_id, (fact.facts_id, second.facts_id)),)}
                )
                for snapshot in parsed.inventories
            ),
            outcomes=tuple(
                item.model_copy(
                    update={
                        "facts_ids": (fact.facts_id, second.facts_id),
                        "outcome_id": item.outcome_id + "/two-facts",
                    }
                )
                for item in parsed.outcomes
            ),
        )

    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=[
                        SyntheticObservationRow(time=datetime(2023, 1, 1), value=120.0, time_zone="unknown"),
                    ],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=transport,
        parse_hook=_add_second_segment,
    )
    broad = rr.find(provider=str(mounted.provider_id), station="S1", quantity="discharge")
    broad = rr.pick(broad, frequency="P1D")

    def fetch(selection, cache):
        return rr.fetch(selection, start="2023-01-01", end="2023-01-01", cache=cache, on_issue="ignore")

    baseline = fetch(broad, "bypass")
    assert baseline.data.height == 2
    held = fetch(broad, "reuse")
    precise = rr.pick(broad, statistic="mean")
    expected = rr.pick(baseline, statistic="mean")
    pt.assert_frame_equal(fetch(precise, "reuse").data, expected.data)
    pt.assert_frame_equal(fetch(precise, "refresh").data, expected.data)
    after = fetch(broad, "reuse")
    pt.assert_frame_equal(after.data.sort("facts_id"), held.data.sort("facts_id"))
