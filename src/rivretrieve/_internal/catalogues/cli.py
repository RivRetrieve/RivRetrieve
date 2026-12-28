"""Shared offline catalogue publication CLI driven by CatalogueBuildPlugin."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from rivretrieve._internal.acquisition_provenance import CatalogueBuildInputs, RetainedInputReceipt
from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir
from rivretrieve._internal.catalogues.native import read_native_table, write_native_table
from rivretrieve._internal.catalogues.plugin import (
    CatalogueBuildPlugin,
    load_catalogue_plugin,
    publish_catalogue_plugin,
    validate_catalogue_build_plugin,
)
from rivretrieve._internal.issues import FatalContractError


def _resolve_plugin(plugin_or_id: CatalogueBuildPlugin | str) -> CatalogueBuildPlugin:
    if isinstance(plugin_or_id, str):
        return load_catalogue_plugin(plugin_or_id)
    return validate_catalogue_build_plugin(plugin_or_id)


def run_catalogue_cli(
    plugin_or_id: CatalogueBuildPlugin | str,
    argv: Sequence[str] | None = None,
) -> int:
    """Execute offline catalogue publication or --native-only reconstruction for one plugin."""
    plugin = _resolve_plugin(plugin_or_id)
    parser = argparse.ArgumentParser(description=f"Publish the offline packaged catalogue for {plugin.provider_id}.")
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--input-receipt", type=Path)
    parser.add_argument("--selection", default=plugin.selection_path)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--native-only", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(
        args.out,
        evidence_root,
        allow_empty_existing=not plugin.evidence_scopes.uses_input_receipt,
    )
    receipt = (
        RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
        if args.input_receipt is not None
        else None
    )
    if plugin.evidence_scopes.uses_input_receipt and receipt is None:
        raise FatalContractError(f"Provider {plugin.provider_id} requires --input-receipt for offline publication")

    if args.native_only:
        if plugin.native_only is None or receipt is None:
            raise FatalContractError(f"Provider {plugin.provider_id} does not support --native-only mode")
        native = plugin.native_only(evidence_root, receipt, args.selection)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("Catalogue publication requires explicit --build-inputs")
    build_inputs = CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes())
    prepared = plugin.prepare_inputs(evidence_root, receipt, args.selection)
    if args.native is not None:
        expected_native = prepared.provenance.native_table
        native_table = read_native_table(
            args.native,
            expected_sha256=expected_native.sha256 if expected_native is not None else None,
            expected_byte_size=expected_native.byte_size if expected_native is not None else None,
        )
        prepared = type(prepared)(
            native_table=native_table,
            native_path=args.native,
            provenance=prepared.provenance,
            checked_on=prepared.checked_on,
            associations=prepared.associations,
            station_metadata=prepared.station_metadata,
            metadata_field_catalog=prepared.metadata_field_catalog,
            selection=prepared.selection,
            extra=prepared.extra,
        )
    if plugin.verify_inputs_for_publish is not None:
        plugin.verify_inputs_for_publish(prepared, evidence_root)
    built = plugin.build(prepared, plugin.origins)
    publish_catalogue_plugin(
        plugin,
        built,
        output,
        build_inputs=build_inputs,
        native_table=prepared.native_table,
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point accepting `<provider_id> [options]`."""
    parser = argparse.ArgumentParser(description="Shared offline RivRetrieve catalogue publisher.")
    parser.add_argument("provider_id", help="Migrated provider identifier.")
    known, remainder = parser.parse_known_args(list(argv) if argv is not None else None)
    return run_catalogue_cli(known.provider_id, remainder)


if __name__ == "__main__":
    raise SystemExit(main())
