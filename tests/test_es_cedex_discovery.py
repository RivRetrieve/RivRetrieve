"""Offline unit tests for Spain MITECO & CEDEX (``es_cedex``) dynamic URL discovery and normalization."""

from __future__ import annotations

import pytest


def _sample_demarcaciones_html(*, omit: str | None = None, extra: str = "") -> bytes:
    links = [
        "GALICIA COSTA_csv.asp",
        "CANTABRICO_csv.asp",
        "DUERO_csv.asp",
        "EBRO_csv.asp",
        "GUADALQUIVIR_csv.asp",
        "GUADIANA_csv.asp",
        "JUCAR_csv.asp",
        "MINO_SIL.asp",
        "SEGURA_csv.asp",
        "TAJO_csv.asp",
    ]
    anchors = ['<a href="default.asp">Inicio</a>', '<a href="../web/aviso_legal.htm">Aviso legal</a>']
    for href in links:
        if href == omit:
            continue
        anchors.append(f'<a href="{href}">{href}</a>')
    if extra:
        anchors.append(extra)
    return ("<html><body>" + "\n".join(anchors) + "</body></html>").encode("iso-8859-1")


_BASIN_FOLDER = {
    "galicia-costa": "GALICIA COSTA",
    "cantabrico": "CANTABRICO",
    "duero": "DUERO",
    "ebro": "EBRO",
    "guadalquivir": "GUADALQUIVIR",
    "guadiana": "GUADIANA",
    "jucar": "JUCAR",
    "mino-sil": "MIÑO-SIL",
    "segura": "SEGURA",
    "tajo": "TAJO",
}


def _sample_basin_html(
    basin_slug: str,
    *,
    edition: str = "2021-2022",
    host: str = "ceh-flumen64.cedex.es",
    include_estaf: bool = True,
    include_afliq: bool = True,
    extra_links: tuple[str, ...] = (),
) -> bytes:
    folder = _BASIN_FOLDER[basin_slug]
    base = f"https://{host}/anuarioaforos/anuario-{edition}/{folder}"
    hrefs = [
        f"{base}\\afliqc.csv",
        f"{base}\\afliqci.csv",
        f"{base}\\afliqe.csv",
        f"{base}\\afliqi.csv",
        f"{base}\\cdr.csv",
    ]
    if include_afliq:
        hrefs.append(f"{base}\\afliq.csv")
    if include_estaf:
        hrefs.append(f"{base}\\estaf.csv")
    hrefs.extend(extra_links)
    body = "\n".join(f'<a href="{href}">{href}</a>' for href in hrefs)
    return f"<html><body>{body}</body></html>".encode("iso-8859-1")


def test_parse_demarcaciones_html_happy_path_and_failures() -> None:
    from rivretrieve._internal.providers.es_cedex.discovery import parse_demarcaciones_html

    links = parse_demarcaciones_html(_sample_demarcaciones_html())
    assert len(links) == 10
    by_slug = {item.basin_slug: item.url for item in links}
    assert by_slug["galicia-costa"] == "https://ceh.cedex.es/anuarioaforos/GALICIA%20COSTA_csv.asp"
    assert by_slug["mino-sil"] == "https://ceh.cedex.es/anuarioaforos/MINO_SIL.asp"
    assert by_slug["ebro"] == "https://ceh.cedex.es/anuarioaforos/EBRO_csv.asp"

    with pytest.raises(ValueError, match="missing"):
        parse_demarcaciones_html(_sample_demarcaciones_html(omit="MINO_SIL.asp"))

    with pytest.raises(ValueError, match="duplicate"):
        parse_demarcaciones_html(_sample_demarcaciones_html(extra='<a href="EBRO_csv.asp">dup</a>'))

    with pytest.raises(ValueError, match="unexpected"):
        parse_demarcaciones_html(_sample_demarcaciones_html(extra='<a href="BALEARES_csv.asp">new</a>'))

    with pytest.raises(ValueError, match="empty"):
        parse_demarcaciones_html(b"   ")


def test_normalize_cedex_csv_url_rules_and_fail_closed() -> None:
    from rivretrieve._internal.providers.es_cedex.discovery import normalize_cedex_csv_url

    url, edition, table = normalize_cedex_csv_url(
        "https://ceh-flumen64.cedex.es/anuarioaforos/anuario-2021-2022/GALICIA COSTA\\afliq.csv"
    )
    assert url == "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/GALICIA%20COSTA/afliq.csv"
    assert edition == "2021-2022"
    assert table == "afliq"

    url_n, edition_n, table_n = normalize_cedex_csv_url(
        "https://ceh-flumen64.cedex.es/anuarioaforos/anuario-2022-2023/MIÑO-SIL\\estaf.csv"
    )
    assert url_n == "https://ceh.cedex.es/anuarioaforos/anuario-2022-2023/MI%C3%91O-SIL/estaf.csv"
    assert edition_n == "2022-2023"
    assert table_n == "estaf"

    # Already canonical and already percent-encoded URLs normalize idempotently
    url_idem, _, _ = normalize_cedex_csv_url(url_n)
    assert url_idem == url_n

    for bad_href in (
        "http://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv",
        "https://evil.example/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv",
        "https://ceh.cedex.es:8443/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv",
        "https://user@ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv?foo=bar",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv#frag",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/../EBRO/afliq.csv",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2023/EBRO/afliq.csv",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliqc.csv",
        "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO%5CFOO/afliq.csv",
        "https://ceh.cedex.es/other/anuario-2021-2022/EBRO/afliq.csv",
    ):
        with pytest.raises(ValueError):
            normalize_cedex_csv_url(bad_href)


def test_parse_basin_index_html_and_discover_cedex_artifacts() -> None:
    from rivretrieve._internal.providers.es_cedex.discovery import (
        DEMARCACIONES_URL,
        discover_cedex_artifacts,
        parse_basin_index_html,
    )

    afliq, estaf = parse_basin_index_html(_sample_basin_html("mino-sil"), "mino-sil")
    assert afliq.basin_slug == "mino-sil" and afliq.table == "afliq" and afliq.filename == "mino-sil-afliq.csv"
    assert estaf.basin_slug == "mino-sil" and estaf.table == "estaf" and estaf.filename == "mino-sil-estaf.csv"
    assert afliq.url == "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/MI%C3%91O-SIL/afliq.csv"
    assert estaf.url == "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/MI%C3%91O-SIL/estaf.csv"

    with pytest.raises(ValueError, match="estaf"):
        parse_basin_index_html(_sample_basin_html("ebro", include_estaf=False), "ebro")
    with pytest.raises(ValueError, match="afliq"):
        parse_basin_index_html(_sample_basin_html("ebro", include_afliq=False), "ebro")
    with pytest.raises(ValueError, match="duplicate"):
        parse_basin_index_html(
            _sample_basin_html(
                "ebro",
                extra_links=("https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/EBRO/afliq.csv",),
            ),
            "ebro",
        )
    with pytest.raises(ValueError, match="edition"):
        parse_basin_index_html(
            _sample_basin_html(
                "ebro",
                include_estaf=False,
                extra_links=("https://ceh.cedex.es/anuarioaforos/anuario-2022-2023/EBRO/estaf.csv",),
            ),
            "ebro",
        )

    pages: dict[str, bytes] = {DEMARCACIONES_URL: _sample_demarcaciones_html()}
    page_names = {
        "galicia-costa": "GALICIA%20COSTA_csv.asp",
        "cantabrico": "CANTABRICO_csv.asp",
        "duero": "DUERO_csv.asp",
        "ebro": "EBRO_csv.asp",
        "guadalquivir": "GUADALQUIVIR_csv.asp",
        "guadiana": "GUADIANA_csv.asp",
        "jucar": "JUCAR_csv.asp",
        "mino-sil": "MINO_SIL.asp",
        "segura": "SEGURA_csv.asp",
        "tajo": "TAJO_csv.asp",
    }
    for slug, page_name in page_names.items():
        pages[f"https://ceh.cedex.es/anuarioaforos/{page_name}"] = _sample_basin_html(slug)

    for concurrency in (1, 2):
        result = discover_cedex_artifacts(pages.__getitem__, max_in_flight=concurrency)
        assert result.edition == "2021-2022"
        assert len(result.artifacts) == 20
        assert {item.basin_slug for item in result.artifacts} == set(_BASIN_FOLDER)
        assert sum(1 for item in result.artifacts if item.table == "afliq") == 10
        assert sum(1 for item in result.artifacts if item.table == "estaf") == 10

    # Cross-basin edition mismatch must fail closed
    mismatched = dict(pages)
    mismatched["https://ceh.cedex.es/anuarioaforos/TAJO_csv.asp"] = _sample_basin_html("tajo", edition="2022-2023")
    with pytest.raises(ValueError, match="edition"):
        discover_cedex_artifacts(mismatched.__getitem__)

    with pytest.raises(ValueError, match="max_in_flight"):
        discover_cedex_artifacts(pages.__getitem__, max_in_flight=0)

    # Basin index page whose links point to another basin's folder must fail closed
    with pytest.raises(ValueError, match="basin"):
        parse_basin_index_html(_sample_basin_html("duero"), "ebro")

    from rivretrieve._internal.providers.es_cedex.discovery import normalize_cedex_csv_url

    assert (
        normalize_cedex_csv_url(
            "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/MI%C3%91O-SIL/afliq.csv",
            expected_basin_slug="mino-sil",
        )[0]
        == "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/MI%C3%91O-SIL/afliq.csv"
    )
    with pytest.raises(ValueError, match="basin"):
        normalize_cedex_csv_url(
            "https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/DUERO/afliq.csv",
            expected_basin_slug="ebro",
        )
