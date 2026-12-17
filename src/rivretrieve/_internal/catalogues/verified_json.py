"""Verify and decode extra packaged catalogue JSON files against croissant.json."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

from rivretrieve._internal.issues import FatalContractError


def load_verified_catalogue_json(catalogue: Path, filename: str, *, label: str) -> dict[str, object]:
    """Verify a packaged JSON file's SHA-256 against ``croissant.json`` and decode it."""
    descriptor_path = catalogue / "croissant.json"
    try:
        descriptor = json.loads(descriptor_path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"{label} croissant.json unreadable: {exc}") from exc
    if not isinstance(descriptor, dict) or not isinstance(distribution := descriptor.get("distribution"), list):
        raise FatalContractError(f"{label} croissant.json must decode to an object with a 'distribution' list")
    entries = [entry for entry in distribution if isinstance(entry, dict) and entry.get("contentUrl") == filename]
    if len(entries) != 1 or not isinstance(expected_digest := entries[0].get("sha256"), str) or not expected_digest:
        raise FatalContractError(f"{label} catalogue descriptor lacks unique {filename} digest")
    try:
        payload = (catalogue / filename).read_bytes()
    except OSError as exc:
        raise FatalContractError(f"{label} {filename} unreadable: {exc}") from exc
    actual_digest = sha256(payload).hexdigest()
    if actual_digest != expected_digest:
        raise FatalContractError(
            f"{label} {filename} checksum mismatch: expected {expected_digest}, got {actual_digest}"
        )
    try:
        decoded = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"{label} {filename} invalid JSON: {exc}") from exc
    if not isinstance(decoded, dict) or not decoded:
        raise FatalContractError(f"{label} {filename} must decode to a non-empty JSON object")
    return decoded
