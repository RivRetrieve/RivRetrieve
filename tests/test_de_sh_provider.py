"""Public-API integration tests for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import ObservationResult
from rivretrieve._internal.request_policy import PolicyViolationError, RequestPolicy, ServicePolicyOverride
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _csv_bytes(header: str, rows: list[str]) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode("iso-8859-1")


class _StubHttpClient:
    """Offline Transport stub supporting HTTP 200 CSVs and real HTTP 404 TransportFailures."""

    def __init__(self, responses: dict[str, bytes | int]) -> None:
        self._responses = responses
        self.requested_urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        assert request.headers.get("Accept") == "text/csv,*/*"
        self.requested_urls.append(request.url)
        spec = self._responses.get(request.url)
        if spec is None or isinstance(spec, int):
            status = 404 if spec is None else spec
            html = b'<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"><html><head><title>404 Not Found</title></head></html>'
            resp = TransportResponse(
                content=html,
                status_code=status,
                retrieved_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                content_type="text/html; charset=iso-8859-1",
                url=request.url,
                request_parameters={},
            )
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                attempts=1,
                status_code=status,
                category=TransportFailureCategory.HTTP_STATUS,
                response=resp,
            )
        return TransportResponse(
            content=spec,
            status_code=200,
            retrieved_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            content_type="text/csv",
            url=request.url,
            request_parameters={},
        )

    def close(self) -> None:
        return None


def test_de_sh_plugin_imports_lazily_and_exposes_live_stages() -> None:
    repo_root = Path(__file__).parents[1]
    script = """
import json
import sys
import rivretrieve._internal.providers.de_sh.plugin as plugin_mod

before = sorted(m for m in sys.modules if m.startswith("rivretrieve._internal.providers.de_sh."))
stages = plugin_mod.PLUGIN.observations.stages
after = sorted(m for m in sys.modules if m.startswith("rivretrieve._internal.providers.de_sh."))
print(json.dumps({
    "before": before,
    "after": after,
    "observation_source": stages.observation_source,
    "products": sorted(str(p) for p in stages.config.products),
}))
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src")
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    payload = json.loads(proc.stdout)
    assert payload["before"] == ["rivretrieve._internal.providers.de_sh.plugin"]
    assert payload["observation_source"] == "live"
    assert payload["products"] == ["abfluss", "wasserstand"]
    assert "rivretrieve._internal.providers.de_sh.config" in payload["after"]
    assert "rivretrieve._internal.providers.de_sh.fetch" in payload["after"]
    assert "rivretrieve._internal.providers.de_sh.parse" in payload["after"]
    assert "rivretrieve._internal.providers.de_sh.generate_catalogue" not in payload["after"]
    assert "rivretrieve._internal.providers.de_sh.origins" not in payload["after"]


def test_de_sh_public_discovery_metadata_and_dual_service_policies() -> None:
    providers = rr.providers()
    row = providers.filter(pl.col("provider_id") == "de_sh").row(0, named=True)
    assert row["access"] == "open"
    assert row["required_credentials"] == []
    assert row["optional_credentials"] == []
    assert sorted(rr.products("de_sh")) == ["abfluss", "wasserstand"]

    sel = rr.find(provider="de_sh")
    assert len(sel.locations) == 514
    assert rr.metadata(sel, extra=True).height == 514
    assert rr.metadata_fields("de_sh").height == 10

    series_df = rr.series(sel)
    assert series_df.height == 735
    assert set(series_df["product_id"].to_list()) == {"abfluss", "wasserstand"}
    assert series_df["published_id"].null_count() == 735

    effective = rr.policy("de_sh")
    assert [svc.service_id for svc in effective.services] == ["de_sh.hsi", "de_sh.opendata"]
    by_id = {svc.service_id: svc for svc in effective.services}
    assert by_id["de_sh.hsi"].operations == ("observations",)
    assert by_id["de_sh.hsi"].minimum_interval_seconds == 1.0
    assert by_id["de_sh.hsi"].max_in_flight == 1
    assert by_id["de_sh.opendata"].operations == ("catalogue_capture",)
    assert by_id["de_sh.opendata"].minimum_interval_seconds == 10.5

    relaxed = rr.policy(
        "de_sh",
        policy=RequestPolicy(
            services={"de_sh.hsi": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    relaxed_hsi = next(svc for svc in relaxed.services if svc.service_id == "de_sh.hsi")
    assert relaxed_hsi.minimum_interval_seconds == 0.5
    assert relaxed_hsi.max_in_flight == 2

    with pytest.raises(PolicyViolationError):
        rr.policy(
            "de_sh",
            policy=RequestPolicy(services={"de_sh.opendata": ServicePolicyOverride(minimum_interval_seconds=5.0)}),
        )


def test_de_sh_public_fetch_abfluss_wasserstand_utc_annotations_pick_bundle_and_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    q_csv = _csv_bytes(
        "Zeit;abfluss;abfluss_status;valueType",
        [
            "2020-05-01 00:00:00;6.933;1;mw",
            "2020-05-02 00:00:00;null;0;mw",
            "2020-05-03 00:00:00;7.125;0;mw",
        ],
    )
    w_mixed_csv = _csv_bytes(
        "Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        [
            "1994-12-11 01:00:00;172;0;ew",
            "2020-05-01 00:00:00;210;1;mw",
            "2020-05-02 00:00:00;null;1;mw",
            "2020-05-03 00:00:00;205;1;mw",
        ],
    )
    w_tidal_csv = _csv_bytes(
        "Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        [
            "2020-05-01 04:15:00;380;1;tlw",
            "2020-05-01 10:30:00;540;1;thw",
        ],
    )

    stub = _StubHttpClient(
        {
            "https://hsi-sh.de/pegel/download/114069_q_messwerte.csv": q_csv,
            "https://hsi-sh.de/pegel/download/114488_w_messwerte.csv": w_mixed_csv,
            "https://hsi-sh.de/pegel/download/110046_w_messwerte.csv": w_tidal_csv,
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)

    # 1. Abfluss: m3/s, time_zone="unknown", slot annotations with unmeasured "null", to_utc refuses
    q_sel = rr.find(provider="de_sh", station="114069", quantity="discharge")
    q_res = rr.fetch(q_sel, start="2020-05-01", end="2020-05-03", cache="refresh", receipts=True)
    assert q_res.data.height == 2
    assert q_res.data["value"].to_list() == [6.933, 7.125]
    assert q_res.data["unit"].unique().to_list() == ["m3/s"]
    assert q_res.data["time_zone"].unique().to_list() == ["unknown"]

    q_ann_catalog = rr.annotations(q_res)
    assert q_ann_catalog["schema"].to_list() == ["de_sh.abfluss_observations"]
    assert q_ann_catalog["unmeasured_count"].to_list() == [1]
    q_ann_slots = rr.annotations(q_res, schema="de_sh.abfluss_observations")
    assert q_ann_slots.height == 3
    assert q_ann_slots["measured"].to_list() == [True, False, True]
    assert q_ann_slots["abfluss_status"].to_list() == [1, 0, 0]
    q_with_ann = q_res.to_polars(annotations=["abfluss_status"])
    assert q_with_ann.height == 2
    assert q_with_ann["abfluss_status"].to_list() == [1, 0]

    with pytest.raises(FatalContractError):
        rr.to_utc(q_res)

    # 2. Persistent cache reuse issues zero additional HTTP requests; bypass re-fetches
    calls_before_reuse = len(stub.requested_urls)
    q_cached = rr.fetch(q_sel, start="2020-05-01", end="2020-05-03", cache="reuse", receipts=True)
    assert len(stub.requested_urls) == calls_before_reuse
    pl_testing.assert_frame_equal(q_cached.data, q_res.data)

    q_bypass = rr.fetch(q_sel, start="2020-05-01", end="2020-05-03", cache="bypass")
    assert len(stub.requested_urls) == calls_before_reuse + 1
    pl_testing.assert_frame_equal(q_bypass.data, q_res.data)

    # 3. Bundle round-trip preserves data, series, outcomes, inventories, and annotations
    restored = rr.from_bundle(rr.to_bundle(q_res))
    pl_testing.assert_frame_equal(restored.data, q_res.data)
    assert restored.source_series == q_res.source_series
    assert restored.outcomes == q_res.outcomes
    assert restored.inventories == q_res.inventories
    assert rr.annotations(restored)["unmeasured_count"].to_list() == [1]

    # 4. Wasserstand mixed mw+ew & tidal thw+tlw via fetch_by_provider: cm -> m, +01:00 -> UTC, pick(variant=...)
    w_sel = rr.pick(rr.find(provider="de_sh", quantity="stage"), station=("114488", "110046"))
    assert isinstance(w_sel, discovery._Selection)
    by_provider = rr.fetch_by_provider(w_sel, start="2020-05-01", end="2020-05-03", cache="bypass")
    assert list(by_provider) == ["de_sh"]
    w_res = by_provider["de_sh"]
    assert w_res.data["unit"].unique().to_list() == ["m"]
    assert w_res.data["time_zone"].unique().to_list() == ["+01:00"]

    mw_only = rr.pick(w_res, variant="mw")
    assert isinstance(mw_only, ObservationResult)
    assert mw_only.data.height == 2
    assert mw_only.data["value"].to_list() == pytest.approx([2.10, 2.05])
    mw_utc = rr.to_utc(mw_only)
    assert mw_utc.data["time"].to_list() == [datetime(2020, 4, 30, 23, 0), datetime(2020, 5, 2, 23, 0)]
    assert mw_utc.data["time_zone"].unique().to_list() == ["+00:00"]

    thw_only = rr.pick(w_res, variant="thw")
    assert isinstance(thw_only, ObservationResult)
    assert thw_only.data.height == 1
    assert thw_only.data["value"].to_list() == pytest.approx([5.40])


def test_de_sh_public_fetch_isolates_404_header_only_and_malformed_siblings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    ok_csv = _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-05-01 00:00:00;6.5;1;mw"])
    header_only_csv = _csv_bytes("Zeit;abfluss;abfluss_status;valueType", [])
    malformed_csv = b"Unexpected;Header;Only\n1;2;3\n"

    stub = _StubHttpClient(
        {
            "https://hsi-sh.de/pegel/download/114069_q_messwerte.csv": ok_csv,
            "https://hsi-sh.de/pegel/download/114200_q_messwerte.csv": 404,
            "https://hsi-sh.de/pegel/download/114105_q_messwerte.csv": header_only_csv,
            "https://hsi-sh.de/pegel/download/114396_q_messwerte.csv": malformed_csv,
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)

    sel = rr.pick(rr.find(provider="de_sh", quantity="discharge"), station=("114069", "114200", "114105", "114396"))
    assert isinstance(sel, discovery._Selection)
    res = rr.fetch(sel, start="2020-05-01", end="2020-05-01", cache="bypass", on_issue="ignore")

    # Sibling 114069 succeeded cleanly
    assert res.data["station_id"].to_list() == ["114069"]
    assert res.data["value"].to_list() == [6.5]

    # HTTP 404 on 114200 stays FAILED and does NOT leak offline published_id=None placeholder
    outcomes_404 = [o for o in res.outcomes if o.station_id == "114200"]
    assert len(outcomes_404) == 1
    assert outcomes_404[0].status is OutcomeStatus.FAILED
    assert outcomes_404[0].series_id is None
    assert all(s.identity.published_id is not None for s in res.source_series)

    # Header-only 114105 emits UNRESOLVED + INCOMPLETE
    outcomes_empty = [o for o in res.outcomes if o.station_id == "114105"]
    assert len(outcomes_empty) == 1
    assert outcomes_empty[0].status is OutcomeStatus.UNRESOLVED
    invs_empty = [i for i in res.inventories if i.scope.station_ids == ("114105",)]
    assert len(invs_empty) == 1
    assert invs_empty[0].completeness is InventoryCompleteness.INCOMPLETE

    # Malformed 114396 emits bounded FAILED + source.unsupported_structure
    outcomes_bad = [o for o in res.outcomes if o.station_id == "114396"]
    assert len(outcomes_bad) == 1
    assert outcomes_bad[0].status is OutcomeStatus.FAILED
    assert any(i.code == "source.unsupported_structure" for i in res.issues)
