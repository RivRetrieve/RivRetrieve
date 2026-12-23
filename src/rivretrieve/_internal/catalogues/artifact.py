"""packaged catalogue loading : ArtifactFiles → PackagedCatalogArtifact."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AbsenceMarkerValue,
    AcquisitionProvenance,
    station_product_availability_key,
)
from rivretrieve._internal.catalogues.evidence import (
    CatalogueEvidence,
    EvidenceHeader,
    normalize_provenance,
    validate_catalogue_locators,
)
from rivretrieve._internal.catalogues.evidence_encoding import parse_catalogue_evidence
from rivretrieve._internal.catalogues.schemas import (
    CATALOGUE_SERIES_CLAIMS_SCHEMA,
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    CatalogueSchema,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import (
    SourceDescriptions,
    materialize_source_descriptions,
    validate_source_series_tables,
)
from rivretrieve._internal.catalogues.terms import verified_catalogue_terms
from rivretrieve._internal.frequency import Frequency
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import OnIssue
from rivretrieve._internal.publication_identity import publication_identity_fields
from rivretrieve._internal.source_series import PhysicalFacts

CATALOGUE_FORMAT_VERSION = 4
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

REQUIRED_ARTIFACT_FILES = (
    "provider.json",
    "products.parquet",
    "stations.parquet",
    "station_products.parquet",
)

ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS = frozenset(
    {
        "ar_ina",
        "ar_snih",
        "at_ehyd",
        "au_bom",
        "ba_fhmzbih",
        "be_wal",
        "bg_nimh",
        "br_ana",
        "ca_eccc",
        "ch_foen",
        "cl_dga",
        "co_ideam",
        "cz_chmi",
        "de_bayern",
        "de_niwis",
        "de_pegelonline",
        "de_rlp",
        "ee_est",
        "es_aca",
        "es_cedex",
        "fi_syke",
        "fr_hubeau",
        "fr_hydroportail",
        "ie_opw",
        "il_iwa",
        "is_imo",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "it_sir",
        "lt_lhmt",
        "lv_lvgmc",
        "nl_rws",
        "no_nve",
        "pl_imgw",
        "se_smhi",
        "si_arso",
        "th_thaiwater",
        "uk_ea",
        "uk_nrfa",
        "usgs_nwis",
    }
)

_CATALOGUE_FACT_SCHEMAS: tuple[tuple[str, CatalogueSchema], ...] = (
    ("provider", PROVIDER_INFO_CATALOG_SCHEMA),
    ("product", PRODUCT_CATALOG_SCHEMA),
    ("station", STATION_CATALOG_SCHEMA),
    ("station_product", STATION_PRODUCT_CATALOG_SCHEMA),
)
CATALOGUE_FACT_UNIVERSE = tuple(
    f"{prefix}.{column.name}" for prefix, schema in _CATALOGUE_FACT_SCHEMAS for column in schema.columns
)


class CorruptCatalogArtifactError(FatalContractError):
    """Raised when a packaged catalogue artifact cannot satisfy its contract."""


@dataclass(frozen=True)
class PackagedCatalogArtifact:
    """Validated canonical catalogue tables and shared acquisition provenance."""

    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: CatalogueEvidence | None = None
    source_descriptions: SourceDescriptions | None = None
    catalogue_claims: pl.DataFrame | None = None
    provenance_sha256: str | None = None
    _source_series_tables: tuple[pl.DataFrame, pl.DataFrame, dict[str, PhysicalFacts]] | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def __getattribute__(self, name: str) -> Any:
        if name == "source_descriptions":
            inst_dict = object.__getattribute__(self, "__dict__")
            if "source_descriptions" in inst_dict:
                val = inst_dict["source_descriptions"]
                if val is None:
                    tables = inst_dict.get("_source_series_tables")
                    if tables is not None:
                        facts_df, series_df, facts_by_id = tables
                        provider_id = str(inst_dict["provider_info"]["provider_id"])
                        val = materialize_source_descriptions(
                            facts_df,
                            series_df,
                            provider_id=provider_id,
                            facts_by_id=facts_by_id,
                        )
                        object.__setattr__(self, "source_descriptions", val)
                return val
            return object.__getattribute__(self, name)
        return object.__getattribute__(self, name)


def _artifact_source_series_tables(
    artifact: PackagedCatalogArtifact,
) -> tuple[pl.DataFrame, pl.DataFrame, dict[str, PhysicalFacts]] | None:
    return object.__getattribute__(artifact, "__dict__").get("_source_series_tables")


def load_packaged_catalogue_artifact(
    path: Path | str,
    *,
    on_issue: OnIssue = "warn",
) -> PackagedCatalogArtifact:
    artifact_path = Path(path)
    _ensure_artifact_path(artifact_path)
    provider_info = _read_provider_json(artifact_path / "provider.json")
    format_doc = _validate_format(artifact_path, provider_info.get("provider_id"))
    for filename in ("physical_facts.parquet", "source_series.parquet", "series_claims.parquet"):
        file_path = artifact_path / filename
        if file_path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {file_path}")
        if not file_path.is_file():
            raise CorruptCatalogArtifactError(f"Catalogue format requires {filename}; rebuild catalogue")
    try:
        validated_source_tables = validate_source_series_tables(
            artifact_path / "physical_facts.parquet",
            artifact_path / "source_series.parquet",
            provider_id=str(provider_info.get("provider_id")),
        )
    except (OSError, ValueError, FatalContractError) as exc:
        raise CorruptCatalogArtifactError("Invalid source-series descriptions; rebuild catalogue") from exc

    claims = _read_parquet(artifact_path / "series_claims.parquet")
    products = _read_parquet(artifact_path / "products.parquet")
    stations = _read_parquet(artifact_path / "stations.parquet")
    station_products = _read_parquet(artifact_path / "station_products.parquet")
    provenance_path = artifact_path / "provenance.json"
    if provenance_path.is_symlink():
        raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {provenance_path}")
    acquisition_provenance = _read_provenance_json(provenance_path)
    raw_sha = format_doc.get("provenance_sha256")
    provenance_sha256: str | None = raw_sha if isinstance(raw_sha, str) else None
    if provenance_path.exists():
        actual_provenance_sha256 = sha256(provenance_path.read_bytes()).hexdigest()
        if provenance_sha256 is None or provenance_sha256 != actual_provenance_sha256:
            raise CorruptCatalogArtifactError("Catalogue format.json provenance_sha256 does not match provenance.json")

    return packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=acquisition_provenance,
        source_descriptions=None,
        catalogue_claims=claims,
        provenance_sha256=provenance_sha256,
        withheld_rows_already_applied=True,
        on_issue=on_issue,
        _validated_source_tables=validated_source_tables,
    )


def packaged_catalogue_artifact_from_components(
    provider_info: Mapping[str, object],
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
    *,
    acquisition_provenance: AcquisitionProvenance | CatalogueEvidence | None = None,
    source_descriptions: SourceDescriptions | None = None,
    catalogue_claims: pl.DataFrame | None = None,
    provenance_sha256: str | None = None,
    withheld_rows_already_applied: bool = False,
    on_issue: OnIssue = "warn",
    _validated_source_tables: tuple[pl.DataFrame, Mapping[str, PhysicalFacts], pl.DataFrame] | None = None,
) -> PackagedCatalogArtifact:
    try:
        provider_info_df = _provider_info_to_df(provider_info)
        if provider_info_df.height != 1:
            raise FatalContractError("Provider info must contain exactly one row")
        provider_id = provider_info_df["provider_id"].item()
        if provider_id in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS and acquisition_provenance is None:
            raise FatalContractError(f"{provider_id} acquisition provenance is required")
        if acquisition_provenance is not None:
            if _provenance_header(acquisition_provenance).provider_id != provider_id:
                raise FatalContractError("provenance.json provider_id does not match provider.json provider_id")
            _validate_catalogue_fact_universe(acquisition_provenance)
            provider_info, products, stations, station_products = _apply_withheld_facts(
                provider_info_df.row(0, named=True),
                products,
                stations,
                station_products,
                acquisition_provenance,
                allow_missing_rows=withheld_rows_already_applied,
            )
            provider_info_df = _provider_info_to_df(provider_info)
            _validate_absence_marker_values(
                provider_info_df,
                products,
                stations,
                station_products,
                acquisition_provenance,
            )
        station_products = _normalize_availability(station_products)

        validate_catalogue(provider_info_df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue=on_issue)
        validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue=on_issue)
        _validate_product_frequencies(products)
        validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue=on_issue)
        validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue=on_issue)
        _validate_artifact_provider_ids(provider_info_df, products, stations, station_products)
        _validate_station_product_references(products, stations, station_products)
    except FatalContractError as exc:
        raise CorruptCatalogArtifactError(str(exc)) from exc
    except pl.exceptions.PolarsError as exc:
        raise CorruptCatalogArtifactError("Packaged catalogue artifact has invalid data") from exc

    try:
        if isinstance(acquisition_provenance, AcquisitionProvenance):
            acquisition_provenance = normalize_provenance(
                acquisition_provenance, stations=stations, station_products=station_products
            )
        if acquisition_provenance is not None:
            validate_catalogue_locators(acquisition_provenance, stations=stations, station_products=station_products)
            verified_terms = verified_catalogue_terms(acquisition_provenance)
            actual_row = provider_info_df.row(0, named=True)
            if (actual_row.get("license"), actual_row.get("citation")) != (
                verified_terms.get("license"),
                verified_terms.get("citation"),
            ):
                raise FatalContractError(f"provider.json terms do not match verified_catalogue_terms for {provider_id}")
    except (ValueError, FatalContractError, pl.exceptions.PolarsError) as exc:
        raise CorruptCatalogArtifactError(f"Catalogue evidence does not match canonical tables: {exc}") from exc

    if source_descriptions is not None:
        _validate_source_descriptions(source_descriptions, provider_id, products, stations, acquisition_provenance)
    elif _validated_source_tables is not None:
        _, facts_by_id, series_df = _validated_source_tables
        _validate_source_series_tables(facts_by_id, series_df, provider_id, products, stations, acquisition_provenance)
    if catalogue_claims is not None:
        _validate_catalogue_claims(catalogue_claims, provider_id, products, stations, acquisition_provenance)
    artifact = PackagedCatalogArtifact(
        provider_info=provider_info_df.row(0, named=True),
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=acquisition_provenance,
        source_descriptions=source_descriptions,
        catalogue_claims=catalogue_claims,
        provenance_sha256=provenance_sha256,
    )
    if _validated_source_tables is not None and source_descriptions is None:
        facts_df, facts_by_id, series_df = _validated_source_tables
        object.__setattr__(artifact, "_source_series_tables", (facts_df, series_df, dict(facts_by_id)))
    return artifact


def _validate_format(path: Path, provider_id: object) -> dict[str, object]:
    format_path = path / "format.json"
    if format_path.is_symlink():
        raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {format_path}")
    try:
        document = json.loads(format_path.read_bytes())
    except (OSError, ValueError) as exc:
        raise CorruptCatalogArtifactError("Unsupported catalogue format; rebuild with current generator") from exc
    if not isinstance(document, dict):
        raise CorruptCatalogArtifactError("Unsupported catalogue format; rebuild with current generator")
    identity = publication_identity_fields((str(provider_id),))
    if identity and any(document.get(field) != value for field, value in identity.items()):
        raise CorruptCatalogArtifactError(
            f"Unsupported {provider_id} publication service identity; rebuild explicitly without reinterpreting source identities"
        )
    allowed_keys = {"catalogue_format_version", "provenance_sha256", *identity}
    if (
        type(document.get("catalogue_format_version")) is not int
        or document.get("catalogue_format_version") != CATALOGUE_FORMAT_VERSION
        or not set(document).issubset(allowed_keys)
    ):
        raise CorruptCatalogArtifactError("Unsupported catalogue format; rebuild with current generator")
    prov_sha = document.get("provenance_sha256")
    if "provenance_sha256" in document and (
        not isinstance(prov_sha, str) or _SHA256_HEX_RE.fullmatch(prov_sha) is None
    ):
        raise CorruptCatalogArtifactError("Unsupported catalogue format; invalid provenance_sha256")
    return document


def _provenance_header(provenance: AcquisitionProvenance | CatalogueEvidence) -> AcquisitionProvenance | EvidenceHeader:
    return provenance if isinstance(provenance, AcquisitionProvenance) else provenance.header


def _validate_catalogue_fact_universe(provenance: AcquisitionProvenance | CatalogueEvidence) -> None:
    expected = set(CATALOGUE_FACT_UNIVERSE)
    declared = set(
        provenance.fact_universe if isinstance(provenance, AcquisitionProvenance) else provenance.facts["name"]
    )
    missing = expected - declared
    if missing:
        raise FatalContractError(
            f"{_provenance_header(provenance).provider_id} acquisition provenance does not declare catalogue facts: {sorted(missing)!r}"
        )
    catalogue_prefixes = {prefix for prefix, _ in _CATALOGUE_FACT_SCHEMAS}
    unsupported = {fact for fact in declared - expected if fact.partition(".")[0] in catalogue_prefixes}
    if unsupported:
        raise FatalContractError(
            f"{_provenance_header(provenance).provider_id} acquisition provenance declares unknown catalogue facts: {sorted(unsupported)!r}"
        )


def _validate_product_frequencies(products: pl.DataFrame) -> None:
    for raw in products["frequency"].to_list():
        if raw == "unknown":
            continue
        try:
            canonical = Frequency.parse(raw).canonical
        except ValueError as exc:
            raise FatalContractError(f"Product catalogue has invalid frequency {raw!r}") from exc
        if canonical != raw:
            raise FatalContractError(f"Product catalogue has non-canonical frequency {raw!r}; expected {canonical!r}")


def _validate_absence_marker_values(
    provider_info: pl.DataFrame,
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
    provenance: AcquisitionProvenance | CatalogueEvidence,
) -> None:
    """Require declared absence markers to equal their exact canonical carriers.

    Row-scoped availability uses one key index, not a full catalogue scan per pair.
    Foreign row identities fail instead of vacuously matching an empty selection.
    """
    tables = {"provider": provider_info, "product": products, "station": stations, "station_product": station_products}
    outputs: list[tuple[AbsenceMarkerValue | None, str]] = []
    if isinstance(provenance, CatalogueEvidence):
        marker_by_tid = {
            tid: transformation.marker_value
            for tid, transformation in enumerate(provenance.header.transformations)
            if transformation.kind == "absence_marker"
        }
        if marker_by_tid:
            matched_bindings = provenance.bindings.filter(
                pl.col("transformation_id").is_in(list(marker_by_tid))
            ).select("binding_id", "transformation_id")
            if matched_bindings.height:
                joined = (
                    matched_bindings.join(provenance.binding_facts, on="binding_id")
                    .join(provenance.facts.select("fact_id", "name"), on="fact_id")
                    .sort("binding_id", "position")
                )
                for tid, name in zip(joined["transformation_id"].to_list(), joined["name"].to_list(), strict=True):
                    outputs.append((marker_by_tid[tid], name))
    else:
        for binding in provenance.fact_bindings:
            transformation = binding.transformation
            if transformation is not None and transformation.kind == "absence_marker":
                outputs.extend((transformation.marker_value, fact) for fact in binding.facts)
    availability = (
        dict(
            zip(
                zip(station_products["station_id"].to_list(), station_products["product_id"].to_list(), strict=True),
                station_products["availability"].to_list(),
                strict=True,
            )
        )
        if any(station_product_availability_key(fact) is not None for _, fact in outputs)
        else {}
    )
    for marker, fact in outputs:
        if marker is None:
            raise FatalContractError("absence-marker transformation has no marker value")
        key = station_product_availability_key(fact)
        if key is not None:
            if key not in availability:
                raise FatalContractError(f"absence marker output {fact!r} names an absent station-product row")
            if marker is not AbsenceMarkerValue.UNKNOWN or availability[key] != "unknown":
                raise FatalContractError(f"absence marker output {fact} must be exactly unknown")
            continue
        carrier, separator, column = fact.partition(".")
        if not separator or carrier not in tables or column not in tables[carrier].columns:
            raise FatalContractError(f"absence marker output {fact!r} does not resolve to a catalogue carrier")
        mismatch = pl.col(column).is_not_null() if marker == AbsenceMarkerValue.NULL else pl.col(column) != marker.value
        mismatches = tables[carrier].filter(mismatch).height
        if mismatches:
            raise FatalContractError(
                f"absence marker output {fact} must be exactly {marker.value}; found {mismatches} mismatching rows"
            )


def _apply_withheld_facts(
    provider_info: Mapping[str, object],
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
    provenance: AcquisitionProvenance | CatalogueEvidence,
    *,
    allow_missing_rows: bool,
) -> tuple[dict[str, object], pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    withheld_facts = _provenance_header(provenance).withheld_facts
    if not withheld_facts:
        return dict(provider_info), products, stations, station_products
    normalized_provider = dict(provider_info)
    tables = {
        "product": products,
        "station": stations,
        "station_product": station_products,
    }
    schemas = dict(_CATALOGUE_FACT_SCHEMAS)
    station_row_ids: list[str] = []
    station_product_row_keys: list[tuple[str, str]] = []
    station_counts: dict[str, int] | None = None
    sp_counts: dict[tuple[str, str], int] | None = None
    if any(group.catalogue_rows for group in withheld_facts):
        from collections import Counter

        station_counts = Counter(stations["station_id"].to_list())
        sp_counts = Counter(
            zip(station_products["station_id"].to_list(), station_products["product_id"].to_list(), strict=True)
        )
    for withheld_group in withheld_facts:
        for locator in withheld_group.catalogue_rows:
            if locator.carrier == "station":
                assert station_counts is not None
                matches = station_counts.get(locator.station_id, 0)
                if matches != 1 and not (allow_missing_rows and matches == 0):
                    raise FatalContractError(
                        f"{_provenance_header(provenance).provider_id} withheld station row {locator.station_id!r} "
                        f"matched {matches} catalogue rows"
                    )
                station_row_ids.append(locator.station_id)
            else:
                if locator.product_id is None:  # pragma: no cover - rejected by the model
                    raise AssertionError("station-product locator has no product id")
                assert sp_counts is not None
                matches = sp_counts.get((locator.station_id, locator.product_id), 0)
                if matches != 1 and not (allow_missing_rows and matches == 0):
                    raise FatalContractError(
                        f"{_provenance_header(provenance).provider_id} withheld station-product row "
                        f"{locator.station_id!r}/{locator.product_id!r} matched {matches} catalogue rows"
                    )
                station_product_row_keys.append((locator.station_id, locator.product_id))
    for withheld_group in _provenance_header(provenance).withheld_facts:
        for withheld_fact in withheld_group.facts:
            prefix, separator, column_name = withheld_fact.partition(".")
            if not separator or prefix not in schemas:
                continue
            schema = schemas[prefix]
            column = next(item for item in schema.columns if item.name == column_name)
            if prefix == "provider":
                value = normalized_provider.get(column_name)
                if column.nullable:
                    normalized_provider[column_name] = None
                elif value is not None:
                    raise FatalContractError(
                        f"{_provenance_header(provenance).provider_id} withheld provider.{column_name} remains exposed"
                    )
                continue
            table = tables[prefix]
            if column.nullable:
                tables[prefix] = table.with_columns(pl.lit(None).cast(column.dtype).alias(column_name))
            else:
                tables[prefix] = table.head(0)

    products = tables["product"]
    stations = tables["station"]
    station_products = tables["station_product"]
    if station_row_ids:
        stations = stations.filter(~pl.col("station_id").is_in(station_row_ids))
    if station_product_row_keys:
        withheld_keys = pl.DataFrame(
            station_product_row_keys,
            schema={"station_id": pl.String, "product_id": pl.String},
            orient="row",
        )
        station_products = station_products.join(withheld_keys, on=["station_id", "product_id"], how="anti")
    if station_products.height:
        station_products = station_products.join(
            stations.select("provider_id", "station_id"),
            on=["provider_id", "station_id"],
            how="semi",
        ).join(
            products.select("provider_id", "product_id"),
            on=["provider_id", "product_id"],
            how="semi",
        )
    return normalized_provider, products, stations, station_products


def _read_provenance_json(path: Path) -> AcquisitionProvenance | CatalogueEvidence | None:
    if not path.exists():
        return None
    try:
        content = path.read_text(encoding="utf-8")
        value = json.loads(content)
        if not isinstance(value, dict):
            raise CorruptCatalogArtifactError(f"Acquisition provenance file must contain an object: {path}")
        version = value.get("schema_version")
        if version == 2:
            return AcquisitionProvenance.model_validate(value)
        if version != 3:
            raise CorruptCatalogArtifactError(
                f"Unsupported acquisition provenance schema_version {version!r}: {path}; "
                "install a compatible RivRetrieve catalogue or rebuild it with the current catalogue generator"
            )
        header = EvidenceHeader.model_validate_json(content)
        # The strict header permits only the five fixed relative evidence basenames.
        table_bytes = {}
        for filename in header.files:
            table_path = path.parent / filename
            if table_path.is_symlink():
                raise CorruptCatalogArtifactError(f"Evidence files cannot be symlinks: {table_path}")
            table_bytes[filename] = table_path.read_bytes()
        return parse_catalogue_evidence(header, table_bytes)
    except OSError as exc:
        raise CorruptCatalogArtifactError(f"Unable to read acquisition provenance file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise CorruptCatalogArtifactError(f"Acquisition provenance file is not valid JSON: {path}") from exc
    except (ValueError, pl.exceptions.PolarsError) as exc:
        raise CorruptCatalogArtifactError(f"Acquisition provenance file is invalid: {path}: {exc}") from exc
    except FatalContractError as exc:
        if isinstance(exc, CorruptCatalogArtifactError):
            raise
        raise CorruptCatalogArtifactError(f"Acquisition provenance file is invalid: {exc}") from exc


def _ensure_artifact_path(path: Path) -> None:
    if not path.exists():
        raise CorruptCatalogArtifactError(f"Packaged catalogue directory does not exist: {path}")
    if not path.is_dir():
        raise CorruptCatalogArtifactError(f"Packaged catalogue path is not a directory: {path}")

    missing_files = [file_name for file_name in REQUIRED_ARTIFACT_FILES if not (path / file_name).is_file()]
    if missing_files:
        raise CorruptCatalogArtifactError(
            f"Packaged catalogue artifact is missing required files: {', '.join(missing_files)}"
        )


def _read_provider_json(path: Path) -> Mapping[str, object]:
    if path.is_symlink():
        raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {path}")
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
    except OSError as exc:
        raise CorruptCatalogArtifactError(f"Unable to read provider info file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise CorruptCatalogArtifactError(f"Provider info file is not valid JSON: {path}") from exc

    if not isinstance(value, dict):
        raise CorruptCatalogArtifactError("Provider info file must contain a JSON object")
    return value


def _read_parquet(path: Path) -> pl.DataFrame:
    try:
        return pl.read_parquet(path, low_memory=True)
    except pl.exceptions.PolarsError as exc:
        raise CorruptCatalogArtifactError(f"Unable to read parquet catalogue file: {path}") from exc


def _provider_info_to_df(provider_info: Mapping[str, object]) -> pl.DataFrame:
    normalized = dict(provider_info)
    try:
        if any(_is_row_sequence(value) for value in normalized.values()):
            return pl.DataFrame(normalized, schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
        return pl.DataFrame([normalized], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
    except pl.exceptions.PolarsError as exc:
        raise FatalContractError("Provider info cannot be converted to the catalogue schema") from exc


def _is_row_sequence(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray)


def _normalize_availability(station_products: pl.DataFrame) -> pl.DataFrame:
    if "availability" not in station_products.columns:
        return station_products

    dtype = station_products.schema["availability"]
    if dtype == AvailabilityDtype:
        return station_products
    if dtype == pl.Utf8:
        try:
            return station_products.with_columns(pl.col("availability").cast(AvailabilityDtype))
        except pl.exceptions.PolarsError as exc:
            raise CorruptCatalogArtifactError(
                "station_products.availability contains values outside the allowed vocabulary"
            ) from exc
    return station_products


def _validate_artifact_provider_ids(
    provider_info: pl.DataFrame,
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
) -> None:
    provider_ids = _unique_values(provider_info, "provider_id")
    if len(provider_ids) != 1:
        raise FatalContractError("Provider info must contain exactly one provider_id")

    expected_provider_id = next(iter(provider_ids))
    for table_name, table in (
        ("products", products),
        ("stations", stations),
        ("station_products", station_products),
    ):
        table_provider_ids = _unique_values(table, "provider_id")
        if table_provider_ids and table_provider_ids != {expected_provider_id}:
            raise FatalContractError(f"{table_name}.provider_id does not match provider.json provider_id")


def _validate_station_product_references(
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
) -> None:
    if station_products.is_empty():
        return
    if (
        station_products.select("provider_id", "station_id")
        .join(stations.select("provider_id", "station_id"), on=["provider_id", "station_id"], how="anti")
        .height
    ):
        raise FatalContractError("station_products references stations absent from stations")
    if (
        station_products.select("provider_id", "product_id")
        .join(products.select("provider_id", "product_id"), on=["provider_id", "product_id"], how="anti")
        .height
    ):
        raise FatalContractError("station_products references products absent from products")


def _unique_values(df: pl.DataFrame, column_name: str) -> set[object]:
    return set(df[column_name].drop_nulls().unique().to_list())


def _check_evidence_refs(
    refs: Iterable[str],
    provider_id: str,
    declared_facts: set[str],
    checked_refs: set[str],
) -> None:
    for ref in refs:
        if ref in checked_refs:
            continue
        if ref.startswith("catalogue:"):
            _, ref_provider, fact_name = ref.split(":", 2)
            if ref_provider != provider_id or fact_name not in declared_facts:
                raise CorruptCatalogArtifactError(f"Source description references undeclared catalogue evidence: {ref}")
        checked_refs.add(ref)


def _check_physical_facts_evidence(
    facts: PhysicalFacts,
    provider_id: str,
    declared_facts: set[str],
    checked_refs: set[str],
) -> None:
    for name in type(facts).model_fields:
        field_val = getattr(facts, name)
        if hasattr(field_val, "evidence"):
            _check_evidence_refs(field_val.evidence, provider_id, declared_facts, checked_refs)


def _validate_source_series_tables(
    facts_by_id: Mapping[str, PhysicalFacts],
    series_df: pl.DataFrame,
    provider_id: str,
    products: pl.DataFrame,
    stations: pl.DataFrame,
    evidence: CatalogueEvidence | None,
) -> None:
    if series_df.is_empty():
        return
    if set(series_df["provider_id"].unique().to_list()) != {provider_id}:
        raise CorruptCatalogArtifactError("Source descriptions provider does not match catalogue")
    if series_df.select("product_id").join(products.select("product_id"), on="product_id", how="anti").height:
        raise CorruptCatalogArtifactError("Source description references absent catalogue coordinates")
    if (
        series_df.filter(pl.col("station_id").is_not_null())
        .select("station_id")
        .join(stations.select("station_id"), on="station_id", how="anti")
        .height
    ):
        raise CorruptCatalogArtifactError("Source description references absent catalogue coordinates")

    has_station_ids, has_conflict, bad_series_id, has_identity_key = series_df.select(
        (pl.col("station_ids").list.len() > 0).any().alias("_has_sids"),
        ((pl.col("station_ids").list.len() > 0) & pl.col("station_id").is_not_null()).any().alias("_has_conflict"),
        (pl.col("series_id").is_not_null() & pl.col("station_id").is_null()).any().alias("_bad_sid"),
        pl.col("identity_key").is_not_null().any().alias("_has_ikey"),
    ).row(0)

    if has_station_ids:
        exploded_st = (
            series_df.select(pl.int_range(pl.len(), dtype=pl.UInt32).alias("_r"), "station_ids")
            .filter(pl.col("station_ids").list.len() > 0)
            .explode("station_ids")
        )
        if exploded_st.select(pl.struct("_r", "station_ids").is_duplicated().any()).item() or (
            exploded_st.select(pl.col("station_ids").alias("station_id"))
            .join(stations.select("station_id"), on="station_id", how="anti")
            .height
        ):
            raise CorruptCatalogArtifactError("Source description references invalid catalogue station scope")
    if has_conflict:
        raise CorruptCatalogArtifactError("Source description has conflicting station scopes")
    if bad_series_id:
        raise CorruptCatalogArtifactError("Concrete source-series ID requires station scope")

    dup_cols: list[str] = ["station_id", "product_id", "series_id", "identity_namespace", "identity_published_id"]
    if has_station_ids:
        dup_cols.append("station_ids")
    if has_identity_key:
        dup_cols.append("identity_key")
    if series_df.select(dup_cols).is_duplicated().any():
        raise CorruptCatalogArtifactError("Duplicate catalogue source description")

    declared_facts = set(evidence.facts["name"].unique().to_list()) if evidence is not None else set()
    checked_refs: set[str] = set()
    _check_evidence_refs(
        series_df["identity_evidence"].explode().unique().to_list(),
        provider_id,
        declared_facts,
        checked_refs,
    )
    for facts in facts_by_id.values():
        _check_physical_facts_evidence(facts, provider_id, declared_facts, checked_refs)


def _validate_source_descriptions(
    descriptions: SourceDescriptions,
    provider_id: str,
    products: pl.DataFrame,
    stations: pl.DataFrame,
    evidence: CatalogueEvidence | None,
) -> None:
    if descriptions.provider_id != provider_id:
        raise CorruptCatalogArtifactError("Source descriptions provider does not match catalogue")
    product_ids = set(products["product_id"].to_list())
    station_ids = set(stations["station_id"].to_list())
    declared_facts = set(evidence.facts["name"].to_list()) if evidence is not None else set()
    keys = set()
    checked_refs: set[str] = set()
    checked_facts_ids: set[int] = set()

    for item in descriptions.descriptions:
        if item.product_id not in product_ids or (item.station_id is not None and item.station_id not in station_ids):
            raise CorruptCatalogArtifactError("Source description references absent catalogue coordinates")
        if item.station_ids and (
            len(set(item.station_ids)) != len(item.station_ids) or not set(item.station_ids).issubset(station_ids)
        ):
            raise CorruptCatalogArtifactError("Source description references invalid catalogue station scope")
        if item.station_ids and item.station_id is not None:
            raise CorruptCatalogArtifactError("Source description has conflicting station scopes")
        if item.series_id is not None and item.station_id is None:
            raise CorruptCatalogArtifactError("Concrete source-series ID requires station scope")
        key = (
            item.station_id,
            item.station_ids,
            item.product_id,
            item.series_id,
            item.identity_key,
            item.identity.namespace,
            item.identity.published_id,
        )
        if key in keys:
            raise CorruptCatalogArtifactError("Duplicate catalogue source description")
        keys.add(key)
        _check_evidence_refs(item.identity.evidence, provider_id, declared_facts, checked_refs)
        for facts in item.facts:
            fid = id(facts)
            if fid in checked_facts_ids:
                continue
            _check_physical_facts_evidence(facts, provider_id, declared_facts, checked_refs)
            checked_facts_ids.add(fid)


def _validate_catalogue_claims(
    claims: pl.DataFrame,
    provider_id: str,
    products: pl.DataFrame,
    stations: pl.DataFrame,
    evidence: CatalogueEvidence | None,
) -> None:
    validate_catalogue(claims, CATALOGUE_SERIES_CLAIMS_SCHEMA, on_issue="raise")
    if claims.is_empty():
        return
    if set(claims["provider_id"].unique().to_list()) != {provider_id}:
        raise CorruptCatalogArtifactError("Catalogue claim provider does not match artifact")
    if (
        claims.select("station_id").join(stations.select("station_id"), on="station_id", how="anti").height
        or claims.select("product_id").join(products.select("product_id"), on="product_id", how="anti").height
    ):
        raise CorruptCatalogArtifactError("Catalogue claims reference absent catalogue coordinates")
    refs = set(claims["evidence"].explode().unique().to_list())
    declared = set(evidence.facts["name"].unique().to_list()) if evidence is not None else set()
    if any(
        not isinstance(ref, str)
        or not ref.startswith(f"catalogue:{provider_id}:")
        or ref.split(":", 2)[2] not in declared
        for ref in refs
    ):
        raise CorruptCatalogArtifactError("Catalogue claim evidence does not resolve to normalized catalogue facts")
    if claims.filter(
        (pl.col("namespace").str.len_chars() == 0)
        | (pl.col("native_coordinates").list.len() == 0)
        | (pl.col("evidence").list.len() == 0)
    ).height:
        raise CorruptCatalogArtifactError("Catalogue claims require identity, coordinates and evidence")

    coords = (
        claims.select(pl.int_range(pl.len(), dtype=pl.UInt32).alias("_r"), "native_coordinates")
        .explode("native_coordinates")
        .select("_r", pl.col("native_coordinates").struct.field("name").alias("_name"))
    )
    if coords.filter(pl.col("_name").is_null() | (pl.col("_name") == "")).height or (
        coords.select(pl.struct("_r", "_name").is_duplicated().any()).item()
    ):
        raise CorruptCatalogArtifactError("Catalogue claim coordinate names must be nonempty and unique")
