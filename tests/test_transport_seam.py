"""Transport seam : EngineRequest × PlannedAcquisitionProvider × Transport → assembled observations."""

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from rivretrieve._internal.engine import (
    ProductWindowDeclarations,
    StopConvention,
    WindowDeclaration,
)
from rivretrieve._internal.primitives import ProductId
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)

_PRODUCT = ProductId("discharge_daily_mean")


def test_stop_convention_flip_misses_exact_recording(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    native_values = [100.0 + offset * 25.0 for offset in range(7)]
    rows = [
        SyntheticObservationRow(
            time=datetime(2024, 1, 1) + timedelta(days=offset),
            value=value,
            time_zone="unknown",
        )
        for offset, value in enumerate(native_values)
    ]

    def _exact_window_handler(request):
        params = dict(request.params or {})
        rendered_span = f"{params.get('start')}/{params.get('end')}"
        if rendered_span != "2023-12-30/2024-01-09":
            raise AssertionError(f"No exact synthetic window match for {rendered_span}")
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=rows,
                )
            ]
        )

    transport = ScriptedTransport(_exact_window_handler)
    mounted = synthetic_provider.mount_live(live_hydro_spec(source_unit="ft3/s"), transport=transport)
    baseline = mounted.drive(
        start=datetime(2024, 1, 1),
        end=datetime(2024, 1, 7, 23, 59, 59, 999999),
        cache="bypass",
    )
    assert baseline.canonical_rows.height == 7
    assert set(baseline.canonical_rows["time_zone"]) == {"unknown"}
    expected = [value * 0.028316846592 for value in native_values]
    assert baseline.canonical_rows["value"].to_list() == expected

    base_decl = mounted.stages.window_declarations.products[_PRODUCT]
    exclusive_stages = replace(
        mounted.stages,
        window_declarations=ProductWindowDeclarations(
            products={
                **mounted.stages.window_declarations.products,
                _PRODUCT: WindowDeclaration(
                    granularity=base_decl.granularity,
                    rendering=base_decl.rendering,
                    stop_convention=StopConvention.EXCLUSIVE,
                    size=base_decl.size,
                ),
            }
        ),
    )
    with pytest.raises(AssertionError, match="No exact synthetic window match") as exc_info:
        mounted.drive(
            start=datetime(2024, 1, 1),
            end=datetime(2024, 1, 7, 23, 59, 59, 999999),
            cache="bypass",
            stages=exclusive_stages,
        )
    assert "2023-12-30/2024-01-10" in str(exc_info.value)


def test_provider_modules_cannot_import_or_name_private_credential_request_authority() -> None:
    import ast

    provider_root = Path(__file__).parents[1] / "src" / "rivretrieve" / "_internal" / "providers"
    forbidden = {
        "_CredentialTransportRequest",
        "_ExecutableTransportRequest",
        "_make_credential_transport_request",
        "_is_authorized_credential_request",
    }
    violations: list[str] = []
    for source_path in provider_root.rglob("*.py"):
        tree = ast.parse(source_path.read_text(), filename=str(source_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in forbidden:
                        violations.append(f"{source_path}:{node.lineno}:{alias.name}")
            if isinstance(node, ast.Name) and node.id in forbidden:
                violations.append(f"{source_path}:{node.lineno}:{node.id}")
            if isinstance(node, ast.Attribute) and node.attr in forbidden:
                violations.append(f"{source_path}:{node.lineno}:{node.attr}")
    assert violations == []
