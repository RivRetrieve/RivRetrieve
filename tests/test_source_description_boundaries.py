"""Source description boundaries do not infer facts or bypass explicit mappings."""

from __future__ import annotations

from dataclasses import replace

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import WithheldFact
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_descriptions import build_source_descriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import SeriesMapping
from tests._synthetic import (
    SyntheticCatalogueSpec,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    build_live_provider_config,
    daily_discharge_product,
    daily_stage_product,
    instantaneous_discharge_product,
)


def _daily_spec(provider_id: str = "zz_desc_bound") -> SyntheticCatalogueSpec:
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(
            daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q"),
            daily_stage_product(published_id="H"),
        ),
    )


def _daily_mappings(provider_id: str = "zz_desc_bound") -> dict[str, SeriesMapping]:
    return {
        "discharge_daily_mean": SeriesMapping(
            namespace=f"{provider_id}/Q",
            published_id="Q",
            quantity="discharge",
            source_unit="m3/s",
            normalized_unit="m3/s",
            frequency="P1D",
            statistic="mean",
            day_definition=None,
            time_zone="+00:00",
            evidence=("https://example.test/docs/daily_mean",),
            temporal_support="interval",
            label_time="00:00",
        ),
        "stage_daily_mean": SeriesMapping(
            namespace=f"{provider_id}/H",
            published_id="H",
            quantity="stage",
            source_unit="m",
            normalized_unit="m",
            frequency="P1D",
            statistic="mean",
            day_definition=None,
            time_zone="+00:00",
            evidence=("https://example.test/docs/daily_mean",),
            temporal_support="interval",
            label_time="00:00",
        ),
    }


def test_explicit_mapping_set_cannot_fall_back_to_product_table_claims(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _daily_spec()
    artifact = load_packaged_catalogue_artifact(synthetic_provider.catalogue_dir(spec), on_issue="raise")
    mappings = _daily_mappings()
    with pytest.raises(FatalContractError, match="explicit source mapping"):
        build_source_descriptions(
            artifact,
            build_live_provider_config(spec, zone="+00:00"),
            mappings={"stage_daily_mean": mappings["stage_daily_mean"]},
        )


def test_withheld_catalogue_fact_cannot_be_reinstated_by_mapping(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _daily_spec()
    artifact = load_packaged_catalogue_artifact(synthetic_provider.catalogue_dir(spec), on_issue="raise")
    evidence = artifact.acquisition_provenance
    assert evidence is not None
    withheld = WithheldFact(
        fact_group="unestablished_period", facts=("product.period_type",), reason="no_acquisition_record_established"
    )
    changed = replace(
        artifact,
        acquisition_provenance=evidence.model_copy(
            update={"header": evidence.header.model_copy(update={"withheld_facts": (withheld,)})}
        ),
    )
    with pytest.raises(FatalContractError, match="withheld"):
        build_source_descriptions(
            changed,
            build_live_provider_config(spec, zone="+00:00"),
            mappings=_daily_mappings(),
        )


def test_generic_daily_label_does_not_establish_interval_anchor(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _daily_spec()
    artifact = load_packaged_catalogue_artifact(synthetic_provider.catalogue_dir(spec), on_issue="raise")
    descriptions = build_source_descriptions(artifact, build_live_provider_config(spec, zone="+00:00"))
    for description in descriptions.descriptions:
        for facts in description.facts:
            assert facts.timestamp_anchor.value is None
            assert facts.day_definition.value is None
            assert facts.label_time == "00:00"


def test_independent_publisher_definitions_do_not_infer_from_unknown_product_cells(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _daily_spec()
    artifact = load_packaged_catalogue_artifact(synthetic_provider.catalogue_dir(spec), on_issue="raise")
    mappings = _daily_mappings()
    products = artifact.products.with_columns(
        pl.lit("unknown").alias(name) for name in ("frequency", "statistic", "period_type", "period_anchor")
    )
    descriptions = build_source_descriptions(
        replace(artifact, products=products),
        build_live_provider_config(spec, zone="+00:00"),
        mappings=mappings,
    )
    for description in descriptions.descriptions:
        facts = description.facts[0]
        assert facts == mappings[description.product_id].physical_facts()
        assert facts.frequency.value == "P1D"
        assert facts.statistic.value == "mean"
        assert facts.timestamp_anchor.value is None
        assert any("daily_mean" in ref for ref in facts.statistic.evidence)


def test_instantaneous_physical_support_projects_to_existing_product_vocabulary() -> None:
    mapping = SeriesMapping(
        namespace="zz_inst/Q",
        published_id="Q",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency=None,
        statistic="instantaneous",
        day_definition=None,
        time_zone="+00:00",
        evidence=("https://example.test/docs/instantaneous",),
        temporal_support="instantaneous",
    )
    row = product_row("zz_inst", "discharge_instantaneous", "Q", mapping.physical_facts())
    assert row["period_type"] == "instant"
    assert mapping.physical_facts().temporal_support.value == "instantaneous"


def test_generic_product_instant_maps_to_physical_instantaneous(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = SyntheticCatalogueSpec(
        provider_id="zz_inst_cat",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(instantaneous_discharge_product(source_unit="m3/s"),),
    )
    artifact = load_packaged_catalogue_artifact(synthetic_provider.catalogue_dir(spec), on_issue="raise")
    descriptions = build_source_descriptions(artifact, build_live_provider_config(spec, zone="+00:00"))
    selected = [
        description for description in descriptions.descriptions if description.product_id == "discharge_instantaneous"
    ]
    assert selected[0].facts[0].temporal_support.value == "instantaneous"
