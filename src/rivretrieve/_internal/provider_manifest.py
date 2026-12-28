"""built-in provider manifest : tuple[ProviderId, ...]."""

from rivretrieve._internal.provider_discovery import discover_provider_ids

BUILTIN_PROVIDER_IDS: tuple[str, ...] = discover_provider_ids()
