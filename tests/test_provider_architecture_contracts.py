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
