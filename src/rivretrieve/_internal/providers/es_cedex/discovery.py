"""Dynamic edition and 10-basin CSV URL discovery and normalization for Spain MITECO & CEDEX (``es_cedex``).

Pure offline HTML parsing and URL normalization free of HTTP client imports
(``TID251``). Discovers the 10 basin CSV index pages from ``demarcaciones.asp``
and extracts normalized canonical ``https://ceh.cedex.es/...`` URLs for all 20
river-station artifacts (10 ``estaf.csv`` + 10 ``afliq.csv``) sharing one
consistent ``anuario-YYYY-YYYY`` edition.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Final, Literal

from .plugin import PROVIDER_ID

CANONICAL_ORIGIN: Final[str] = "https://ceh.cedex.es"
LEGACY_REDIRECT_ORIGIN: Final[str] = "https://ceh-flumen64.cedex.es"
ANUARIO_BASE_PATH: Final[str] = "/anuarioaforos"
DEMARCACIONES_URL: Final[str] = f"{CANONICAL_ORIGIN}{ANUARIO_BASE_PATH}/demarcaciones.asp"

EXPECTED_BASIN_INDEX_PAGES: Final[dict[str, str]] = {
    "GALICIA COSTA_csv.asp": "galicia-costa",
    "CANTABRICO_csv.asp": "cantabrico",
    "DUERO_csv.asp": "duero",
    "EBRO_csv.asp": "ebro",
    "GUADALQUIVIR_csv.asp": "guadalquivir",
    "GUADIANA_csv.asp": "guadiana",
    "JUCAR_csv.asp": "jucar",
    "MINO_SIL.asp": "mino-sil",
    "SEGURA_csv.asp": "segura",
    "TAJO_csv.asp": "tajo",
}
EXPECTED_BASIN_URL_FOLDERS: Final[dict[str, str]] = {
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
_EXPECTED_PAGE_BY_LOWER: Final[dict[str, tuple[str, str]]] = {
    page.casefold(): (page, slug) for page, slug in EXPECTED_BASIN_INDEX_PAGES.items()
}

_EDITION_SEGMENT_RE: Final[re.Pattern[str]] = re.compile(r"^anuario-([0-9]{4})-([0-9]{4})$")
_HEX_RE: Final[re.Pattern[str]] = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED_BYTES: Final[frozenset[int]] = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_TARGET_TABLES: Final[frozenset[str]] = frozenset({"estaf.csv", "afliq.csv"})


@dataclass(frozen=True, slots=True)
class BasinIndexLink:
    """One discovered basin CSV index page on ``ceh.cedex.es``."""

    basin_slug: str
    url: str


@dataclass(frozen=True, slots=True)
class CedexArtifactPlan:
    """One normalized ``estaf.csv`` or ``afliq.csv`` target discovered for a basin."""

    basin_slug: str
    table: Literal["afliq", "estaf"]
    edition: str
    url: str
    filename: str


@dataclass(frozen=True, slots=True)
class CedexDiscoveryResult:
    """Complete 10-basin (20-artifact) discovery result for one CEDEX yearbook edition."""

    edition: str
    artifacts: tuple[CedexArtifactPlan, ...]


class _AnchorHrefExtractor(HTMLParser):
    """Collect ``<a href=...>`` attribute values without executing arbitrary markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "a":
            return
        for name, value in attrs:
            if name.casefold() == "href" and value is not None:
                self.hrefs.append(value)


def _extract_hrefs(content: bytes, label: str) -> list[str]:
    if not content or not content.strip():
        raise ValueError(f"{PROVIDER_ID} {label} HTML body is empty")
    text = content.decode("iso-8859-1")
    parser = _AnchorHrefExtractor()
    parser.feed(text)
    parser.close()
    return parser.hrefs


def _percent_decode_utf8(segment: str) -> str:
    if "%" not in segment:
        return segment
    raw = bytearray()
    pos = 0
    while pos < len(segment):
        if segment[pos] == "%":
            match = _HEX_RE.match(segment, pos)
            if match is None:
                raise ValueError(f"{PROVIDER_ID} URL segment has malformed percent-encoding: {segment!r}")
            raw.append(int(match.group(1), 16))
            pos += 3
        else:
            raw.extend(segment[pos].encode("utf-8"))
            pos += 1
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{PROVIDER_ID} URL segment is not valid UTF-8 percent-encoding: {segment!r}") from error


def _percent_encode_segment(segment: str) -> str:
    decoded = _percent_decode_utf8(segment)
    encoded_parts: list[str] = []
    for byte in decoded.encode("utf-8"):
        if byte in _UNRESERVED_BYTES:
            encoded_parts.append(chr(byte))
        else:
            encoded_parts.append(f"%{byte:02X}")
    return "".join(encoded_parts)


def parse_demarcaciones_html(content: bytes) -> tuple[BasinIndexLink, ...]:
    """Parse ``demarcaciones.asp`` and return all 10 normalized basin index page links."""
    hrefs = _extract_hrefs(content, "demarcaciones.asp")
    found: dict[str, BasinIndexLink] = {}
    for raw_href in hrefs:
        cleaned = raw_href.strip().replace("\\", "/")
        if not cleaned or "?" in cleaned or "#" in cleaned:
            continue
        if cleaned.startswith("./"):
            cleaned = cleaned[2:]
        if "/" in cleaned or ":" in cleaned or not cleaned.casefold().endswith(".asp"):
            continue
        decoded = _percent_decode_utf8(cleaned)
        matched = _EXPECTED_PAGE_BY_LOWER.get(decoded.casefold())
        if matched is not None:
            canonical_page, slug = matched
            if slug in found:
                raise ValueError(f"{PROVIDER_ID} demarcaciones.asp contains duplicate link for basin {slug!r}")
            encoded_page = _percent_encode_segment(canonical_page)
            found[slug] = BasinIndexLink(
                basin_slug=slug,
                url=f"{CANONICAL_ORIGIN}{ANUARIO_BASE_PATH}/{encoded_page}",
            )
        elif decoded.casefold().endswith("_csv.asp"):
            raise ValueError(f"{PROVIDER_ID} demarcaciones.asp contains unexpected basin CSV page: {decoded!r}")

    expected_slugs = set(EXPECTED_BASIN_INDEX_PAGES.values())
    missing = sorted(expected_slugs - set(found))
    if missing:
        raise ValueError(f"{PROVIDER_ID} demarcaciones.asp is missing expected basin index pages: {missing!r}")
    return tuple(found[slug] for slug in sorted(found))


def normalize_cedex_csv_url(
    raw_href: str,
    *,
    expected_basin_slug: str | None = None,
) -> tuple[str, str, Literal["afliq", "estaf"]]:
    """Normalize and validate one CEDEX ``estaf.csv`` or ``afliq.csv`` URL.

    Rewrites ``ceh-flumen64.cedex.es`` to ``ceh.cedex.es``, converts Windows
    ``\\`` separators to ``/``, percent-encodes path segments as UTF-8
    (idempotently), and enforces exact
    ``https://ceh.cedex.es/anuarioaforos/anuario-YYYY-YYYY/<BASIN>/(estaf|afliq).csv``
    structure.
    """
    cleaned = raw_href.strip().replace("\\", "/")
    if not cleaned:
        raise ValueError(f"{PROVIDER_ID} CSV URL is empty")
    if "?" in cleaned or "#" in cleaned:
        raise ValueError(f"{PROVIDER_ID} CSV URL must not contain query or fragment: {raw_href!r}")

    lowered = cleaned.casefold()
    if lowered.startswith(f"{CANONICAL_ORIGIN}/"):
        remainder = cleaned[len(CANONICAL_ORIGIN) :]
    elif lowered.startswith(f"{LEGACY_REDIRECT_ORIGIN}/"):
        remainder = cleaned[len(LEGACY_REDIRECT_ORIGIN) :]
    else:
        raise ValueError(f"{PROVIDER_ID} CSV URL has unsupported scheme or host: {raw_href!r}")

    segments = remainder.split("/")
    # Expect ['', 'anuarioaforos', 'anuario-YYYY-YYYY', '<BASIN>', '(estaf|afliq).csv']
    if len(segments) != 5 or segments[0] != "" or segments[1].casefold() != "anuarioaforos":
        raise ValueError(f"{PROVIDER_ID} CSV URL has unexpected path structure: {raw_href!r}")

    edition_seg, basin_seg, filename_seg = segments[2], segments[3], segments[4]
    if any(seg in {"", ".", ".."} for seg in (edition_seg, basin_seg, filename_seg)):
        raise ValueError(f"{PROVIDER_ID} CSV URL contains unsafe path segment: {raw_href!r}")

    edition_match = _EDITION_SEGMENT_RE.fullmatch(edition_seg)
    if edition_match is None:
        raise ValueError(f"{PROVIDER_ID} CSV URL has invalid edition segment {edition_seg!r}: {raw_href!r}")
    start_year, end_year = int(edition_match.group(1)), int(edition_match.group(2))
    if end_year != start_year + 1:
        raise ValueError(
            f"{PROVIDER_ID} CSV URL edition years are not consecutive ({start_year}-{end_year}): {raw_href!r}"
        )
    edition = f"{start_year}-{end_year}"

    decoded_filename = _percent_decode_utf8(filename_seg)
    if decoded_filename not in _TARGET_TABLES:
        raise ValueError(f"{PROVIDER_ID} CSV URL does not target estaf.csv or afliq.csv: {raw_href!r}")
    table: Literal["afliq", "estaf"] = "afliq" if decoded_filename == "afliq.csv" else "estaf"

    decoded_basin = _percent_decode_utf8(basin_seg).strip()
    if (
        not decoded_basin
        or decoded_basin in {".", ".."}
        or "/" in decoded_basin
        or "\\" in decoded_basin
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded_basin)
    ):
        raise ValueError(f"{PROVIDER_ID} CSV URL has invalid basin segment {basin_seg!r}: {raw_href!r}")

    if expected_basin_slug is not None:
        expected_folder = EXPECTED_BASIN_URL_FOLDERS.get(expected_basin_slug)
        if expected_folder is None:
            raise ValueError(f"Unsupported {PROVIDER_ID} basin_slug: {expected_basin_slug!r}")
        if decoded_basin.casefold() != expected_folder.casefold():
            raise ValueError(
                f"{PROVIDER_ID} CSV URL basin folder {decoded_basin!r} does not match expected basin "
                f"{expected_basin_slug!r} ({expected_folder!r}): {raw_href!r}"
            )

    encoded_basin = _percent_encode_segment(decoded_basin)
    normalized_url = f"{CANONICAL_ORIGIN}{ANUARIO_BASE_PATH}/{edition_seg}/{encoded_basin}/{decoded_filename}"
    return normalized_url, edition, table


def parse_basin_index_html(content: bytes, basin_slug: str) -> tuple[CedexArtifactPlan, CedexArtifactPlan]:
    """Extract and validate ``afliq.csv`` and ``estaf.csv`` artifact plans from one basin ASP page."""
    if basin_slug not in set(EXPECTED_BASIN_INDEX_PAGES.values()):
        raise ValueError(f"Unsupported {PROVIDER_ID} basin_slug: {basin_slug!r}")
    hrefs = _extract_hrefs(content, f"{basin_slug} basin index")
    found: dict[Literal["afliq", "estaf"], CedexArtifactPlan] = {}
    for raw_href in hrefs:
        cleaned = raw_href.strip().replace("\\", "/")
        basename = cleaned.split("?", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]
        if basename.casefold() not in _TARGET_TABLES:
            continue
        url, edition, table = normalize_cedex_csv_url(raw_href, expected_basin_slug=basin_slug)
        if table in found:
            raise ValueError(f"{PROVIDER_ID} basin {basin_slug!r} contains duplicate {table}.csv link")
        found[table] = CedexArtifactPlan(
            basin_slug=basin_slug,
            table=table,
            edition=edition,
            url=url,
            filename=f"{basin_slug}-{table}.csv",
        )

    for required in ("afliq", "estaf"):
        if required not in found:
            raise ValueError(f"{PROVIDER_ID} basin {basin_slug!r} index page is missing {required}.csv")

    afliq_plan = found["afliq"]
    estaf_plan = found["estaf"]
    if afliq_plan.edition != estaf_plan.edition:
        raise ValueError(
            f"{PROVIDER_ID} basin {basin_slug!r} edition mismatch between afliq.csv ({afliq_plan.edition!r}) "
            f"and estaf.csv ({estaf_plan.edition!r})"
        )
    return afliq_plan, estaf_plan


def discover_cedex_artifacts(
    read_page: Callable[[str], bytes],
    *,
    max_in_flight: int = 1,
) -> CedexDiscoveryResult:
    """Discover all 20 normalized ``estaf.csv`` and ``afliq.csv`` URLs across the 10 CEDEX basins."""
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")

    basin_links = parse_demarcaciones_html(read_page(DEMARCACIONES_URL))

    def _fetch_and_parse(link: BasinIndexLink) -> tuple[CedexArtifactPlan, CedexArtifactPlan]:
        return parse_basin_index_html(read_page(link.url), link.basin_slug)

    if max_in_flight == 1 or len(basin_links) <= 1:
        basin_pairs = [_fetch_and_parse(link) for link in basin_links]
    else:
        with ThreadPoolExecutor(max_workers=min(max_in_flight, len(basin_links))) as executor:
            futures = [executor.submit(_fetch_and_parse, link) for link in basin_links]
            basin_pairs = [future.result() for future in futures]

    artifacts = tuple(
        sorted(
            (plan for pair in basin_pairs for plan in pair),
            key=lambda item: (item.basin_slug, item.table),
        )
    )
    editions = sorted({item.edition for item in artifacts})
    if len(editions) != 1:
        raise ValueError(f"{PROVIDER_ID} discovered conflicting yearbook editions across basins: {editions!r}")
    if len({item.url for item in artifacts}) != len(artifacts):
        raise ValueError(f"{PROVIDER_ID} discovered duplicate CSV URLs across basins")
    return CedexDiscoveryResult(edition=editions[0], artifacts=artifacts)


__all__ = [
    "ANUARIO_BASE_PATH",
    "CANONICAL_ORIGIN",
    "DEMARCACIONES_URL",
    "EXPECTED_BASIN_INDEX_PAGES",
    "EXPECTED_BASIN_URL_FOLDERS",
    "LEGACY_REDIRECT_ORIGIN",
    "BasinIndexLink",
    "CedexArtifactPlan",
    "CedexDiscoveryResult",
    "discover_cedex_artifacts",
    "normalize_cedex_csv_url",
    "parse_basin_index_html",
    "parse_demarcaciones_html",
]
