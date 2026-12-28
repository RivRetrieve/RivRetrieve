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
from tests._synthetic import (
    SyntheticCatalogueSpec,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    daily_discharge_product,
    daily_stage_product,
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
    (tmp_path / "format.json").write_text('{"catalogue_format_version":4}')
    for name in ("series_claims", "products", "stations", "station_products"):
        (tmp_path / f"{name}.parquet").write_bytes(b"must not be interpreted")
    (tmp_path / "physical_facts.parquet").write_bytes(facts_bytes)
    (tmp_path / "source_series.parquet").write_bytes(bad_series)
    with pytest.raises(CorruptCatalogArtifactError, match="Invalid source-series descriptions"):
        load_packaged_catalogue_artifact(tmp_path)


def test_provenance_and_scoped_catalogue_series_avoid_source_description_construction(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import shutil
    from dataclasses import replace

    import rivretrieve as rr
    import rivretrieve._internal.catalogues.source_series as ss_mod
    from rivretrieve._internal.catalogues.artifact import (
        load_packaged_catalogue_artifact,
        packaged_catalogue_artifact_from_components,
    )
    from rivretrieve._internal.catalogues.store import MemoryCatalogueStore
    from rivretrieve._internal.source_series import SeriesScope

    primary_spec = SyntheticCatalogueSpec(
        provider_id="zz_enc_primary",
        stations=(
            SyntheticStationSpec(station_id="S1", station_name="Alpha"),
            SyntheticStationSpec(station_id="S2", station_name="Beta"),
            SyntheticStationSpec(station_id="S3", station_name="Gamma"),
        ),
        products=(daily_discharge_product(source_unit="m3/s"), daily_stage_product()),
    )
    secondary_spec = SyntheticCatalogueSpec(
        provider_id="zz_enc_secondary",
        stations=(
            SyntheticStationSpec(station_id="T1", station_name="One"),
            SyntheticStationSpec(station_id="T2", station_name="Two"),
        ),
        products=(daily_discharge_product(source_unit="m3/s"), daily_stage_product()),
    )
    mounted = synthetic_provider.mount_catalogue_only(primary_spec)
    secondary_dir = synthetic_provider.catalogue_dir(secondary_spec)

    orig_cls = ss_mod.SourceDescription
    constructed = 0

    class CountingSourceDescription(orig_cls):  # type: ignore[valid-type,misc]
        def __init__(self, *args, **kwargs):
            nonlocal constructed
            constructed += 1
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(ss_mod, "SourceDescription", CountingSourceDescription)

    ev = rr.provenance("zz_enc_primary")
    assert ev.header.provider_id == "zz_enc_primary"
    assert constructed == 0

    lazy_artifact = load_packaged_catalogue_artifact(mounted.catalogue_dir, on_issue="raise")
    assert constructed == 0

    scope = SeriesScope(station_ids=("S1",))
    lazy_series, lazy_inv = ss_mod.catalogue_series(lazy_artifact, scope=scope)
    assert len(lazy_series) > 0
    assert constructed == 0

    mem_store = MemoryCatalogueStore(lazy_artifact)
    facts_df, facts_map = mem_store.read_physical_facts()
    series_df = mem_store.scan_source_series().collect()
    assert len(facts_map) == facts_df.height
    assert series_df.height == len(primary_spec.resolved_series())
    assert constructed == 0

    eager_descs = decode_source_descriptions_parquet(
        (mounted.catalogue_dir / "physical_facts.parquet").read_bytes(),
        (mounted.catalogue_dir / "source_series.parquet").read_bytes(),
        provider_id="zz_enc_primary",
    )
    eager_artifact = packaged_catalogue_artifact_from_components(
        lazy_artifact.provider_info,
        lazy_artifact.products,
        lazy_artifact.stations,
        lazy_artifact.station_products,
        acquisition_provenance=lazy_artifact.acquisition_provenance,
        source_descriptions=eager_descs,
        catalogue_claims=lazy_artifact.catalogue_claims,
        provenance_sha256=lazy_artifact.provenance_sha256,
        withheld_rows_already_applied=True,
        on_issue="raise",
    )
    eager_series, eager_inv = ss_mod.catalogue_series(eager_artifact, scope=scope)
    assert lazy_series == eager_series
    assert lazy_inv == eager_inv

    replaced = replace(lazy_artifact, products=lazy_artifact.products)
    assert replaced.products.height == lazy_artifact.products.height

    constructed = 0
    sec_copy = tmp_path / "sec_copy"
    shutil.copytree(secondary_dir, sec_copy)
    sec_lazy = load_packaged_catalogue_artifact(sec_copy, on_issue="raise")
    assert constructed == 0
    sec_descs = sec_lazy.source_descriptions
    assert sec_descs is not None
    assert constructed == len(sec_descs.descriptions)
    assert sec_lazy.source_descriptions is sec_descs
    sec_expected = decode_source_descriptions_parquet(
        (secondary_dir / "physical_facts.parquet").read_bytes(),
        (secondary_dir / "source_series.parquet").read_bytes(),
        provider_id="zz_enc_secondary",
    )
    assert sec_descs == sec_expected
    by_fid: dict[str, PhysicalFacts] = {}
    for desc in sec_descs.descriptions:
        for f in desc.facts:
            prev = by_fid.setdefault(f.facts_id, f)
            assert f is prev


def test_columnar_validation_preserves_all_contract_rejections(
    tmp_path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import json
    import shutil

    from rivretrieve._internal.catalogues.artifact import (
        CorruptCatalogArtifactError,
        load_packaged_catalogue_artifact,
        packaged_catalogue_artifact_from_components,
    )
    from rivretrieve._internal.catalogues.schemas import CATALOGUE_SERIES_CLAIMS_SCHEMA

    base_spec = SyntheticCatalogueSpec(
        provider_id="zz_col_val",
        stations=(
            SyntheticStationSpec(station_id="S1", station_name="Alpha"),
            SyntheticStationSpec(station_id="S2", station_name="Beta"),
        ),
        products=(daily_discharge_product(source_unit="m3/s"), daily_stage_product()),
    )
    src_dir = synthetic_provider.catalogue_dir(base_spec)

    broken_dir = tmp_path / "broken_ref"
    shutil.copytree(src_dir, broken_dir)
    ss_df = pl.read_parquet(broken_dir / "source_series.parquet")
    ss_df.with_columns(pl.lit(["missing_fact"]).alias("facts_ids")).write_parquet(broken_dir / "source_series.parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="Invalid source-series descriptions"):
        load_packaged_catalogue_artifact(broken_dir, on_issue="raise")

    extra_facts_dir = tmp_path / "extra_fact"
    shutil.copytree(src_dir, extra_facts_dir)
    pf_df = pl.read_parquet(extra_facts_dir / "physical_facts.parquet")
    pl.concat([pf_df, pf_df.head(1).with_columns(pl.lit("unused_fact_id").alias("facts_id"))]).write_parquet(
        extra_facts_dir / "physical_facts.parquet"
    )
    with pytest.raises(CorruptCatalogArtifactError, match="Invalid source-series descriptions"):
        load_packaged_catalogue_artifact(extra_facts_dir, on_issue="raise")

    facts_bytes, series_bytes = encode_source_descriptions_parquet(rich_descriptions())
    facts_frame = pl.read_parquet(BytesIO(facts_bytes))
    series_frame = pl.read_parquet(BytesIO(series_bytes))

    with pytest.raises(FatalContractError, match="access product"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit("").alias("product_id")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="identity key"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit([], dtype=pl.List(pl.String)).alias("identity_key")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="namespace and evidence"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit("").alias("identity_namespace")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="identity"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit([], dtype=pl.List(pl.String)).alias("identity_evidence")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="origin|Invalid"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit("invalid_origin").alias("identity_origin")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="station_ids cannot contain null"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit([None], dtype=pl.List(pl.String)).alias("station_ids")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="identity_evidence cannot contain null"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit([None], dtype=pl.List(pl.String)).alias("identity_evidence")),
            provider_id="test",
        )
    with pytest.raises(FatalContractError, match="nonempty physical-fact references"):
        decode_source_descriptions_parquet(
            facts_frame,
            series_frame.with_columns(pl.lit([None], dtype=pl.List(pl.String)).alias("facts_ids")),
            provider_id="test",
        )

    base_dir = tmp_path / "base_synth"
    shutil.copytree(src_dir, base_dir)
    info = json.loads((base_dir / "provider.json").read_text())
    dup_dir = tmp_path / "dup_desc"
    shutil.copytree(base_dir, dup_dir)
    base_ss = pl.read_parquet(dup_dir / "source_series.parquet")
    pl.concat([base_ss, base_ss.head(1)]).write_parquet(dup_dir / "source_series.parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="Duplicate catalogue source description"):
        load_packaged_catalogue_artifact(dup_dir, on_issue="raise")

    conf_dir = tmp_path / "conflict_scope"
    shutil.copytree(base_dir, conf_dir)
    first_station = pl.read_parquet(conf_dir / "stations.parquet")["station_id"][0]
    base_ss.with_columns(
        pl.lit(first_station).alias("station_id"),
        pl.lit([first_station]).alias("station_ids"),
    ).write_parquet(conf_dir / "source_series.parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="conflicting station scopes"):
        load_packaged_catalogue_artifact(conf_dir, on_issue="raise")

    dup_st_dir = tmp_path / "dup_st_ids"
    shutil.copytree(base_dir, dup_st_dir)
    base_ss.with_columns(
        pl.lit(None, dtype=pl.String).alias("station_id"),
        pl.lit([first_station, first_station]).alias("station_ids"),
    ).write_parquet(dup_st_dir / "source_series.parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="invalid catalogue station scope"):
        load_packaged_catalogue_artifact(dup_st_dir, on_issue="raise")

    sid_dir = tmp_path / "sid_no_station"
    shutil.copytree(base_dir, sid_dir)
    base_ss.with_columns(
        pl.lit(None, dtype=pl.String).alias("station_id"),
        pl.lit([], dtype=pl.List(pl.String)).alias("station_ids"),
        pl.lit("explicit-sid").alias("series_id"),
    ).write_parquet(sid_dir / "source_series.parquet")
    with pytest.raises(CorruptCatalogArtifactError, match="requires station scope"):
        load_packaged_catalogue_artifact(sid_dir, on_issue="raise")

    bad_ev_dir = tmp_path / "bad_ev"
    shutil.copytree(base_dir, bad_ev_dir)
    base_ss.with_columns(pl.lit(["catalogue:zz_col_val:nonexistent_fact"]).alias("identity_evidence")).write_parquet(
        bad_ev_dir / "source_series.parquet"
    )
    with pytest.raises(CorruptCatalogArtifactError, match="undeclared catalogue evidence"):
        load_packaged_catalogue_artifact(bad_ev_dir, on_issue="raise")

    loaded_art = load_packaged_catalogue_artifact(base_dir, on_issue="raise")
    base_claim = {
        "provider_id": "zz_col_val",
        "station_id": "S1",
        "product_id": "discharge_daily_mean",
        "namespace": "zz_col_val.claim",
        "published_id": "claim-pub-1",
        "description": "Synthetic claim",
        "native_coordinates": [{"name": "site", "value": "1"}, {"name": "site", "value": "2"}],
        "evidence": ["catalogue:zz_col_val:source.station.registry"],
    }
    bad_claims_dup = pl.DataFrame([base_claim], schema=CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema)
    with pytest.raises(CorruptCatalogArtifactError, match="nonempty and unique"):
        packaged_catalogue_artifact_from_components(
            loaded_art.provider_info,
            loaded_art.products,
            loaded_art.stations,
            loaded_art.station_products,
            acquisition_provenance=loaded_art.acquisition_provenance,
            catalogue_claims=bad_claims_dup,
            withheld_rows_already_applied=True,
        )
    bad_claims_empty = pl.DataFrame(
        [{**base_claim, "native_coordinates": [{"name": "", "value": "1"}]}],
        schema=CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema,
    )
    with pytest.raises(CorruptCatalogArtifactError, match="nonempty and unique"):
        packaged_catalogue_artifact_from_components(
            loaded_art.provider_info,
            loaded_art.products,
            loaded_art.stations,
            loaded_art.station_products,
            acquisition_provenance=loaded_art.acquisition_provenance,
            catalogue_claims=bad_claims_empty,
            withheld_rows_already_applied=True,
        )
    assert info["provider_id"] == "zz_col_val"
