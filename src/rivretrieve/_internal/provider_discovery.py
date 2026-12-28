"""Marker-gated discovery over built-in provider packages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Literal

from rivretrieve._internal.issues import FatalContractError

_PROVIDER_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
NATIVE_PLUGIN_MARKER = "plugin.py"
LEGACY_DECLARATION_MARKER = "declaration.py"


@dataclass(frozen=True, slots=True)
class DiscoveredProvider:
    """One discovered built-in provider package and its attachment kind."""

    provider_id: str
    kind: Literal["plugin", "legacy"]


def _default_providers_root() -> Path:
    return Path(__file__).resolve().parent / "providers"


def discover_providers(
    providers_root: Path | Traversable | None = None,
) -> tuple[DiscoveredProvider, ...]:
    """Discover built-in providers gated on native or legacy marker files."""
    root = _default_providers_root() if providers_root is None else providers_root
    discovered: list[DiscoveredProvider] = []
    for entry in root.iterdir():
        name = entry.name
        if not entry.is_dir() or _PROVIDER_ID_RE.fullmatch(name) is None:
            continue
        has_native = entry.joinpath(NATIVE_PLUGIN_MARKER).is_file()
        has_legacy = entry.joinpath(LEGACY_DECLARATION_MARKER).is_file()
        if has_native and has_legacy:
            raise FatalContractError(
                f"Provider {name} cannot define both {NATIVE_PLUGIN_MARKER} and legacy {LEGACY_DECLARATION_MARKER}"
            )
        if has_native:
            discovered.append(DiscoveredProvider(name, "plugin"))
        elif has_legacy:
            discovered.append(DiscoveredProvider(name, "legacy"))
    discovered.sort(key=lambda item: item.provider_id)
    return tuple(discovered)


def discover_provider_ids(
    providers_root: Path | Traversable | None = None,
) -> tuple[str, ...]:
    """Return sorted built-in provider identifiers discovered by marker gate."""
    return tuple(item.provider_id for item in discover_providers(providers_root))
