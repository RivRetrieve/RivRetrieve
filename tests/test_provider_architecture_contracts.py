"""provider architecture checks : RepositoryTree × ToolConfig → ContractViolations."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.registration import BulkStore, CatalogueOnly, LiveStages, load_manifest
from rivretrieve._internal.registry import _registry

ROOT = Path(__file__).parents[1]
PROVIDERS_ROOT = ROOT / "src" / "rivretrieve" / "_internal" / "providers"
CACHE_HTTP_CARVE_OUTS: dict[str, set[str]] = {}


MAINTAINER_ROLES = {
    "catalogue_build.py",
    "origins.py",
    "generate_catalogue.py",
    "rebuild_catalogue.py",
    "capture.py",
    "inventory.py",
    "catalogue_series.py",
    "station_metadata.py",
    "private_source_verification.py",
}

FORBIDDEN_MAINTAINER_MODULES = frozenset(
    {
        "rivretrieve._internal.catalogues.schemas",
        "rivretrieve._internal.catalogues.native",
        "rivretrieve._internal.catalogues.publication",
        "rivretrieve._internal.catalogues.descriptor",
        "rivretrieve._internal.catalogues.inputs",
        "rivretrieve._internal.catalogues.plugin",
        "rivretrieve._internal.catalogues.cli",
        "rivretrieve._internal.catalogue_origins",
    }
)


def _runtime_provider_files() -> list[Path]:
    return sorted(path for path in PROVIDERS_ROOT.glob("*/*.py") if path.name not in MAINTAINER_ROLES)


def _resolve_import_targets(node: ast.AST, current_module: str) -> list[str]:
    targets: list[str] = []
    if isinstance(node, ast.Import):
        targets.extend(alias.name for alias in node.names)
        return targets
    if not isinstance(node, ast.ImportFrom):
        return targets
    if node.level == 0:
        if node.module:
            targets.append(node.module)
            for alias in node.names:
                if alias.name != "*":
                    targets.append(f"{node.module}.{alias.name}")
        return targets
    package_parts = current_module.split(".")[:-1]
    ascend = node.level - 1
    if ascend > len(package_parts):
        return targets
    base_parts = package_parts[: len(package_parts) - ascend]
    base = ".".join(base_parts)
    if node.module:
        resolved = f"{base}.{node.module}" if base else node.module
        targets.append(resolved)
        for alias in node.names:
            if alias.name != "*":
                targets.append(f"{resolved}.{alias.name}")
    else:
        for alias in node.names:
            if alias.name != "*":
                targets.append(f"{base}.{alias.name}" if base else alias.name)
    return targets


def _check_runtime_import_wall(providers_root: Path, provider: str, entry_module: str) -> list[str]:
    prefix = f"rivretrieve._internal.providers.{provider}."
    pending = [entry_module]
    seen: set[str] = set()
    violations: list[str] = []
    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        leaf = f"{module.split('.')[-1]}.py"
        if leaf in MAINTAINER_ROLES:
            violations.append(f"{provider}:{module}:maintainer-role")
            continue
        path = providers_root / provider / Path(*module.split(".")).with_suffix(".py")
        if not path.is_file():
            continue
        current_full = f"{prefix}{module}"
        for node in ast.walk(_tree(path)):
            targets = _resolve_import_targets(node, current_full)
            for target in targets:
                if target in FORBIDDEN_MAINTAINER_MODULES:
                    violations.append(f"{provider}:{module}:{target}")
                if target.startswith(prefix):
                    local = target.removeprefix(prefix)
                    candidate_parts = local.split(".")
                    if (providers_root / provider / Path(*candidate_parts).with_suffix(".py")).is_file():
                        pending.append(local)
                    elif len(candidate_parts) > 1:
                        parent_local = ".".join(candidate_parts[:-1])
                        if (providers_root / provider / Path(*candidate_parts[:-1]).with_suffix(".py")).is_file():
                            pending.append(parent_local)
    return violations


def test_runtime_declarations_transitively_do_not_import_maintainer_roles() -> None:
    all_violations: list[str] = []
    for provider in BUILTIN_PROVIDER_IDS:
        entry = "plugin" if (PROVIDERS_ROOT / provider / "plugin.py").is_file() else "declaration"
        all_violations.extend(_check_runtime_import_wall(PROVIDERS_ROOT, provider, entry))
    assert all_violations == []


@pytest.mark.parametrize(
    "statement",
    [
        "from .catalogue_build import CATALOGUE_PLUGIN",
        "from . import generate_catalogue",
        "from .origins import STATION_CATALOGUE_ORIGINS",
        "from ...catalogues.publication import publish_catalogue_dir",
        "from ...catalogues import cli",
        "from ...catalogue_origins import Field",
    ],
)
def test_ast_import_wall_catches_relative_maintainer_imports(tmp_path: Path, statement: str) -> None:
    pkg = tmp_path / "zz_wall"
    pkg.mkdir()
    (pkg / "plugin.py").write_text("from .helper import run\n", encoding="utf-8")
    (pkg / "helper.py").write_text(f"{statement}\n", encoding="utf-8")
    (pkg / "catalogue_build.py").write_text("CATALOGUE_PLUGIN = None\n", encoding="utf-8")
    (pkg / "generate_catalogue.py").write_text("x = 1\n", encoding="utf-8")
    (pkg / "origins.py").write_text("STATION_CATALOGUE_ORIGINS = {}\n", encoding="utf-8")
    violations = _check_runtime_import_wall(tmp_path, "zz_wall", "plugin")
    assert violations != []


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _direct_http_imports(path: Path) -> set[str]:
    imports = set()
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names if alias.name != "urllib.parse")
        elif isinstance(node, ast.ImportFrom) and node.module is not None and node.module != "urllib.parse":
            imports.add(node.module.split(".")[0])
    return imports & {"httpx", "requests", "urllib"}


def test_provider_runtime_contains_no_catalogue_build_models() -> None:
    violations = []
    for path in _runtime_provider_files():
        provider = path.parent.name
        current_full = f"rivretrieve._internal.providers.{provider}.{path.stem}"
        for node in ast.walk(_tree(path)):
            targets = _resolve_import_targets(node, current_full)
            violations.extend(
                (str(path.relative_to(PROVIDERS_ROOT)), name)
                for name in targets
                if name in FORBIDDEN_MAINTAINER_MODULES
            )
    assert violations == []


def test_runtime_direct_http_imports_are_only_declared_cache_carve_outs() -> None:
    actual = {
        str(path.relative_to(PROVIDERS_ROOT)): imports
        for path in _runtime_provider_files()
        if (imports := _direct_http_imports(path))
    }
    assert actual == CACHE_HTTP_CARVE_OUTS


def test_registry_matches_declared_provider_kinds() -> None:
    from rivretrieve._internal.request_planning import SourceRequestPlanner

    declared = load_manifest(BUILTIN_PROVIDER_IDS)
    assert set(rr.providers().get_column("provider_id").to_list()) == set(BUILTIN_PROVIDER_IDS)
    records = {str(record.provider_id): record.handle for record in _registry.iter_records()}
    registered_policy_providers = {pid for svc in rr.policy().services for pid in svc.provider_ids}

    for item in declared:
        handle = records[item.provider_id]
        kind = item.declaration.observations
        assert handle.required_credentials == item.declaration.required_credentials
        assert handle.credential_headers == item.declaration.credential_headers
        if not isinstance(kind, CatalogueOnly):
            assert item.declaration.service_policies
            assert handle.service_policies == item.declaration.service_policies
            assert item.provider_id in registered_policy_providers
        if isinstance(kind, LiveStages):
            assert handle._module is None
            assert handle._stages is kind.stages
            assert handle._bulk_operations is None
            assert isinstance(kind.stages.request_planner, SourceRequestPlanner)
            assert not hasattr(kind.stages, "fetch")
        elif isinstance(kind, BulkStore):
            assert handle._module is None
            assert handle._stages is None
            assert handle._store_config is kind.config
            assert handle._store_root is not None
            assert handle._bulk_operations is kind
        elif isinstance(kind, CatalogueOnly):
            assert handle._module is None
            assert handle._stages is None
            assert handle._store_config is None
            assert handle._store_root is None
            assert handle._bulk_operations is None
        else:
            raise AssertionError(f"unreachable provider kind for {item.provider_id}")


def test_repository_configuration_enforces_transport_boundary() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    ruff_lint = config["tool"]["ruff"]["lint"]
    assert "TID251" in ruff_lint["extend-select"]
    assert set(ruff_lint["flake8-tidy-imports"]["banned-api"]) == {"httpx", "requests", "urllib"}
    assert ruff_lint["per-file-ignores"] == {
        "src/rivretrieve/_internal/transport.py": ["TID251"],
        "tests/**": ["TID251"],
    }
    assert config["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]


def test_all_provider_modules_use_shared_publisher_transport() -> None:
    http_import_violations: dict[str, set[str]] = {}
    bare_client_violations: list[str] = []
    for path in sorted(PROVIDERS_ROOT.glob("**/*.py")):
        if imports := _direct_http_imports(path):
            http_import_violations[str(path.relative_to(PROVIDERS_ROOT))] = imports
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call):
                func = node.func
                if (isinstance(func, ast.Name) and func.id == "HttpClient") or (
                    isinstance(func, ast.Attribute) and func.attr == "HttpClient"
                ):
                    bare_client_violations.append(f"{path.relative_to(PROVIDERS_ROOT)}:{node.lineno}")
    assert http_import_violations == {}
    assert bare_client_violations == []


def test_runtime_engine_has_no_provider_id_switch() -> None:
    """Runtime engine modules must dispatch on declarations, never provider ids."""
    provider_ids = set(BUILTIN_PROVIDER_IDS)
    violations: list[str] = []
    runtime_root = ROOT / "src" / "rivretrieve"
    for path in sorted(runtime_root.rglob("*.py")):
        if any(path.is_relative_to(PROVIDERS_ROOT / provider_id) for provider_id in BUILTIN_PROVIDER_IDS):
            continue
        for node in ast.walk(_tree(path)):
            if not isinstance(node, ast.Compare | ast.Match):
                continue
            literals = {
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Constant) and isinstance(child.value, str)
            }
            switched = sorted(literals & provider_ids)
            if switched:
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}:{','.join(switched)}")
    assert violations == []


def test_provider_fetch_delegates_transport_failures_to_engine() -> None:
    provider_violations: list[str] = []
    for path in sorted((*PROVIDERS_ROOT.glob("*/fetch.py"), *PROVIDERS_ROOT.glob("*/*_fetch.py"))):
        tree = _tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is not None:
                caught_failures = {
                    child.id
                    for child in ast.walk(node.type)
                    if isinstance(child, ast.Name) and child.id in {"TransportFailure", "CredentialExchangeError"}
                }
                if caught_failures:
                    provider_violations.append(f"{path.parent.name}:{node.lineno}:{sorted(caught_failures)}")
            if isinstance(node, ast.Compare) and any(
                isinstance(child, ast.Attribute) and child.attr == "status_code" for child in ast.walk(node)
            ):
                provider_violations.append(f"{path.parent.name}:{node.lineno}:status branch")
    assert provider_violations == []


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("from urllib.parse import urlsplit, parse_qsl", set()),
        ("import urllib.parse", set()),
        ("from urllib.request import urlopen", {"urllib"}),
        ("import urllib.request", {"urllib"}),
        ("import urllib", {"urllib"}),
    ],
)
def test_pure_url_parsing_does_not_grant_provider_network_access(tmp_path, statement, expected):
    module = tmp_path / "provider.py"
    module.write_text(statement)
    assert _direct_http_imports(module) == expected


_PROVIDER_SPECIFIC_TEST_PREFIXES = (
    "test_usgs_",
    "test_thaiwater_",
    "test_poland_",
    "test_french_",
    "test_ba_fr_",
    "test_chmi_",
    "test_hubeau_",
)

_SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES = frozenset(
    {
        "tests/benchmarks/live_parsing.py",
        "tests/store/test_bulk_numeric_representability.py",
        "tests/store/test_bulk_public_recovery.py",
        "tests/store/test_compilation_resources.py",
        "tests/store/test_preparation_work.py",
        "tests/store/test_receipts_store_excerpt.py",
        "tests/store/test_shared_publication.py",
        "tests/store/test_two_sources_one_reader.py",
        "tests/store/test_unknown_source_vintage.py",
        "tests/test_catalogue_build_plugin.py",
        "tests/test_catalogue_descriptor.py",
        "tests/test_catalogue_evidence.py",
        "tests/test_catalogue_evidence_memory.py",
        "tests/test_catalogue_fixture_isolation.py",
        "tests/test_catalogue_origin_certification.py",
        "tests/test_control_providers_request_planning.py",
        "tests/test_deferred_provider_acquisition_gate.py",
        "tests/test_fourteenth_provider.py",
        "tests/test_internal_catalogue_origins.py",
        "tests/test_live_columnar_parsing_regressions.py",
        "tests/test_live_numeric_values.py",
        "tests/test_mapped_provider_fidelity.py",
        "tests/test_provider_interpretation_adoption.py",
        "tests/test_provider_row_withholding.py",
        "tests/test_provider_semantic_lineage.py",
        "tests/test_provider_series_parse.py",
        "tests/test_provider_service_policies.py",
        "tests/test_published_temporal_unknowns.py",
        "tests/test_representative_source_series.py",
        "tests/test_series_memoization.py",
        "tests/test_shared_product_decoding.py",
        "tests/test_shared_source_request_planning.py",
        "tests/test_source_field_boundaries.py",
        "tests/test_source_series_bulk.py",
        "tests/test_station_metadata.py",
        "tests/test_verified_absence_annotations.py",
        "tests/test_wave3_station_metadata.py",
    }
)


def _direct_builtin_provider_imports(path: Path, provider_ids: frozenset[str]) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if (
                    len(parts) >= 4
                    and parts[:3] == ["rivretrieve", "_internal", "providers"]
                    and parts[3] in provider_ids
                ):
                    found.add(parts[3])
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            parts = node.module.split(".")
            if len(parts) >= 4 and parts[:3] == ["rivretrieve", "_internal", "providers"] and parts[3] in provider_ids:
                found.add(parts[3])
            elif parts == ["rivretrieve", "_internal", "providers"]:
                for alias in node.names:
                    if alias.name in provider_ids:
                        found.add(alias.name)
    return found


def _is_provider_specific_test_file(path: Path, provider_ids: frozenset[str]) -> bool:
    name = path.name
    if any(name.startswith(f"test_{pid}") for pid in provider_ids):
        return True
    return name.startswith(_PROVIDER_SPECIFIC_TEST_PREFIXES)


def test_src_contains_no_test_only_harnesses() -> None:
    src_root = ROOT / "src" / "rivretrieve"
    assert not (src_root / "_internal" / "boundary_probes.py").exists()
    violations: list[str] = []
    for path in sorted(src_root.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if "boundary_probes" in path.name:
            violations.append(f"{rel}:filename")
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in {"pytest", "tests"} or "boundary_probes" in alias.name:
                        violations.append(f"{rel}:{node.lineno}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                top = node.module.split(".")[0]
                if (
                    top in {"pytest", "tests"}
                    or "boundary_probes" in node.module
                    or any("boundary_probes" in alias.name for alias in node.names)
                ):
                    violations.append(f"{rel}:{node.lineno}:{node.module}")
    assert violations == []


def test_shared_tests_do_not_import_builtin_provider_internals() -> None:
    provider_ids = frozenset(BUILTIN_PROVIDER_IDS)
    tests_root = ROOT / "tests"
    unexpected: dict[str, list[str]] = {}
    observed_scoped: set[str] = set()
    for path in sorted(tests_root.rglob("*.py")):
        if _is_provider_specific_test_file(path, provider_ids):
            continue
        imported = _direct_builtin_provider_imports(path, provider_ids)
        if not imported:
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel in _SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES:
            observed_scoped.add(rel)
        else:
            unexpected[rel] = sorted(imported)
    stale_allowlist = sorted(_SCOPED_MULTI_PROVIDER_INTERNAL_IMPORT_FILES - observed_scoped)
    assert unexpected == {}
    assert stale_allowlist == []


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("from rivretrieve._internal.providers.usgs_nwis.config import config", {"usgs_nwis"}),
        ("import rivretrieve._internal.providers.ca_eccc.bulk", {"ca_eccc"}),
        ("from rivretrieve._internal.providers import lt_lhmt", {"lt_lhmt"}),
        ("from rivretrieve._internal.providers.plugin import ProviderPlugin", set()),
    ],
)
def test_shared_test_import_guard_detects_direct_provider_imports(
    tmp_path: Path,
    statement: str,
    expected: set[str],
) -> None:
    module = tmp_path / "test_sample.py"
    module.write_text(statement, encoding="utf-8")
    assert _direct_builtin_provider_imports(module, frozenset(BUILTIN_PROVIDER_IDS)) == expected
