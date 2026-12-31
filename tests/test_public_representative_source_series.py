"""Public source-series workflow replays exact engine-planned publisher interactions."""

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import ReplayTransport, read_recording

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


@pytest.mark.recorded(
    "tests/test_data/no_nve_109.42.0_1001_1440_version-1_engine_2024-01-02.recording.json",
    "tests/test_data/no_nve_109.42.0_1001_1440_version-2_engine_2024-01-02.recording.json",
    "tests/test_data/no_nve_109.42.0_1001_1440_version-3_engine_2024-01-02.recording.json",
    "tests/test_data/no_nve_109.42.0_1001_series.recording.json",
)
def test_public_nve_all_versions_include_null_series_without_upstream_selection(
    retained_evidence_root: Path, monkeypatch, tmp_path
):
    recordings = tuple(
        read_recording(
            retained_evidence_root
            / "tests/test_data"
            / f"no_nve_109.42.0_1001_1440_version-{v}_engine_2024-01-02.recording.json"
        )
        for v in (1, 2, 3)
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NVE_API_KEY", "protocol-only-nve-key")
    metadata = read_recording(retained_evidence_root / "tests/test_data" / "no_nve_109.42.0_1001_series.recording.json")
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport((*recordings, metadata)))
    selection = rr.find(provider="no_nve", station="109.42.0", quantity="discharge", frequency="P1D", statistic="mean")
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert result.data.height == 3
    assert result.data["series_id"].n_unique() == 3
    assert result.data["value"].null_count() == 1
    expected = pl.DataFrame(
        [
            {
                "station_id": raw["stationId"],
                "variant": str(raw["serieVersionNo"]),
                "time": datetime.fromisoformat(row["time"]).replace(tzinfo=None),
                "value": row["value"],
            }
            for recording in recordings
            for raw in json.loads(recording.content)["data"]
            for row in raw["observations"]
            if row["time"].startswith("2024-01-02")
        ],
        schema={"station_id": pl.String, "variant": pl.String, "time": pl.Datetime, "value": pl.Float64},
    ).sort("variant", "time")
    identities = pl.DataFrame(
        {"series_id": item.series_id, "variant": item.identity.published_id} for item in result.source_series
    )
    actual = (
        result.data.join(identities, on="series_id")
        .select("station_id", "variant", "time", "value")
        .sort("variant", "time")
    )
    pl_testing.assert_frame_equal(actual, expected)
    assert {
        dict(call["request_parameters"])["VersionNumber"]
        for call in result.provenance.calls_made
        if call["url"].endswith("/Observations")
    } == {1, 2, 3}
    assert any(call["url"].endswith("/Series") for call in result.provenance.calls_made)
    assert {entry.content for entry in result.receipts.entries} == {recording.content for recording in recordings}
    assert "protocol-only-nve-key" not in repr(result)


@pytest.mark.recorded("tests/recordings/br_ana")
def test_public_ana_physical_daily_scope_returns_both_consistencies_and_narrows(
    retained_evidence_root: Path, monkeypatch, tmp_path
):
    # Token response is protocol-only test input; every observation byte is a real recording.
    from tests.test_br_ana_public_daily import _authenticated_replay

    monkeypatch.chdir(tmp_path)
    transport = _authenticated_replay(retained_evidence_root, monkeypatch, "stage_daily_mean_bruto")
    selection = rr.find(provider="br_ana", station="15400000", quantity="stage", frequency="P1D", statistic="mean")
    assert {item.variant for item in selection.series} == {"bruto", "consistido"}
    result = rr.fetch(selection, start="2020-01-10", end="2020-01-20", receipts=True, on_issue="ignore")
    assert result.data.height == 22
    assert result.data["series_id"].n_unique() == 2
    narrowed = rr.pick(result, variant="consistido")
    assert narrowed.data.height == 11
    before = rr.pick(selection, variant="consistido")
    explicitly_fetched = rr.fetch(before, start="2020-01-10", end="2020-01-20", on_issue="ignore")
    pl_testing.assert_frame_equal(narrowed.data, explicitly_fetched.data)
    assert result.receipts.entries
    assert all(entry.content == transport.recording.content for entry in result.receipts.entries)
    assert narrowed.provenance.calls_made == result.provenance.calls_made


def test_public_explicit_swiss_variant_does_not_diagnose_unrequested_sibling(monkeypatch, tmp_path):
    from tests.test_ch_foen_official_public import _official_replay

    monkeypatch.chdir(tmp_path)
    _official_replay(monkeypatch, variants=("10MinMittel", "Unrequested"))
    selection = rr.pick(
        rr.find(provider="ch_foen", station="2018", quantity="discharge", frequency="PT10M"),
        variant="10MinMittel",
    )
    result = rr.fetch(selection, start="2025-01-01T00:00:00", end="2025-01-01T00:30:00", on_issue="raise")
    assert result.data.height == 4
    assert not any(issue.severity in ("warning", "error") for issue in result.issues)


@pytest.mark.recorded(
    "tests/test_data/no_nve_109.42.0_1001_1440_version-1_engine_2024-01-02.recording.json",
    "tests/test_data/no_nve_109.42.0_1001_1440_version-99999_engine_2024-01-02.recording.json",
)
def test_public_nve_failed_explicit_version_survives_physical_predicate(
    retained_evidence_root: Path, monkeypatch, tmp_path
):
    recordings = tuple(
        read_recording(
            retained_evidence_root
            / "tests/test_data"
            / f"no_nve_109.42.0_1001_1440_version-{v}_engine_2024-01-02.recording.json"
        )
        for v in (1, 99999)
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NVE_API_KEY", "protocol-only-nve-key")
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(recordings))
    selection = rr.pick(
        rr.find(provider="no_nve", station="109.42.0", quantity="discharge"), variant=("1", "99999"), on_issue="ignore"
    )
    # Narrow the documented daily access coordinate without inventing failed-version facts.
    selection = rr.pick(selection, frequency="P1D", on_issue="ignore")
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    assert result.data.height == 1
    failed = [outcome for outcome in result.outcomes if outcome.status.value == "failed"]
    assert len(failed) == 1
    assert "99999" in failed[0].reason
    definition = next(item for item in result.source_series if item.series_id == failed[0].series_id)
    assert definition.variant == "99999"
    assert definition.identity.published_id is None
    assert definition.facts[0].quantity.value is None
    inspected = rr.series(result)
    failed_rows = inspected.filter(pl.col("variant") == "99999")
    assert failed_rows.height == 1
    assert failed_rows.item(0, "outcomes").to_list() == ["failed"]


@pytest.mark.parametrize(
    "provider",
    [
        "ch_foen",
        pytest.param(
            "no_nve",
            marks=pytest.mark.recorded(
                "tests/test_data/no_nve_109.42.0_1001_1440_version-2_engine_2024-01-02.recording.json"
            ),
        ),
        pytest.param("br_ana", marks=pytest.mark.recorded("tests/recordings/br_ana")),
        pytest.param("at_ehyd", marks=pytest.mark.recorded("maintenance/observations/at_ehyd/retrieval")),
        pytest.param("ar_ina", marks=pytest.mark.recorded("maintenance/observations/ar_ina/retrieval")),
        pytest.param("ar_snih", marks=pytest.mark.recorded("maintenance/observations/ar_snih/retrieval")),
        pytest.param("be_wal", marks=pytest.mark.recorded("maintenance/observations/be_wal/retrieval")),
        pytest.param("bg_nimh", marks=pytest.mark.recorded("maintenance/observations/bg_nimh/retrieval")),
        pytest.param("co_ideam", marks=pytest.mark.recorded("maintenance/observations/co_ideam/retrieval")),
        pytest.param("de_sh", marks=pytest.mark.recorded("maintenance/observations/de_sh/retrieval")),
        pytest.param("ee_est", marks=pytest.mark.recorded("maintenance/observations/ee_est/retrieval")),
        pytest.param("ie_opw", marks=pytest.mark.recorded("maintenance/observations/ie_opw/retrieval")),
        pytest.param("is_imo", marks=pytest.mark.recorded("maintenance/observations/is_imo/retrieval")),
        pytest.param("it_arpae", marks=pytest.mark.recorded("maintenance/observations/it_arpae/retrieval")),
        pytest.param("it_bolzano", marks=pytest.mark.recorded("maintenance/observations/it_bolzano/retrieval")),
        pytest.param("it_piemonte", marks=pytest.mark.recorded("maintenance/observations/it_piemonte/retrieval")),
        pytest.param("it_sir", marks=pytest.mark.recorded("maintenance/observations/it_sir/retrieval")),
        pytest.param("se_smhi", marks=pytest.mark.recorded("maintenance/observations/se_smhi/retrieval")),
        pytest.param("uk_ea", marks=pytest.mark.recorded("maintenance/observations/uk_ea/retrieval")),
        pytest.param("uk_nrfa", marks=pytest.mark.recorded("maintenance/observations/uk_nrfa/retrieval")),
    ],
)
def test_public_explicit_series_cache_and_bundle_preserve_identity(provider, monkeypatch, tmp_path, request):
    from rivretrieve._internal.observations import ReceiptAuthorship

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    if provider != "ch_foen":
        retained_evidence_root = request.getfixturevalue("retained_evidence_root")
    if provider == "br_ana":
        from tests.test_br_ana_public_daily import _authenticated_replay

        _authenticated_replay(retained_evidence_root, monkeypatch, "stage_daily_mean_consistido")
        selection = rr.pick(
            rr.find(provider=provider, station="15400000", quantity="stage", frequency="P1D", statistic="mean"),
            variant="consistido",
        )
        start, end = "2020-01-10", "2020-01-20"
    elif provider == "at_ehyd":
        from tests.test_at_ehyd_recorded_public import _response_matching_request

        class _AtEhydReplay:
            def send(self, req):
                name = (
                    "messstellen-info-209486"
                    if req.url.endswith("/Messstellen/info")
                    else "owf-209486-file5-q-tagesmittel"
                )
                return _response_matching_request(retained_evidence_root, "access", name, req)

        monkeypatch.setattr(discovery, "HttpClient", _AtEhydReplay)
        selection = rr.find(
            provider=provider,
            station="209486",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2023-01-01", "2023-01-10"
    elif provider == "ar_ina":
        from tests.test_ar_ina_recorded_public import _response_matching_request

        class _ArInaReplay:
            def send(self, req):
                return _response_matching_request(
                    retained_evidence_root,
                    "retrieval",
                    "a5-obs-26605-var40-planned-20240101-20240105",
                    req,
                    strict_params=True,
                )

        monkeypatch.setattr(discovery, "HttpClient", _ArInaReplay)
        selection = rr.find(
            provider=provider,
            station="8",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2024-01-01T00:00:00", "2024-01-05T00:00:00"
    elif provider == "be_wal":
        from tests.test_be_wal_recorded_public import _response_matching_request

        class _BeWalReplay:
            def send(self, req):
                return _response_matching_request(retained_evidence_root, "edge-9434-q20-1929", req)

        monkeypatch.setattr(discovery, "HttpClient", _BeWalReplay)
        selection = rr.find(
            provider=provider,
            station="9434",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "1929-01-01", "1929-01-10"
    elif provider == "ar_snih":
        from tests.test_ar_snih_recorded import _envelope_from_capture

        replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "10604-qmd-20230101-10"),))
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="10604",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2023-01-01", "2023-01-10"
    elif provider == "bg_nimh":
        from tests.test_bg_nimh_recorded import _envelope_from_capture

        replay = ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20261129.csv"),
                _envelope_from_capture(retained_evidence_root, "web-stations-hydro-20261130.csv"),
            )
        )
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="16850",
            quantity="discharge",
            frequency="P1D",
            statistic="instantaneous",
        )
        start, end = "2026-11-29", "2026-11-30"
    elif provider == "it_bolzano":
        from tests.test_it_bolzano_recorded import _envelope_from_capture

        replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "it-bolzano-ts-89940PG-Q-20250115"),))
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="89940PG",
            quantity="discharge",
        )
        start, end = "2025-01-15", "2025-01-15"
    elif provider == "co_ideam":
        from tests.test_co_ideam_recorded_public import _response_matching_request

        class _CoIdeamReplay:
            def send(self, req):
                return _response_matching_request(retained_evidence_root, "access", "s3-0011017010-q-media-d", req)

        monkeypatch.setattr(discovery, "HttpClient", _CoIdeamReplay)
        selection = rr.find(
            provider=provider,
            station="0011017010",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2023-05-01", "2023-05-10"
    elif provider == "de_sh":
        from rivretrieve._internal.transport import TransportResponse

        web_dir = retained_evidence_root / "maintenance/observations/de_sh/retrieval/access_web"
        body = (web_dir / "de-sh-114069-q-csv.body").read_bytes()
        receipt = json.loads((web_dir / "de-sh-114069-q-csv.receipt.json").read_text(encoding="utf-8"))
        expected_url = str(receipt["request_url"])
        retrieved_at = datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC)

        class _DeShReplay:
            def send(self, req):
                assert req.url == expected_url
                assert req.headers.get("Accept") == "text/csv,*/*"
                return TransportResponse(
                    content=body,
                    status_code=200,
                    retrieved_at=retrieved_at,
                    content_type="text/csv",
                    url=req.url,
                    request_parameters={},
                )

            def close(self) -> None:
                return None

        monkeypatch.setattr(discovery, "HttpClient", _DeShReplay)
        selection = rr.find(
            provider=provider,
            station="114069",
            quantity="discharge",
        )
        start, end = "2020-01-01", "2020-01-05"
    elif provider == "ee_est":
        from tests.test_ee_est_recorded_public import _response_matching_request

        class _EeEstReplay:
            def send(self, req):
                return _response_matching_request(retained_evidence_root, "em-sja8821000-q-mean-2026", req)

        monkeypatch.setattr(discovery, "HttpClient", _EeEstReplay)
        selection = rr.find(
            provider=provider,
            station="SJA8821000",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2026-01-01", "2026-01-10"
    elif provider == "ie_opw":
        from tests.test_ie_opw_retrieval_recorded import _envelope_from_capture

        replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "opw-01041-q-year-json"),))
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="01041",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        )
        start, end = "2025-07-01", "2025-07-10"
    elif provider == "is_imo":
        from rivretrieve._internal.transport import TransportResponse

        ver_dir = retained_evidence_root / "maintenance/observations/is_imo/retrieval/verification_web"
        routes: dict[str, tuple[bytes, str, datetime]] = {}
        for rcpt_path in sorted(ver_dir.glob("is-imo-ver-vhm10-v10-q-u-cmd-u-full-station-*.receipt.json")):
            rcpt = json.loads(rcpt_path.read_text("utf-8"))
            body = (ver_dir / f"{rcpt['slug']}.body").read_bytes()
            headers = rcpt["response_headers"]
            ct = next(
                (str(v) for k, v in headers.items() if str(k).lower() == "content-type"),
                "binary/octet-stream",
            )
            routes[str(rcpt["url"])] = (
                body,
                ct,
                datetime.fromisoformat(str(rcpt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC),
            )

        class _IsImoReplay:
            def send(self, req):
                body_b, ct_s, ts = routes[req.url]
                return TransportResponse(
                    content=body_b,
                    status_code=200,
                    retrieved_at=ts,
                    content_type=ct_s,
                    url=req.url,
                    request_parameters={},
                )

            def close(self) -> None:
                return None

        monkeypatch.setattr(discovery, "HttpClient", _IsImoReplay)
        selection = rr.pick(
            rr.find(provider=provider, station="V10", quantity="discharge"),
            variant="station",
        )
        start, end = "1932-09-01", "1932-09-10"
    elif provider == "it_arpae":
        from tests.test_it_arpae_recorded_public import _response_matching_request

        class _ItArpaeReplay:
            def send(self, req):
                return _response_matching_request(retained_evidence_root, "eve-11255-q-daily-2024", req)

        monkeypatch.setattr(discovery, "HttpClient", _ItArpaeReplay)
        selection = rr.pick(
            rr.find(
                provider=provider,
                station="11255",
                quantity="discharge",
                frequency="P1D",
                statistic="mean",
            ),
            variant="discharge_daily_mean",
        )
        start, end = "2024-01-01", "2024-12-31"
    elif provider == "it_piemonte":
        from tests.test_it_piemonte_recorded_public import _response_matching_request

        class _ItPiemonteReplay:
            def send(self, req):
                return _response_matching_request(retained_evidence_root, "daily-PIE-001058-900-2020", req)

        monkeypatch.setattr(discovery, "HttpClient", _ItPiemonteReplay)
        selection = rr.pick(
            rr.find(
                provider=provider,
                station="PIE-001058-900",
                quantity="discharge",
                frequency="P1D",
                statistic="mean",
            ),
            variant="discharge_daily_mean",
        )
        start, end = "2020-01-01", "2020-12-31"
    elif provider == "it_sir":
        from tests.test_it_sir_retrieval_recorded import _envelope_from_capture

        replay = ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS01004005_idro_p.csv",
                    "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
                ),
            )
        )
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="TOS01004005",
            quantity="discharge",
        )
        start, end = "2023-08-27", "2023-08-29"
    elif provider == "se_smhi":
        from tests.test_se_smhi_retrieval_recorded import _envelope_from_capture

        replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv"),))
        monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
        selection = rr.find(
            provider=provider,
            station="2357",
            quantity="discharge",
            frequency="P1D",
        )
        start, end = "2024-01-01", "2024-01-10"
    elif provider == "ch_foen":
        from tests.test_ch_foen_official_public import _official_replay

        _official_replay(monkeypatch)
        selection = rr.pick(
            rr.find(provider=provider, station="2018", quantity="discharge", frequency="PT10M"),
            variant="10MinMittel",
        )
        start, end = "2025-01-01T00:00:00", "2025-01-01T00:30:00"
    elif provider == "uk_ea":
        from tests.test_uk_ea_retrieval_evidence import FELSTED, _Replay

        web = retained_evidence_root / "maintenance/observations/uk_ea/retrieval/retrieval_web"
        monkeypatch.setattr(discovery, "HttpClient", lambda: _Replay(web))
        selection = rr.find(provider="uk_ea", station=FELSTED, quantity="discharge", frequency="P1D", statistic="mean")
        start, end = "2026-11-03", "2026-11-07T23:59:59"
    elif provider == "uk_nrfa":
        from rivretrieve._internal.transport import _SystemClock
        from tests.test_uk_nrfa_retrieval_evidence import _ExactReceiptReplay, _pair

        ret_root = retained_evidence_root / "maintenance/observations/uk_nrfa/retrieval"
        monkeypatch.setattr(_SystemClock, "utcnow", lambda self: datetime(2026, 11, 17, 12, 0, 0, tzinfo=UTC))
        monkeypatch.setattr(
            discovery, "HttpClient", lambda: _ExactReceiptReplay((_pair(ret_root, "gdf-39001-2020-01.json"),))
        )
        selection = rr.pick(rr.find(provider="uk_nrfa", station="39001"), variant="gdf")
        start = end = "2020-01-03"
    else:
        recording = read_recording(
            retained_evidence_root
            / "tests/test_data"
            / "no_nve_109.42.0_1001_1440_version-2_engine_2024-01-02.recording.json"
        )
        monkeypatch.setenv("NVE_API_KEY", "protocol-only-nve-key")
        monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport((recording,)))
        selection = rr.pick(
            rr.find(provider=provider, station="109.42.0", quantity="discharge", frequency="P1D", statistic="mean"),
            variant="2",
        )
        start = end = "2024-01-02"
    imported_selection = rr.from_bundle(rr.to_bundle(selection))
    assert rr.to_bundle(imported_selection) == rr.to_bundle(selection)
    live = rr.fetch(imported_selection, start=start, end=end, cache="refresh", receipts=True, on_issue="ignore")
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    cached = rr.fetch(imported_selection, start=start, end=end, cache="reuse", receipts=True, on_issue="ignore")
    pl_testing.assert_frame_equal(cached.data, live.data)
    assert cached.data["series_id"].n_unique() == 1
    assert cached.provenance.served_intervals
    assert cached.receipts.entries
    assert all(item.authorship is ReceiptAuthorship.STORE_EXCERPT for item in cached.receipts.entries)
    restored = rr.from_bundle(rr.to_bundle(cached))
    pl_testing.assert_frame_equal(restored.data, cached.data)
    assert restored.source_series == cached.source_series
    assert restored.outcomes == cached.outcomes
    assert restored.inventories == cached.inventories


def test_public_nve_daily_mean_excludes_published_instantaneous_version():
    broad = rr.find(provider="no_nve", station="1.46.0", quantity="stage", frequency="P1D")
    assert {item.variant for item in broad.series} == {"1", "2"}
    means = rr.pick(broad, statistic="mean")
    assert {item.variant for item in means.series} == {"1"}
    assert next(item for item in broad.series if item.variant == "2").facts[0].statistic.value == "instantaneous"
