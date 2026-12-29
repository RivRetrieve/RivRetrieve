"""Marker-gated discovery over built-in provider packages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Literal

_PROVIDER_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
NATIVE_PLUGIN_MARKER = "plugin.py"


@dataclass(frozen=True, slots=True)
class DiscoveredProvider:
    """One discovered built-in provider package."""

    provider_id: str
    kind: Literal["plugin"] = "plugin"


def _default_providers_root() -> Path:
    return Path(__file__).resolve().parent / "providers"


def discover_providers(
    providers_root: Path | Traversable | None = None,
) -> tuple[DiscoveredProvider, ...]:
    """Discover built-in providers gated on plugin.py marker files."""
    root = _default_providers_root() if providers_root is None else providers_root
    discovered: list[DiscoveredProvider] = []
    for entry in root.iterdir():
        name = entry.name
        if not entry.is_dir() or _PROVIDER_ID_RE.fullmatch(name) is None:
            continue
        if entry.joinpath(NATIVE_PLUGIN_MARKER).is_file():
            discovered.append(DiscoveredProvider(name, "plugin"))
    discovered.sort(key=lambda item: item.provider_id)
    return tuple(discovered)


def discover_provider_ids(
    providers_root: Path | Traversable | None = None,
) -> tuple[str, ...]:
    """Return sorted built-in provider identifiers discovered by marker gate."""
    return tuple(item.provider_id for item in discover_providers(providers_root))
