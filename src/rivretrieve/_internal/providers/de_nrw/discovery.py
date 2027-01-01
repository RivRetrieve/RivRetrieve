"""Dynamic ``hydro/{q,w}/index.json`` discovery and canonical URL validation for ``de_nrw``.

Pure offline JSON parsing and filename/URL validation free of HTTP client
imports (``TID251``). Enforces baseline completeness across all 16 NRW
catchments while dynamically accepting new decades and additional valid
catchment datasets.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Final

from .plugin import PROVIDER_ID
from .series import ProductName

CANONICAL_ORIGIN: Final[str] = "https://www.opengeodata.nrw.de"
HYDRO_BASE_PATH: Final[str] = "/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro"
HYDRO_Q_INDEX_URL: Final[str] = f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/q/index.json"
HYDRO_W_INDEX_URL: Final[str] = f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/w/index.json"

BASELINE_CATCHMENT_PREFIXES: Final[frozenset[str]] = frozenset(
    {
        "Ahreinzugsgebiet",
        "Diemeleinzugsgebiet",
        "Edereinzugsgebiet",
        "Emseinzugsgebiet",
        "Erfteinzugsgebiet",
        "Issel-Berkel-Vechteeinzugsgebiet",
        "Lahneinzugsgebiet",
        "Lippeeinzugsgebiet",
        "Niers-u-Schwalmeinzugsgebiet",
        "RheingrabenNord",
        "Ruhreinzugsgebiet",
        "Rureinzugsgebiet",
        "Siegeinzugsgebiet-Oestl",
        "Siegeinzugsgebiet-Westl",
        "Weserzufluesse",
        "Wuppereinzugsgebiet",
    }
)

_ZIP_FILENAME_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<catchment>[A-Za-z0-9_-]+)-NRW-(?P<letter>Q|W)_(?P<start>\d{4})-(?P<end>\d{4})_EPSG25832_CSV\.zip$",
    re.ASCII,
)

_DATASET_SUFFIX_BY_PRODUCT: Final[dict[ProductName, str]] = {
    "discharge": "_Abfluesse_CSV",
    "stage": "_Wasserstaende_CSV",
}
_FOLDER_BY_PRODUCT: Final[dict[ProductName, str]] = {
    "discharge": "q",
    "stage": "w",
}
_PRODUCT_BY_LETTER: Final[dict[str, ProductName]] = {
    "Q": "discharge",
    "W": "stage",
}
_PRODUCT_BY_FOLDER: Final[dict[str, ProductName]] = {
    "q": "discharge",
    "w": "stage",
}


@dataclass(frozen=True, slots=True)
class DeNrwArtifactPlan:
    """One validated catchment-decade ZIP target discovered from ``hydro/{q,w}/index.json``."""

    product_id: ProductName
    catchment_prefix: str
    start_year: int
    end_year: int
    filename: str
    url: str
    declared_size: int


@dataclass(frozen=True, slots=True)
class DeNrwDiscoveryResult:
    """Complete discovered set of ``hydro/q/`` and ``hydro/w/`` ZIP targets."""

    artifacts: tuple[DeNrwArtifactPlan, ...]


def parse_hydro_zip_filename(
    filename: str,
    *,
    expected_product_id: ProductName | None = None,
) -> tuple[ProductName, str, int, int]:
    """Validate one LANUK ``hydro/`` catchment-decade ZIP filename."""
    if not isinstance(filename, str) or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"{PROVIDER_ID} invalid hydro ZIP filename: {filename!r}")
    match = _ZIP_FILENAME_RE.fullmatch(filename)
    if match is None:
        raise ValueError(f"{PROVIDER_ID} unrecognized hydro ZIP filename: {filename!r}")
    product_id = _PRODUCT_BY_LETTER[match.group("letter")]
    if expected_product_id is not None and product_id != expected_product_id:
        raise ValueError(
            f"{PROVIDER_ID} hydro ZIP filename {filename!r} targets {product_id!r}, expected {expected_product_id!r}"
        )
    start_year = int(match.group("start"))
    end_year = int(match.group("end"))
    if start_year < 1800 or end_year > 2200 or end_year - start_year != 9:
        raise ValueError(
            f"{PROVIDER_ID} hydro ZIP filename {filename!r} has invalid decade span {start_year}-{end_year}"
        )
    return product_id, match.group("catchment"), start_year, end_year


def normalize_hydro_zip_url(raw_url: str) -> tuple[ProductName, str, int, int, str]:
    """Validate one canonical ``opengeodata.nrw.de`` ``hydro/{q,w}/*.zip`` URL."""
    if not isinstance(raw_url, str) or not raw_url or raw_url != raw_url.strip():
        raise ValueError(f"{PROVIDER_ID} hydro ZIP URL is empty or has surrounding whitespace: {raw_url!r}")
    if "?" in raw_url or "#" in raw_url or "\\" in raw_url:
        raise ValueError(f"{PROVIDER_ID} hydro ZIP URL must not contain query, fragment, or backslash: {raw_url!r}")
    prefix = f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/"
    if not raw_url.startswith(prefix):
        raise ValueError(f"{PROVIDER_ID} hydro ZIP URL has unsupported origin or base path: {raw_url!r}")
    remainder = raw_url[len(prefix) :]
    parts = remainder.split("/")
    if len(parts) != 2 or parts[0] not in _PRODUCT_BY_FOLDER:
        raise ValueError(f"{PROVIDER_ID} hydro ZIP URL has unexpected path structure: {raw_url!r}")
    route_product = _PRODUCT_BY_FOLDER[parts[0]]
    filename = parts[1]
    product_id, catchment_prefix, start_year, end_year = parse_hydro_zip_filename(
        filename,
        expected_product_id=route_product,
    )
    return product_id, catchment_prefix, start_year, end_year, filename


def _parse_declared_size(raw_size: object, *, filename: str) -> int:
    if isinstance(raw_size, bool):
        raise ValueError(f"{PROVIDER_ID} hydro index entry {filename!r} has boolean size")
    if isinstance(raw_size, int):
        size = raw_size
    elif isinstance(raw_size, str) and raw_size.isascii() and raw_size.isdigit():
        size = int(raw_size)
    else:
        raise ValueError(f"{PROVIDER_ID} hydro index entry {filename!r} has invalid size {raw_size!r}")
    if size <= 0:
        raise ValueError(f"{PROVIDER_ID} hydro index entry {filename!r} has non-positive size {size}")
    return size


def parse_hydro_index_json(
    content: bytes,
    *,
    product_id: ProductName,
) -> tuple[DeNrwArtifactPlan, ...]:
    """Parse and validate one ``hydro/q/index.json`` or ``hydro/w/index.json`` manifest."""
    if not content or not content.strip():
        raise ValueError(f"{PROVIDER_ID} {product_id} index.json body is empty")
    try:
        payload = json.loads(content.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{PROVIDER_ID} {product_id} index.json is not valid UTF-8 JSON") from error
    if not isinstance(payload, dict):
        raise ValueError(f"{PROVIDER_ID} {product_id} index.json root must be a JSON object")
    datasets = payload.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        raise ValueError(f"{PROVIDER_ID} {product_id} index.json must contain a non-empty datasets list")

    expected_suffix = _DATASET_SUFFIX_BY_PRODUCT[product_id]
    folder = _FOLDER_BY_PRODUCT[product_id]
    seen_filenames: set[str] = set()
    seen_catchments: set[str] = set()
    plans: list[DeNrwArtifactPlan] = []

    for dataset in datasets:
        if not isinstance(dataset, dict):
            raise ValueError(f"{PROVIDER_ID} {product_id} index.json dataset entry must be a JSON object")
        dataset_name = dataset.get("name")
        if not isinstance(dataset_name, str) or not dataset_name.endswith(expected_suffix):
            raise ValueError(
                f"{PROVIDER_ID} {product_id} index.json dataset {dataset_name!r} does not end with {expected_suffix!r}"
            )
        files = dataset.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError(f"{PROVIDER_ID} {product_id} index.json dataset {dataset_name!r} has no files")
        for file_entry in files:
            if not isinstance(file_entry, dict):
                raise ValueError(f"{PROVIDER_ID} {product_id} index.json file entry must be a JSON object")
            raw_name = file_entry.get("name")
            if not isinstance(raw_name, str):
                raise ValueError(f"{PROVIDER_ID} {product_id} index.json file entry has non-string name: {raw_name!r}")
            parsed_product, catchment_prefix, start_year, end_year = parse_hydro_zip_filename(
                raw_name,
                expected_product_id=product_id,
            )
            declared_size = _parse_declared_size(file_entry.get("size"), filename=raw_name)
            if raw_name in seen_filenames:
                raise ValueError(f"{PROVIDER_ID} {product_id} index.json contains duplicate file {raw_name!r}")
            seen_filenames.add(raw_name)
            seen_catchments.add(catchment_prefix)
            url = f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/{folder}/{raw_name}"
            plans.append(
                DeNrwArtifactPlan(
                    product_id=parsed_product,
                    catchment_prefix=catchment_prefix,
                    start_year=start_year,
                    end_year=end_year,
                    filename=raw_name,
                    url=url,
                    declared_size=declared_size,
                )
            )

    missing_catchments = sorted(BASELINE_CATCHMENT_PREFIXES - seen_catchments)
    if missing_catchments:
        raise ValueError(
            f"{PROVIDER_ID} {product_id} index.json is missing baseline catchment(s): {missing_catchments!r}"
        )
    plans.sort(key=lambda item: (item.product_id, item.start_year, item.end_year, item.catchment_prefix, item.filename))
    return tuple(plans)


def discover_de_nrw_artifacts(
    read_index: Callable[[str], bytes],
    *,
    max_in_flight: int = 1,
) -> DeNrwDiscoveryResult:
    """Discover all ``hydro/q/`` and ``hydro/w/`` catchment-decade ZIP targets."""
    if type(max_in_flight) is not int or max_in_flight < 1:
        raise ValueError("max_in_flight must be a positive integer")

    targets: tuple[tuple[ProductName, str], ...] = (
        ("discharge", HYDRO_Q_INDEX_URL),
        ("stage", HYDRO_W_INDEX_URL),
    )
    if max_in_flight == 1:
        groups = [parse_hydro_index_json(read_index(url), product_id=product_id) for product_id, url in targets]
    else:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(lambda p=product_id, u=url: parse_hydro_index_json(read_index(u), product_id=p))
                for product_id, url in targets
            ]
            groups = [future.result() for future in futures]

    artifacts = tuple(plan for group in groups for plan in group)
    if len({item.url for item in artifacts}) != len(artifacts):
        raise ValueError(f"{PROVIDER_ID} discovered duplicate ZIP URLs across hydro/q and hydro/w indices")
    return DeNrwDiscoveryResult(artifacts=artifacts)


__all__ = [
    "BASELINE_CATCHMENT_PREFIXES",
    "CANONICAL_ORIGIN",
    "HYDRO_BASE_PATH",
    "HYDRO_Q_INDEX_URL",
    "HYDRO_W_INDEX_URL",
    "DeNrwArtifactPlan",
    "DeNrwDiscoveryResult",
    "discover_de_nrw_artifacts",
    "normalize_hydro_zip_url",
    "parse_hydro_index_json",
    "parse_hydro_zip_filename",
]
