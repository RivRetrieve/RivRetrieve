"""Disk encoding controls are authored fixtures, not publisher recordings."""

from io import BytesIO

import polars as pl
import pytest
from pydantic import ValidationError

from rivretrieve._internal.catalogues.source_series import (
    SourceDescription,
    SourceDescriptions,
    decode_source_descriptions_parquet,
    encode_source_descriptions_parquet,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceUnitCodeDefinition,
    known,
)


def descriptions() -> SourceDescriptions:
    facts = PhysicalFacts(
        facts_id="physical", quantity=known("stage", "source"), source_unit=known("m", "source"), normalized_unit="m"
    )
    return SourceDescriptions(
        provider_id="test",
        descriptions=tuple(
            SourceDescription(
                product_id="stage",
                station_id=station,
                identity=SourceIdentity(
                    namespace="source", published_id=station, origin="catalogue", evidence=("source",)
                ),
                facts=(facts,),
            )
            for station in ("one", "two")
        ),
    )


def rich_descriptions() -> SourceDescriptions:
    f1 = PhysicalFacts(
        facts_id="f1",
        quantity=known("stage", "source"),
        source_unit=known("26", "source"),
        normalized_unit="m",
        source_unit_definition=SourceUnitCodeDefinition(
            provider_id="test",
            namespace="ns",
            code="26",
            unit="m",
            evidence=("source",),
        ),
        frequency=known("P1D", "source"),
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time="00:00",
    )
    f2 = PhysicalFacts(
        facts_id="f2",
        quantity=known("stage", "source"),
        source_unit=EvidenceFact(state=EvidenceState.SOURCE_SILENT),
        temporal_support=known("instantaneous", "source"),
    )
    return SourceDescriptions(
        provider_id="test",
        descriptions=(
            SourceDescription(
                product_id="stage_st",
                station_id="one",
                series_id="explicit-1",
                native_coordinate="coord-1",
                variant="raw",
                identity=SourceIdentity(
                    namespace="ns", published_id="one", description="Main", origin="catalogue", evidence=("source",)
                ),
                facts=(f1, f2),
            ),
            SourceDescription(
                product_id="stage_sts",
                station_ids=("two", "three"),
                identity_key=("k1", None, "k2"),
                identity=SourceIdentity(namespace="ns", origin="catalogue", evidence=("source",)),
                facts=(f2,),
            ),
            SourceDescription(
                product_id="stage_pw",
                identity=SourceIdentity(namespace="ns", published_id="pw", origin="catalogue", evidence=("source",)),
                facts=(f1,),
            ),
        ),
    )


def _parquet_bytes(frame: pl.DataFrame) -> bytes:
    buf = BytesIO()
    frame.write_parquet(buf, compression="zstd", statistics=True)
    return buf.getvalue()


def test_parquet_encoding_preserves_all_source_facts_and_identity() -> None:
    expected = rich_descriptions()
    facts_bytes, series_bytes = encode_source_descriptions_parquet(expected)
    actual = decode_source_descriptions_parquet(facts_bytes, series_bytes, provider_id="test")
    assert actual == expected
    assert actual.descriptions[0].facts[0] is actual.descriptions[2].facts[0]
    assert actual.descriptions[0].facts[1] is actual.descriptions[1].facts[0]


def test_empty_source_descriptions_round_trips() -> None:
    expected = SourceDescriptions(provider_id="empty", descriptions=())
    facts_bytes, series_bytes = encode_source_descriptions_parquet(expected)
    actual = decode_source_descriptions_parquet(facts_bytes, series_bytes, provider_id="empty")
    assert actual == expected


def test_parquet_encoder_rejects_same_id_with_conflicting_physical_facts() -> None:
    value = descriptions()
    first, second = value.descriptions
    changed = second.facts[0].model_copy(update={"quantity": known("discharge", "source")})
    value = value.model_copy(update={"descriptions": (first, second.model_copy(update={"facts": (changed,)}))})
    with pytest.raises(FatalContractError, match="Conflicting physical facts"):
        encode_source_descriptions_parquet(value)


def test_parquet_decoder_rejects_invalid_references_and_schema() -> None:
    facts_bytes, series_bytes = encode_source_descriptions_parquet(descriptions())
    facts_df = pl.read_parquet(BytesIO(facts_bytes))
    series_df = pl.read_parquet(BytesIO(series_bytes))

    with pytest.raises(FatalContractError, match="duplicate key rows|Duplicate"):
        decode_source_descriptions_parquet(
            _parquet_bytes(pl.concat([facts_df, facts_df])), series_bytes, provider_id="test"
        )

    with pytest.raises(FatalContractError, match="Missing referenced"):
        decode_source_descriptions_parquet(
            facts_bytes,
            _parquet_bytes(series_df.with_columns(pl.lit(["missing"]).alias("facts_ids"))),
            provider_id="test",
        )

    with pytest.raises(FatalContractError, match="Duplicate physical-fact references"):
        decode_source_descriptions_parquet(
            facts_bytes,
            _parquet_bytes(series_df.with_columns(pl.lit(["physical", "physical"]).alias("facts_ids"))),
            provider_id="test",
        )

    with pytest.raises(FatalContractError, match="nonempty physical-fact references"):
        decode_source_descriptions_parquet(
            facts_bytes,
            _parquet_bytes(series_df.with_columns(pl.lit([], dtype=pl.List(pl.String)).alias("facts_ids"))),
            provider_id="test",
        )

    with pytest.raises(FatalContractError, match="Unreferenced physical facts"):
        decode_source_descriptions_parquet(facts_bytes, _parquet_bytes(series_df.head(0)), provider_id="test")

    with pytest.raises(FatalContractError, match="unexpected columns or schema"):
        decode_source_descriptions_parquet(
            _parquet_bytes(facts_df.with_columns(pl.lit(True).alias("extra"))),
            series_bytes,
            provider_id="test",
        )

    with pytest.raises(FatalContractError, match="provider_id"):
        decode_source_descriptions_parquet(facts_bytes, series_bytes, provider_id="other")


def test_referenced_physical_facts_remain_immutable() -> None:
    facts_bytes, series_bytes = encode_source_descriptions_parquet(descriptions())
    decoded = decode_source_descriptions_parquet(facts_bytes, series_bytes, provider_id="test")
    with pytest.raises(ValidationError, match="frozen"):
        decoded.descriptions[0].facts[0].facts_id = "changed"


def test_artifact_loader_preserves_corrupt_catalogue_error_for_invalid_references(tmp_path) -> None:
    from rivretrieve._internal.catalogues.artifact import CorruptCatalogArtifactError, load_packaged_catalogue_artifact

    facts_bytes, series_bytes = encode_source_descriptions_parquet(descriptions())
    bad_series = _parquet_bytes(
        pl.read_parquet(BytesIO(series_bytes)).with_columns(pl.lit(["missing"]).alias("facts_ids"))
    )
    (tmp_path / "provider.json").write_text('{"provider_id":"test"}')
    (tmp_path / "format.json").write_text('{"catalogue_format_version":3}')
    for name in ("series_claims", "products", "stations", "station_products"):
        (tmp_path / f"{name}.parquet").write_bytes(b"must not be interpreted")
    (tmp_path / "physical_facts.parquet").write_bytes(facts_bytes)
    (tmp_path / "source_series.parquet").write_bytes(bad_series)
    with pytest.raises(CorruptCatalogArtifactError, match="Invalid source-series descriptions"):
        load_packaged_catalogue_artifact(tmp_path)
