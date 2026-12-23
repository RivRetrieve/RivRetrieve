from __future__ import annotations

import pytest

from tests._catalogue import catalogue_reader


def test_fi_syke_station_coordinates_in_finland_range() -> None:
    result = catalogue_reader("fi_syke").read_stations()
    assert result.data["latitude"].null_count() == 0
    assert result.data["longitude"].null_count() == 0
    assert result.data["crs"].drop_nulls().unique().to_list() == ["EPSG:4258"]
    lats = result.data["latitude"].to_list()
    lons = result.data["longitude"].to_list()
    assert all(59.5 <= lat <= 70.2 for lat in lats), "All latitudes should be in Finland's range"
    assert all(19.0 <= lon <= 31.6 for lon in lons), "All longitudes should be in Finland's range"


def test_fi_syke_products_cover_the_three_admitted_quantities() -> None:
    result = catalogue_reader("fi_syke").read_products()
    assert sorted(result.data["product_id"].to_list()) == [
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    ]
    assert dict(zip(result.data["product_id"].to_list(), result.data["frequency"].to_list(), strict=True)) == {
        "discharge_reported": "P1D",
        "stage_reported": "P1D",
        "water_temperature_reported": "unknown",
    }


def test_fi_syke_each_station_is_witnessed_for_exactly_one_product() -> None:
    """station_id is Paikka_Id, SYKE's own quantity-specific observation point --
    confirmed via SYKE's public WFS (one feature per Paikka_Id, split per
    quantity) and independently via CAMELS-Finland. A gauge with both discharge
    and stage is two Paikka_Id stations, not one with two available products --
    Nro (SYKE's site code) is not a stable per-installation identity (checked
    live: the same Nro can name a site discontinued decades ago and an
    unrelated, currently active site tens of kilometres away)."""
    result = catalogue_reader("fi_syke").read_station_products()
    available = result.data.filter(result.data["availability"] == "available")
    counts = available.group_by("station_id").len()
    assert counts["len"].to_list() == [1] * counts.height
    assert available.height == catalogue_reader("fi_syke").read_stations().data.height


def test_fi_syke_stage_vertical_reference_is_above_sea_level() -> None:
    """Vedenkorkeus publishes an absolute water-surface elevation, not a small
    gauge-relative reading: active stage stations range -223 to 24,469 cm,
    matching Finland's coast-to-Lapland relief, independently corroborated by
    VedenkTasoTieto's per-site national-datum corrections (see
    research/fi-syke-series-identity.md, verification-evidence)."""
    descriptions = catalogue_reader("fi_syke").artifact.source_descriptions.descriptions
    by_product = {description.product_id: description.facts[0] for description in descriptions}
    assert by_product["stage_reported"].vertical_reference.value == "above_sea_level"
    assert by_product["discharge_reported"].vertical_reference.state == "not_established"
    assert by_product["water_temperature_reported"].vertical_reference.state == "not_established"


def test_fi_syke_catalogue_descriptions_admit_all_three_quantities() -> None:
    from rivretrieve._internal.catalogues.source_descriptions import content_identified_descriptions
    from rivretrieve._internal.providers.fi_syke.generate_catalogue import describe_catalogue
    from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission

    artifact = catalogue_reader("fi_syke").artifact
    assert artifact.source_descriptions is not None
    assert content_identified_descriptions(describe_catalogue(artifact)) == artifact.source_descriptions
    by_product = {d.product_id: d.facts[0] for d in artifact.source_descriptions.descriptions}
    assert {k: f.quantity.value for k, f in by_product.items()} == {
        "discharge_reported": "discharge",
        "stage_reported": "stage",
        "water_temperature_reported": "temperature",
    }
    assert {k: admission(f).target_unit for k, f in by_product.items()} == {
        "discharge_reported": "m3/s",
        "stage_reported": "m",
        "water_temperature_reported": "degC",
    }
    temp_facts = by_product["water_temperature_reported"]
    assert temp_facts.frequency.state is EvidenceState.SOURCE_SILENT
    assert temp_facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert temp_facts.label_time is None
    for product in ("discharge_reported", "stage_reported"):
        assert by_product[product].frequency.value == "P1D"
        assert by_product[product].clipping_axis is ClippingAxis.CALENDAR_DATE
        assert by_product[product].label_time == "00:00:00"


def test_ertm_to_etrs89_reuses_cached_pyproj_transformer(monkeypatch: pytest.MonkeyPatch) -> None:
    import pyproj

    from rivretrieve._internal.providers.fi_syke import generate_catalogue

    calls = 0
    real_from_crs = pyproj.Transformer.from_crs

    def counting_from_crs(*args: object, **kwargs: object) -> pyproj.Transformer:
        nonlocal calls
        calls += 1
        return real_from_crs(*args, **kwargs)

    monkeypatch.setattr(pyproj.Transformer, "from_crs", counting_from_crs)
    if hasattr(generate_catalogue, "_ertm_to_etrs89_transformer"):
        generate_catalogue._ertm_to_etrs89_transformer.cache_clear()

    first = generate_catalogue._ertm_to_etrs89(385000, 6672000)
    second = generate_catalogue._ertm_to_etrs89(400000, 6700000)
    assert first != second
    assert calls == 1


def test_read_catalogue_sources_uses_selection_native_revision_and_tolerates_pyproj_drift(tmp_path) -> None:
    import hashlib
    import json
    from datetime import UTC, datetime

    import polars as pl

    from rivretrieve._internal.acquisition_provenance import (
        AuthoredDeclarationInput,
        CodeReference,
        RetainedInputReceipt,
        RetainedInputReference,
    )
    from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, write_native_table
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.fi_syke.generate_catalogue import (
        read_catalogue_sources,
        station_native_table,
    )

    evidence_root = tmp_path / "evidence"
    web_dir = evidence_root / "maintenance/catalogue/fi_syke/official/web"
    web_dir.mkdir(parents=True)

    paikka_row = {
        "Paikka_Id": 894,
        "Suure_Id": 1,
        "Nro": "1401100",
        "Nimi": "Test Station",
        "KuntaNimi": "Helsinki",
        "VesalNimi": "Vantaanjoki",
        "PaaVesalNimi": "Vantaanjoki",
        "JarviNimi": None,
        "JarviNro": None,
        "Tila_Id": 1,
        "KoordErTmIta": 385000,
        "KoordErTmPohj": 6672000,
        "KoordYkIta": 3385000,
        "KoordYkPohj": 6675000,
        "KoordLat": "6010",
        "KoordLong": "2455",
    }
    license_text = "Syke CC-BY-4.0 license"
    citation_text = "Source: Syke"
    bodies: dict[str, bytes] = {
        "paikka-page-01": json.dumps({"value": [paikka_row]}).encode("utf-8"),
        **{f"paikka-page-{index:02d}": json.dumps({"value": []}).encode("utf-8") for index in range(2, 7)},
        "syke-terms": f"{license_text}\n{citation_text}".encode(),
    }
    retrieved_at = RetrievedAt(datetime(2026, 11, 7, 11, 54, 2, tzinfo=UTC))
    base_native, _ = station_native_table([paikka_row], retrieved_at=retrieved_at)
    native_rel = "maintenance/catalogue/fi_syke/official/native.parquet"
    selection_rel = "maintenance/catalogue/fi_syke/official/catalogue.json"
    pinned_revision = "2" * 40

    captures: list[dict[str, object]] = []
    recording_ids: list[str] = []
    for kind, raw in bodies.items():
        rel = f"maintenance/catalogue/fi_syke/official/web/{kind}.body"
        (evidence_root / rel).write_bytes(raw)
        rec_id = f"rec-{kind}"
        recording_ids.append(rec_id)
        captures.append(
            {
                "kind": kind,
                "body": rel,
                "recording": {
                    "recording_id": rec_id,
                    "repository_path": rel,
                    "source_url": f"https://rajapinnat.ymparisto.fi/{kind}",
                    "retrieved_at": "2026-11-07T11:54:02+00:00",
                    "media_type": "text/plain; charset=utf-8" if kind == "syke-terms" else "application/json",
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
            }
        )

    def _build_receipt(
        native_table: NativeTable,
        *,
        native_revision_value: object = pinned_revision,
        include_key: bool = True,
        archive_rev: str = "a" * 40,
    ) -> RetainedInputReceipt:
        write_native_table(native_table, evidence_root / native_rel)
        native_bytes = (evidence_root / native_rel).read_bytes()
        selection: dict[str, object] = {
            "checked_on": "2026-11-07",
            "native_table": native_rel,
            "captures": captures,
            "publication_acquisitions": [
                {
                    "acquisition_id": "paikka_site_list",
                    "method": "http_request",
                    "instant_type": "retrieval",
                    "description": "Synthetic Syke Paikka pages",
                    "requested_from": ["https://rajapinnat.ymparisto.fi/paikka-page-01"],
                    "retrieved_at_start": "2026-11-07T11:54:02+00:00",
                    "recording_ids": [rec_id for rec_id in recording_ids if rec_id != "rec-syke-terms"],
                },
                {
                    "acquisition_id": "syke_terms_page",
                    "method": "http_request",
                    "instant_type": "retrieval",
                    "description": "Synthetic Syke terms page",
                    "requested_from": ["https://rajapinnat.ymparisto.fi/syke-terms"],
                    "retrieved_at_start": "2026-11-07T11:54:02+00:00",
                    "recording_ids": ["rec-syke-terms"],
                },
            ],
            "source_bindings": [
                {
                    "fact_group": "station_and_product_facts",
                    "facts": [
                        "source.station.paikka_site_list",
                        "source.station.ertm_coordinates",
                        "source.product.suure_catalogue",
                        "source.product.taulukuvaus_description",
                        "source.station_product.paikka_suure_witnessed",
                    ],
                    "source_id": "fi_syke",
                    "acquisition_id": "paikka_site_list",
                },
                {
                    "fact_group": "terms_facts",
                    "facts": [
                        "source.provider.license",
                        "source.provider.citation",
                    ],
                    "source_id": "fi_syke",
                    "acquisition_id": "syke_terms_page",
                },
            ],
            "statements": [
                {
                    "kind": "license",
                    "exact_text": license_text,
                    "recording_id": "rec-syke-terms",
                    "fact": "source.provider.license",
                },
                {
                    "kind": "citation",
                    "exact_text": citation_text,
                    "recording_id": "rec-syke-terms",
                    "fact": "source.provider.citation",
                },
            ],
        }
        if include_key:
            selection["native_revision"] = native_revision_value
        sel_bytes = json.dumps(selection).encode("utf-8")
        (evidence_root / selection_rel).write_bytes(sel_bytes)

        members = [(native_rel, native_bytes, "derived_input", "native")]
        for kind, raw in bodies.items():
            members.append((f"maintenance/catalogue/fi_syke/official/web/{kind}.body", raw, "publisher_original", kind))
        return RetainedInputReceipt(
            schema_version=3,
            archive_code_revision=archive_rev,
            code_revision="c" * 40,
            declaration_revision=archive_rev,
            inputs=tuple(
                RetainedInputReference(
                    consumer_path=rel,
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision=archive_rev,
                    collection_id="fi_syke-test-collection",
                    manifest_sha256="d" * 64,
                    artifact_id=art_id,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    byte_size=len(raw),
                    role=role,
                )
                for rel, raw, role, art_id in members
            ),
            declaration_inputs=(
                AuthoredDeclarationInput(
                    consumer_path=selection_rel,
                    declaration=CodeReference(
                        repository="https://github.com/RivRetrieve/verification-evidence",
                        revision=archive_rev,
                        repository_path=selection_rel,
                        symbol=None,
                    ),
                    sha256=hashlib.sha256(sel_bytes).hexdigest(),
                    byte_size=len(sel_bytes),
                ),
            ),
        )

    sources_a = read_catalogue_sources(evidence_root, input_receipt=_build_receipt(base_native, archive_rev="a" * 40))
    sources_b = read_catalogue_sources(evidence_root, input_receipt=_build_receipt(base_native, archive_rev="b" * 40))
    assert sources_a.provenance.native_table is not None
    assert sources_b.provenance.native_table is not None
    assert sources_a.provenance.native_table.revision == pinned_revision
    assert sources_b.provenance.native_table.revision == pinned_revision

    with pytest.raises(FatalContractError, match="native_revision"):
        read_catalogue_sources(evidence_root, input_receipt=_build_receipt(base_native, include_key=False))
    for bad_revision in (None, 42, "short", "A" * 40, "z" * 40):
        with pytest.raises(FatalContractError, match="native_revision"):
            read_catalogue_sources(
                evidence_root, input_receipt=_build_receipt(base_native, native_revision_value=bad_revision)
            )

    drifted_within = NativeTable(
        base_native.data.with_columns(
            (pl.col("latitude_etrs89") + 5e-13).alias("latitude_etrs89"),
            (pl.col("longitude_etrs89") - 5e-13).alias("longitude_etrs89"),
        )
    )
    sources_drifted = read_catalogue_sources(evidence_root, input_receipt=_build_receipt(drifted_within))
    assert sources_drifted.native_table.data.equals(drifted_within.data)

    drifted_beyond = NativeTable(
        base_native.data.with_columns((pl.col("latitude_etrs89") + 2e-12).alias("latitude_etrs89"))
    )
    with pytest.raises(FatalContractError, match="recomputed native table differs"):
        read_catalogue_sources(evidence_root, input_receipt=_build_receipt(drifted_beyond))

    null_coord = NativeTable(base_native.data.with_columns(pl.lit(None, dtype=pl.Float64).alias("latitude_etrs89")))
    with pytest.raises(FatalContractError, match="recomputed native table differs"):
        read_catalogue_sources(evidence_root, input_receipt=_build_receipt(null_coord))

    altered_non_coord = NativeTable(base_native.data.with_columns(pl.lit("Other Name").alias("Nimi")))
    with pytest.raises(FatalContractError, match="recomputed native table differs"):
        read_catalogue_sources(evidence_root, input_receipt=_build_receipt(altered_non_coord))
