"""Unit tests for Bavaria LfU GKD Bayern (``de_bayern``) catalogue builder, metadata, and declaration."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputUse,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bayern import declaration as de_decl
from rivretrieve._internal.providers.de_bayern import generate_catalogue as de_gen
from rivretrieve._internal.providers.de_bayern import origins as de_origins


def _map_html(pointers: list[dict[str, object]]) -> bytes:
    payload = json.dumps({"pointer": pointers})
    return f"<html><head></head><body><script>LfUMap.init({payload});</script></body></html>".encode()


def _stammdaten_html(station_id: str, name: str, rows: list[tuple[str, str]]) -> bytes:
    trs = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
    return (
        f'<html><body><table class="no-dt"><thead><tr><th colspan="2">Stammdaten {name}</th></tr></thead>'
        f"<tbody><tr><td>Messstellen-Nr.</td><td>{station_id}</td></tr>{trs}</tbody></table></body></html>"
    ).encode()


def _download_html(*, enabled: bool, start_dmy: str = "01.11.1980", end_dmy: str = "04.12.2026") -> bytes:
    if not enabled:
        return "<html><body><p>Für diese Station ist kein Daten-Download möglich</p></body></html>".encode()
    return (
        f"<html><body><p>Datenbestand vom {start_dmy} bis zum {end_dmy}</p>"
        '<button id="btn_dl">Direkter Download</button></body></html>'
    ).encode()


def test_de_bayern_catalogue_filters_dl2_vs_and_preserves_slugs_and_metadata(tmp_path: Path) -> None:
    q_html = _map_html(
        [
            {
                "p": "11944004",
                "n": "Achsheim",
                "g": "Schmutter",
                "lat": "48.4922",
                "lon": "10.8274",
                "dl": "2",
                "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/messwerte",
            },
            {
                "p": "16005703",
                "n": "München (virtuell)",
                "g": "Isar mit Stadtbächen",
                "lat": "48.1370",
                "lon": "11.5820",
                "dl": "2",
                "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/muenchen-virtuell-16005703/messwerte",
            },
            {
                "p": "11402770",
                "n": "Aitrach KW",
                "g": "Iller",
                "lat": "47.9200",
                "lon": "10.1000",
                "dl": "0",
                "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/iller_lech/aitrach-kw-11402770/messwerte",
            },
        ]
    )
    w_html = _map_html(
        [
            {
                "p": "11944004",
                "n": "Achsheim",
                "g": "Schmutter",
                "lat": "48.4922",
                "lon": "10.8274",
                "dl": "2",
                "v": "W",
                "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/kelheim/achsheim-11944004/messwerte",
            },
            {
                "p": "10091008",
                "n": "Passau",
                "g": "Donau",
                "lat": "48.5748",
                "lon": "13.4610",
                "dl": "2",
                "v": "W",
                "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/passau/passau-10091008/messwerte",
            },
            # Defensive guard: even if dl=='2', v=='S' is excluded!
            {
                "p": "11606353",
                "n": "Balzhausen HRB Becken",
                "g": "Hasel",
                "lat": "48.2400",
                "lon": "10.4900",
                "dl": "2",
                "v": "S",
                "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/kelheim/balzhausen-hrb-becken-11606353/messwerte",
            },
        ]
    )
    wt_html = _map_html(
        [
            {
                "p": "10091008",
                "n": "Passau-Donau",
                "g": "Donau",
                "lat": "48.5750",
                "lon": "13.4611",
                "dl": None,
                "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/messwerte",
            },
            {
                "p": "24088001",
                "n": "Frankfurt Osthafen",
                "g": "Main",
                "lat": "50.1057",
                "lon": "8.7150",
                "dl": None,
                "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/bayern/frankfurt-osthafen-24088001/messwerte",
            },
            {
                "p": "99990001",
                "n": "Disabled WT",
                "g": "Testfluss",
                "lat": "48.0000",
                "lon": "11.0000",
                "dl": None,
                "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/kelheim/disabled-wt-99990001/messwerte",
            },
        ]
    )

    stammdaten_by_id = {
        "11944004": (
            "w",
            _stammdaten_html(
                "11944004",
                "Achsheim",
                [
                    ("Betreiber", "Wasserwirtschaftsamt Donauwörth"),
                    ("Gewässer", "Schmutter"),
                    ("Einzugsgebiet", "359,10 km2"),
                    ("Pegelnullpunktshöhe", "437,85 m NHN (DHHN2016)"),
                ],
            ),
        ),
        "10091008": (
            "w",
            _stammdaten_html(
                "10091008",
                "Passau",
                [
                    ("Betreiber", "Wasserstraßen- und Schifffahrtsamt Donau MDK"),
                    ("Gewässer", "Donau"),
                    ("Einzugsgebiet", "49.737,90 km2"),
                    ("Pegelnullpunktshöhe", "286,44 m NN (DHHN12)"),
                ],
            ),
        ),
        "16005703": (
            "q",
            _stammdaten_html(
                "16005703",
                "München (virtuell)",
                [
                    ("Betreiber", "Wasserwirtschaftsamt München"),
                    ("Gewässer", "Isar mit Stadtbächen"),
                    ("Einzugsgebiet", "2865,00 km2"),
                    ("Pegelnullpunktshöhe", "--"),
                ],
            ),
        ),
        "24088001": (
            "wt",
            _stammdaten_html(
                "24088001",
                "Frankfurt Osthafen",
                [
                    ("Betreiber", "HLNUG"),
                    ("Gewässer", "Main"),
                    ("Geländehöhe", "95,00 m ü. NN"),
                ],
            ),
        ),
    }
    wt_downloads = {
        "10091008": _download_html(enabled=True, start_dmy="01.11.1980", end_dmy="04.12.2026"),
        "24088001": _download_html(enabled=True, start_dmy="01.01.2000", end_dmy="04.12.2026"),
        "99990001": _download_html(enabled=False),
    }

    retrieved_at = RetrievedAt(datetime(2026, 12, 4, 10, 0, tzinfo=UTC))
    native, associations = de_gen.build_native_and_associations(
        abfluss_map_html=q_html,
        wasserstand_map_html=w_html,
        wassertemperatur_map_html=wt_html,
        wt_download_pages=wt_downloads,
        stammdaten_pages=stammdaten_by_id,
        retrieved_at=retrieved_at,
    )

    # Admitted stations: 10091008, 11944004, 16005703, 24088001 (excludes dl!='2' 11402770, v=='S' 11606353, disabled WT 99990001)
    assert native.data["station_id"].to_list() == ["10091008", "11944004", "16005703", "24088001"]

    rec = RecordingReference(
        recording_id="de-bayern-test-map",
        repository_path="maintenance/catalogue/de_bayern/official/web/fluesse-map-abfluss.body",
        source_url="https://www.gkd.bayern.de/de/fluesse/abfluss",
        retrieved_at=datetime(2026, 12, 4, 10, 0, tzinfo=UTC),
        media_type="text/html; charset=UTF-8",
        sha256=sha256(q_html).hexdigest(),
    )
    all_source_facts = tuple(
        sorted(
            {
                *(f for grp in de_origins._CATALOGUE_SOURCE_FACTS.values() for f in grp),
                "source.provider.license",
                "source.provider.citation",
            }
        )
    )
    prov = de_origins.build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_bayern/official/native.parquet",
            revision="a" * 40,
            sha256="b" * 64,
            byte_size=1024,
        ),
        (rec,),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="acq-1",
                method="http_request",
                instant_type="retrieval",
                description="Captured GKD Bayern river index and station pages",
                requested_from=("https://www.gkd.bayern.de/de/fluesse/abfluss",),
                retrieved_at_start=datetime(2026, 12, 4, 10, 0, tzinfo=UTC),
                recording_ids=("de-bayern-test-map",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="source_de_bayern",
                source_id="de_bayern",
                acquisition_id="acq-1",
                facts=all_source_facts,
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text=de_origins.VERIFIED_LICENSE,
                recording_id="de-bayern-test-map",
                fact="source.provider.license",
            ),
            SourceStatement(
                kind="citation",
                exact_text=de_origins.VERIFIED_CITATION,
                recording_id="de-bayern-test-map",
                fact="source.provider.citation",
            ),
        ),
    )

    cat = de_gen.build_catalogue(
        native,
        de_origins.STATION_CATALOGUE_ORIGINS,
        associations=associations,
        checked_on=date(2026, 12, 4),
        provenance=prov,
    )
    assert cat.stations.height == 4
    assert cat.products.height == 12

    # Check metadata states: 16005703 '--' PNP -> source_null, while WT-only 24088001 -> no_metadata (Geländehöhe NOT mapped!)
    assert cat.station_metadata is not None
    elev_rows = {
        r["station_id"]: (r["state"], r["source_value"], r["source_datum"])
        for r in cat.station_metadata.filter(pl.col("attribute_role") == "elevation").iter_rows(named=True)
    }
    assert elev_rows["11944004"] == ("value", "437.85", "m NHN (DHHN2016)")
    assert elev_rows["10091008"] == ("value", "286.44", "m NN (DHHN12)")
    assert elev_rows["16005703"] == ("source_null", None, None)
    assert elev_rows["24088001"] == ("no_metadata", None, None)

    out_dir = tmp_path / "cat_out"
    code_ref = CodeReference(
        repository="https://github.com/RivRetrieve/RivRetrieve",
        revision="c" * 40,
        repository_path="src/rivretrieve/_internal/providers/de_bayern/generate_catalogue.py",
        symbol="write_catalogue",
    )
    decls = tuple(
        CodeReference(
            repository=(
                "https://github.com/RivRetrieve/verification-evidence"
                if sym is None
                else "https://github.com/RivRetrieve/RivRetrieve"
            ),
            revision="d" * 40 if sym is None else "c" * 40,
            repository_path=path,
            symbol=sym,
        )
        for path, sym in de_origins.CATALOGUE_BUILD_DECLARATIONS
    )
    native_member = ArchiveMemberReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision="a" * 40,
        collection_id="de_bayern-catalogue-native-2026-12-04-v1",
        manifest_sha256="f" * 64,
        artifact_id="native-parquet",
        sha256="b" * 64,
        byte_size=1024,
        role="derived_input",
    )
    archive_member = ArchiveMemberReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision="d" * 40,
        collection_id="de_bayern-access-2026-12-04-v1",
        manifest_sha256="e" * 64,
        artifact_id="fluesse-map-abfluss",
        sha256=sha256(q_html).hexdigest(),
        byte_size=len(q_html),
        role="publisher_original",
    )
    de_gen.write_catalogue(
        cat,
        out_dir,
        build_inputs=CatalogueBuildInputs(
            build=code_ref,
            declarations=decls,
            inputs=(
                RetainedInputUse(
                    reference=native_member,
                    usage="native_table",
                    facts=("source.station.lfumap_abfluss",),
                ),
                RetainedInputUse(
                    reference=archive_member,
                    usage="original",
                    facts=all_source_facts,
                ),
            ),
        ),
        native_table=native,
        metadata_fields=de_origins.STATION_METADATA_FIELDS,
    )
    assert (out_dir / "station_codes.json").is_file()
    loaded_codes = de_decl._load_station_codes(out_dir)
    assert loaded_codes["10091008"].wasserstand_slug == "passau/passau-10091008"
    assert loaded_codes["10091008"].wassertemperatur_slug == "passau/passau-donau-10091008"
    assert loaded_codes["16005703"].is_virtual_gauge is True

    # Tampering with station_codes.json fails SHA-256 verification against croissant.json
    (out_dir / "station_codes.json").write_text("{}\n", encoding="utf-8")
    de_decl._load_station_codes.cache_clear()
    with pytest.raises(FatalContractError, match="checksum mismatch"):
        de_decl._load_station_codes(out_dir)


def test_de_bayern_declaration_is_lazy() -> None:
    for mod in (
        "rivretrieve._internal.providers.de_bayern.config",
        "rivretrieve._internal.providers.de_bayern.fetch",
        "rivretrieve._internal.providers.de_bayern.parse",
    ):
        sys.modules.pop(mod, None)
    sys.modules.pop("rivretrieve._internal.providers.de_bayern.declaration", None)

    import importlib

    decl_mod = importlib.import_module("rivretrieve._internal.providers.de_bayern.declaration")
    assert decl_mod.declaration is not None
    assert "rivretrieve._internal.providers.de_bayern.fetch" not in sys.modules
    assert "rivretrieve._internal.providers.de_bayern.parse" not in sys.modules
    assert "rivretrieve._internal.providers.de_bayern.config" not in sys.modules
