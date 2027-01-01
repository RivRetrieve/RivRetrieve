"""Focused source-independent tests for Germany (Berlin) Wasserportal Berlin (``de_berlin``) Step 2 catalogue."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_berlin.generate_catalogue import (
    build_catalogue,
    parse_messwerte_station_ids,
    parse_station_info_pnp,
    parse_tabelle_ow_hosted,
    station_native_table,
)
from rivretrieve._internal.providers.de_berlin.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    VERIFIED_CITATION,
    VERIFIED_LICENSE,
    VERIFIED_TERMS,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.de_berlin.plugin import PLUGIN, PROVIDER_ID
from rivretrieve._internal.providers.de_berlin.series import PRODUCT_SPECS

_SYNTHETIC_TABELLE_OW = """<html><body><table>
<tr><th>Messstellen-nummer</th><th>Messstellen-name</th><th>Betreiber</th><th>Ausprägung</th>
<th>Gewässer</th><th>Fluss-kilometer</th><th>Mess-stellen-status</th><th>Rechts-wert</th><th>Hoch-wert</th><th>Projektion</th></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=ows&amp;station=5865300">5865300</a></td><td>Am Bahndamm</td><td>Land Berlin</td><td>Wasserstand | Durchfluss</td><td>Wuhle</td><td>0.85</td><td>Inaktiv</td><td>403271</td><td>5813053</td><td>UTM 33N</td></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=owq&amp;station=141">141</a></td><td>MS Mühlendammschleuse</td><td>Land Berlin</td><td>Messstation</td><td>Spree</td><td>17.71</td><td>Inaktiv</td><td>392010</td><td>5819459</td><td>UTM 33N</td></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=wws&amp;station=582740">582740</a></td><td>Berlin-Charlottenburg OP</td><td>WSV</td><td>Wasserstand</td><td>Spree-Oder-Wasserstrasse</td><td>6.44</td><td></td><td>383846.5</td><td>5821514.25</td><td>UTM 33N</td></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=wws&amp;station=5811000">5811000</a></td><td>Bolt OP</td><td>Land Mecklenburg-Vorpommern</td><td>Wasserstand</td><td>Bolter Kanal</td><td>keine Angabe</td><td></td><td>351992</td><td>5915844</td><td>UTM 33N</td></tr>
<tr><td><a href="https://pegelportal.brandenburg.de/messstelle.php?pkz=5825500">5825500</a></td><td>Beeskow</td><td>Land Brandenburg</td><td>Wasserstand</td><td>Spree</td><td></td><td></td><td>4654348</td><td>5784437</td><td>GK4</td></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=opq&amp;station=602">602</a></td><td>Föhrer Brücke</td><td>Land Berlin</td><td>Probenahme</td><td>BSK</td><td></td><td></td><td>387733</td><td>5822262</td><td>UTM 33N</td></tr>
<tr><td><a href="station.php?anzeige=i&amp;thema=bgqs&amp;station=B334">B334</a></td><td>Alter Hof</td><td>Land Berlin</td><td>Badegewässerqualität</td><td>Havel</td><td></td><td></td><td>13.14</td><td>52.43</td><td>WGS 84</td></tr>
</table></body></html>""".encode("iso-8859-15")


def _mw_html(rows: list[tuple[str, str]]) -> bytes:
    body_rows = "\n".join(
        f'<tr><td><a href="{href}">{sid}</a></td><td>N</td><td>G</td><td>B</td><td>D</td><td>1.0</td><td>u</td></tr>'
        for sid, href in rows
    )
    return (
        "<html><body><table><tr><td>nav</td></tr></table>"
        f"<table><tr><th>id</th><th>n</th><th>g</th><th>b</th><th>d</th><th>v</th><th>u</th></tr>{body_rows}</table>"
        "</body></html>"
    ).encode("iso-8859-15")


def _info_html(pnp: str | None) -> bytes:
    pnp_row = f"<tr><th>Pegelnullpunkt (m +NHN)</th><td>{pnp}</td></tr>" if pnp is not None else ""
    return f"<html><body><table><tr><th>Nummer</th><td>x</td></tr>{pnp_row}</table></body></html>".encode("iso-8859-15")


def _synthetic_provenance(tmp_path: Path) -> object:
    import hashlib

    native_file = tmp_path / "native.parquet"
    pl.DataFrame({"station_id": ["5865300"]}).write_parquet(native_file)
    native_bytes = native_file.read_bytes()
    native_id = NativeTableIdentity(
        location_kind="retained",
        repository_path="maintenance/catalogue/de_berlin/official/native.parquet",
        revision="0" * 40,
        sha256=hashlib.sha256(native_bytes).hexdigest(),
        byte_size=len(native_bytes),
    )
    recs = (
        RecordingReference(
            recording_id="rec-tab",
            repository_path="maintenance/catalogue/de_berlin/official/access_web/t.body",
            source_url="https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all",
            retrieved_at="2026-12-31T17:17:30+00:00",
            media_type="text/html",
            sha256="a" * 64,
        ),
        RecordingReference(
            recording_id="rec-mw",
            repository_path="maintenance/catalogue/de_berlin/official/web/mw.body",
            source_url="https://wasserportal.berlin.de/messwerte.php?anzeige=tabelle&thema=ows",
            retrieved_at="2026-12-31T18:00:00+00:00",
            media_type="text/html",
            sha256="b" * 64,
        ),
        RecordingReference(
            recording_id="rec-info",
            repository_path="maintenance/catalogue/de_berlin/official/station_info/5865300_ows.body",
            source_url="https://wasserportal.berlin.de/station.php?anzeige=i&thema=ows&station=5865300",
            retrieved_at="2026-12-31T18:00:01+00:00",
            media_type="text/html",
            sha256="c" * 64,
        ),
        RecordingReference(
            recording_id="rec-pdf",
            repository_path="maintenance/catalogue/de_berlin/official/access_web/pdf.body",
            source_url="https://wasserportal.berlin.de/download/wasserportal_berlin_getting_data.pdf",
            retrieved_at="2026-12-31T17:17:32+00:00",
            media_type="application/pdf",
            sha256="d" * 64,
        ),
        RecordingReference(
            recording_id="rec-gov",
            repository_path="maintenance/catalogue/de_berlin/official/access_web/gov.body",
            source_url="https://www.govdata.de/dl-de/by-2-0",
            retrieved_at="2026-12-31T17:17:35+00:00",
            media_type="text/html",
            sha256="e" * 64,
        ),
        RecordingReference(
            recording_id="rec-ckan",
            repository_path="maintenance/catalogue/de_berlin/official/access_web/ckan.body",
            source_url="https://datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin",
            retrieved_at="2026-12-31T17:17:34+00:00",
            media_type="application/json",
            sha256="f" * 64,
        ),
    )
    acqs = (
        AcquisitionRecord(
            acquisition_id="de-berlin-access-2026-12-31",
            method="http_request",
            instant_type="retrieval_interval",
            description="Synthetic Step 1 Wasserportal Berlin access capture.",
            requested_from=(recs[0].source_url, recs[3].source_url),
            retrieved_at_start=datetime(2026, 12, 31, 17, 17, 30, tzinfo=UTC),
            retrieved_at_end=datetime(2026, 12, 31, 17, 17, 32, tzinfo=UTC),
            recording_ids=("rec-tab", "rec-pdf"),
        ),
        AcquisitionRecord(
            acquisition_id="de-berlin-license-2026-12-31",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic GovData dl-de/by-2-0 licence capture.",
            requested_from=(recs[4].source_url,),
            retrieved_at_start=datetime(2026, 12, 31, 17, 17, 35, tzinfo=UTC),
            recording_ids=("rec-gov",),
        ),
        AcquisitionRecord(
            acquisition_id="de-berlin-citation-2026-12-31",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic Berlin Open Data CKAN package_show capture.",
            requested_from=(recs[5].source_url,),
            retrieved_at_start=datetime(2026, 12, 31, 17, 17, 34, tzinfo=UTC),
            recording_ids=("rec-ckan",),
        ),
        AcquisitionRecord(
            acquisition_id="de-berlin-catalogue-2026-12-31",
            method="http_request",
            instant_type="retrieval_interval",
            description="Synthetic Step 2 Wasserportal Berlin messwerte and station info capture.",
            requested_from=(recs[1].source_url, recs[2].source_url),
            retrieved_at_start=datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC),
            retrieved_at_end=datetime(2026, 12, 31, 18, 0, 1, tzinfo=UTC),
            recording_ids=("rec-mw", "rec-info"),
        ),
    )
    bindings = (
        FactBinding(
            fact_group="access",
            facts=(
                "source.station.tabelle_ow",
                "source.product.wasserportal_routes",
                "source.product.series_meaning_witnesses",
            ),
            source_id="de_berlin",
            acquisition_id="de-berlin-access-2026-12-31",
        ),
        FactBinding(
            fact_group="license",
            facts=("source.provider.license_dl_de_by",),
            source_id="de_berlin",
            acquisition_id="de-berlin-license-2026-12-31",
        ),
        FactBinding(
            fact_group="citation",
            facts=("source.provider.citation_ckan",),
            source_id="de_berlin",
            acquisition_id="de-berlin-citation-2026-12-31",
        ),
        FactBinding(
            fact_group="catalogue",
            facts=(
                "source.station.station_info",
                "source.station.pegelnullpunkt_nhn",
                "source.station_product.messwerte_membership",
            ),
            source_id="de_berlin",
            acquisition_id="de-berlin-catalogue-2026-12-31",
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            verification_status="verified_public_recording",
            fact="source.provider.license_dl_de_by",
            exact_text=VERIFIED_LICENSE,
            recording_id="rec-gov",
        ),
        SourceStatement(
            kind="terms",
            verification_status="verified_public_recording",
            fact="source.provider.license_dl_de_by",
            exact_text=VERIFIED_TERMS,
            recording_id="rec-gov",
        ),
        SourceStatement(
            kind="citation",
            verification_status="verified_public_recording",
            fact="source.provider.citation_ckan",
            exact_text=VERIFIED_CITATION,
            recording_id="rec-ckan",
        ),
    )
    return build_acquisition_provenance(
        native_table=native_id,
        recordings=recs,
        acquisitions=acqs,
        source_bindings=bindings,
        statements=statements,
    )


def test_parse_tabelle_ow_filters_external_opq_and_bgqs() -> None:
    hosted = parse_tabelle_ow_hosted(_SYNTHETIC_TABELLE_OW)
    assert set(hosted) == {"5865300", "141", "582740", "5811000"}
    assert hosted["582740"]["rechtswert"] == pytest.approx(383846.5)
    assert hosted["5811000"]["Flusskilometer"] is None
    assert hosted["5811000"]["Messstellenstatus"] is None
    assert hosted["141"]["Messstellenname"] == "MS Mühlendammschleuse"


def test_parse_messwerte_and_station_info_pnp() -> None:
    mw = _mw_html([("5865300", "station.php?thema=ows&station=5865300"), ("ext", "https://example.org/x")])
    assert parse_messwerte_station_ids(mw, context="ows") == {"5865300"}
    assert parse_station_info_pnp(_info_html("31.41"), station_id="5865300") == pytest.approx(31.41)
    assert parse_station_info_pnp(_info_html(None), station_id="141") is None


def test_station_native_table_rejects_missing_pnp_on_stage_station() -> None:
    with pytest.raises(FatalContractError, match="missing Pegelnullpunkt"):
        station_native_table(
            tabelle_ow_bytes=_SYNTHETIC_TABELLE_OW,
            messwerte_ows_bytes=_mw_html(
                [
                    ("5865300", "station.php?thema=ows&station=5865300"),
                    ("582740", "station.php?thema=wws&station=582740"),
                ]
            ),
            messwerte_odf_bytes=_mw_html(
                [
                    ("5865300", "station.php?thema=odf&station=5865300"),
                    ("5811000", "station.php?thema=wdf&station=5811000"),
                ]
            ),
            messwerte_owt_bytes=_mw_html(
                [("5865300", "station.php?thema=owt&station=5865300"), ("141", "station.php?thema=owt&station=141")]
            ),
            station_info_by_id={
                "5865300": _info_html(None),
                "141": _info_html(None),
                "582740": _info_html("27.99"),
                "5811000": _info_html("60.00"),
            },
            retrieved_at=RetrievedAt(datetime(2026, 12, 31, 18, 0, tzinfo=UTC)),
        )


def test_build_catalogue_reprojects_utm33_and_assigns_datum_strictly_to_stage_gauges(tmp_path: Path) -> None:
    native = station_native_table(
        tabelle_ow_bytes=_SYNTHETIC_TABELLE_OW,
        messwerte_ows_bytes=_mw_html(
            [("5865300", "station.php?thema=ows&station=5865300"), ("582740", "station.php?thema=wws&station=582740")]
        ),
        messwerte_odf_bytes=_mw_html(
            [("5865300", "station.php?thema=odf&station=5865300"), ("5811000", "station.php?thema=wdf&station=5811000")]
        ),
        messwerte_owt_bytes=_mw_html(
            [("5865300", "station.php?thema=owt&station=5865300"), ("141", "station.php?thema=owt&station=141")]
        ),
        station_info_by_id={
            "5865300": _info_html("31.41"),
            "141": _info_html(None),
            "582740": _info_html("27.99"),
            "5811000": _info_html("60.00"),
        },
        retrieved_at=RetrievedAt(datetime(2026, 12, 31, 18, 0, tzinfo=UTC)),
    )
    # 5811000 gets stage membership from tabelle_ow thema=wws even when absent from messwerte_ows Table 1
    row_mv = native.data.filter(pl.col("station_id") == "5811000").to_dicts()[0]
    assert row_mv["has_stage"] is True
    assert row_mv["has_discharge"] is True
    assert row_mv["pegelnullpunkt_datum"] == "NHN"
    # owq station 141 has null Pegelnullpunkt and null datum (never spurious NHN)
    row_owq = native.data.filter(pl.col("station_id") == "141").to_dicts()[0]
    assert row_owq["Pegelnullpunkt (m +NHN)"] is None
    assert row_owq["pegelnullpunkt_datum"] is None

    provenance = _synthetic_provenance(tmp_path)
    built = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 31),
        provenance=provenance,  # type: ignore[arg-type]
    )
    assert built.stations.height == 4
    assert built.stations["crs"].unique().to_list() == ["EPSG:4326"]
    assert built.products.height == 15
    # 3 stage stations * 3 + 2 discharge * 5 + 2 water_temp * 7 = 9 + 10 + 14 = 33
    assert built.station_products.height == 33
    assert built.station_products["availability"].unique().to_list() == ["unknown"]
    assert built.provider_info["catalogue_version"] == "2026-12-31"
    assert built.provider_info["license"] == VERIFIED_LICENSE
    assert built.provider_info["citation"] == VERIFIED_CITATION
    assert PLUGIN.provider_id == str(PROVIDER_ID)
    assert len(PRODUCT_SPECS) == 15
    assert len(STATION_METADATA_FIELDS) == 7
