"""Recorded-evidence driver/parse replay tests for Belgium (Flanders) Waterinfo HIC (``be_hic``)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest

from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    WindowEndpoint,
)
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.be_hic.annotations import (
    BE_HIC_QUALITY_SCHEMA,
    BE_HIC_TIDE_SCHEMA,
)
from rivretrieve._internal.providers.be_hic.config import config, window_declarations
from rivretrieve._internal.providers.be_hic.fetch import BeHicRequestPlanner
from rivretrieve._internal.providers.be_hic.parse import parse
from rivretrieve._internal.providers.be_hic.series import PRODUCT_SPECS, source_series
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import TRANSPORT_POLICY, HttpMethod
from tests._catalogue import catalogue_reader
from tests.test_internal_driver import _provenance

_SCOPE = "maintenance/observations/be_hic/retrieval"

_PROD_SLUGS: dict[str, tuple[str, str, datetime, datetime]] = {
    "discharge_daily_mean": (
        "prod-dem02a-discharge-daily-mean",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
    ),
    "discharge_hourly_mean": (
        "prod-dem02a-discharge-hourly-mean",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 23, 59, 59),
    ),
    "discharge_high_resolution": (
        "prod-dem02a-discharge-high-resolution",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 5, 59, 59),
    ),
    "stage_daily_mean": (
        "prod-dem02a-stage-daily-mean",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
    ),
    "stage_hourly_mean": (
        "prod-dem02a-stage-hourly-mean",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 23, 59, 59),
    ),
    "stage_high_resolution": (
        "prod-dem02a-stage-high-resolution",
        "dem02a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 5, 59, 59),
    ),
    "stage_tidal_10min": (
        "prod-zes21a-stage-tidal-10min",
        "zes21a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 23, 59, 59),
    ),
    "stage_tidal_high_low": (
        "prod-zes21a-stage-tidal-high-low",
        "zes21a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
    ),
    "stage_tidal_high": (
        "prod-zes21a-stage-tidal-high",
        "zes21a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
    ),
    "stage_tidal_low": (
        "prod-zes21a-stage-tidal-low",
        "zes21a-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
    ),
    "water_temperature_high_resolution": (
        "prod-den02a-water-temperature-high-resolution",
        "den02a-SF-1066",
        datetime(2024, 7, 1),
        datetime(2024, 7, 1, 5, 59, 59),
    ),
}

_EDGE_SLUGS: tuple[str, ...] = (
    "edge-ow023-qstuw-hr",
    "edge-zes29f-qcalc-daily",
    "edge-sintwl1-nld-stage-daily",
    "edge-dem02a-q1h-dst-spring",
    "edge-dem02a-h1h-dst-autumn",
    "edge-zes21a-hwlw-1888-null",
    "edge-maa9999-qcalc-1911",
    "edge-dem02a-qdag-1968",
    "edge-dem02a-qdag-2035-empty",
    "edge-uncat-dem02a-qdag-tslist",
    "edge-uncat-dem02a-qdag-val",
    "edge-uncat-zes21a-no-q-tslist",
    "edge-uncat-invalid-station-tslist",
    "edge-zes21a-pv10-chunk1-90d",
    "edge-zes21a-pv10-chunk2-tail",
    "edge-dem02a-q1h-chunk1-1825d",
    "edge-dem02a-q1h-chunk2-tail",
    "edge-err-tsid-999999999-500",
    "edge-err-pv-5yr-datasource-500",
)

_RECORDING_SLUGS: tuple[str, ...] = (
    *(entry[0] for entry in _PROD_SLUGS.values()),
    *_EDGE_SLUGS,
)


@dataclass(frozen=True)
class _BeHicStages:
    config: ProviderConfig = config()
    window_declarations: ProductWindowDeclarations = window_declarations()
    request_planner: BeHicRequestPlanner = BeHicRequestPlanner()
    parse = staticmethod(parse)


def _envelope_from_capture(root: Path, slug: str, *, subdir: str = "web") -> RecordingEnvelope:
    base = root / _SCOPE / subdir / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text())
    url = str(receipt["url"])
    parts = urlsplit(url)
    params = {key: vals[0] for key, vals in parse_qs(parts.query, keep_blank_values=True).items()}
    req_headers = dict(receipt.get("request_headers") or {})
    ordinary_headers = {**req_headers, "User-Agent": TRANSPORT_POLICY.user_agent}
    retrieved_raw = str(receipt.get("retrieved_at") or receipt.get("acquired_at_utc")).replace("Z", "+00:00")
    media_type = receipt.get("media_type")
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            params,
            ordinary_headers=ordinary_headers,
        ),
        content=body,
        status_code=int(str(receipt["status_code"])),
        retrieved_at=datetime.fromisoformat(retrieved_raw),
        content_type=str(media_type) if isinstance(media_type, str) and media_type else None,
    )


def _replay(root: Path) -> ReplayTransport:
    return ReplayTransport(tuple(_envelope_from_capture(root, slug) for slug in _RECORDING_SLUGS))


@pytest.mark.recorded(_SCOPE)
def test_recorded_all_11_products_replay_with_exact_catalogue_identities_and_annotations(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    replay = _replay(retained_evidence_root)
    artifact = catalogue_reader("be_hic").artifact
    pkg_series, _ = catalogue_series(artifact)
    by_pair = {(s.station_id, s.product_id): s for s in pkg_series}

    for spec in PRODUCT_SPECS:
        _, station, s_dt, e_dt = _PROD_SLUGS[spec.product_id]
        known = by_pair[(station, spec.product_id)]
        req = ObservationRequest(
            provider_id=ProviderId("be_hic"),
            stations=(station,),
            products=(ProductId(spec.product_id),),
            window=RequestedWindow(WindowEndpoint.from_datetime(s_dt), WindowEndpoint.from_datetime(e_dt)),
            known_series=(known,),
        )
        res = drive(
            req,
            _BeHicStages(),
            provenance=_provenance(req),
            receipts=ReceiptMode.INCLUDE,
            transport=replay,
            cache="bypass",
            store=StoreRoot(tmp_path / f"store-{spec.product_id}"),
        )
        assert res.issues == ()
        assert res.canonical_rows.height >= 1
        assert res.canonical_rows["time_zone"].unique().to_list() == ["+01:00"]
        assert res.canonical_rows["series_id"].unique().to_list() == [known.series_id]
        assert res.canonical_rows["facts_id"].unique().to_list() == [known.facts[0].facts_id]
        assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]
        expected_anns = (
            [BE_HIC_QUALITY_SCHEMA.schema_id, BE_HIC_TIDE_SCHEMA.schema_id]
            if spec.is_cmdtide
            else [BE_HIC_QUALITY_SCHEMA.schema_id]
        )
        assert sorted(res.annotations.observation_tables.keys()) == expected_anns


@pytest.mark.recorded(_SCOPE)
def test_recorded_edge_cases_dst_nulls_deep_history_multichunk_and_uncatalogued(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    replay = _replay(retained_evidence_root)
    artifact = catalogue_reader("be_hic").artifact
    pkg_series, _ = catalogue_series(artifact)
    by_pair = {(s.station_id, s.product_id): s for s in pkg_series}

    def _run(
        station: str,
        product_id: str,
        start_dt: datetime,
        end_dt: datetime,
        *,
        use_known: bool = True,
        ts_id_override: str | None = None,
        tag: str,
    ):
        known = (
            (
                source_series(station, product_id, ts_id=ts_id_override, origin="catalogue")
                if ts_id_override is not None
                else by_pair[(station, product_id)],
            )
            if use_known
            else ()
        )
        req = ObservationRequest(
            provider_id=ProviderId("be_hic"),
            stations=(station,),
            products=(ProductId(product_id),),
            window=RequestedWindow(WindowEndpoint.from_datetime(start_dt), WindowEndpoint.from_datetime(end_dt)),
            known_series=known,
        )
        return drive(
            req,
            _BeHicStages(),
            provenance=_provenance(req),
            receipts=ReceiptMode.OMIT,
            transport=replay,
            cache="bypass",
            store=StoreRoot(tmp_path / f"store-{tag}"),
        )

    ow = _run(
        "OW023-STRUC-1073", "discharge_high_resolution", datetime(2024, 7, 1), datetime(2024, 7, 1, 5, 59, 59), tag="ow"
    )
    assert ow.canonical_rows.height == 72

    z29 = _run("zes29f-1066", "discharge_daily_mean", datetime(2024, 7, 1), datetime(2024, 7, 3, 23, 59, 59), tag="z29")
    assert z29.canonical_rows.height == 3

    nld = _run("SINT-WL1-1060", "stage_daily_mean", datetime(2024, 7, 1), datetime(2024, 7, 3, 23, 59, 59), tag="nld")
    assert nld.canonical_rows.height == 3 and nld.canonical_rows["value"].min() > 40.0

    dst_s = _run("dem02a-1066", "discharge_hourly_mean", datetime(2024, 3, 30), datetime(2024, 4, 1, 23), tag="dsts")
    assert dst_s.canonical_rows.height == 72

    dst_a = _run("dem02a-1066", "stage_hourly_mean", datetime(2024, 10, 26), datetime(2024, 10, 28, 23), tag="dsta")
    assert dst_a.canonical_rows.height == 72

    null_1888 = _run(
        "zes21a-1066", "stage_tidal_high_low", datetime(1888, 1, 1), datetime(1888, 1, 5, 23, 59, 59), tag="1888"
    )
    assert null_1888.canonical_rows.height == 19
    assert null_1888.canonical_rows["value"].null_count() == 9
    q_table = null_1888.annotations.observation_tables[BE_HIC_QUALITY_SCHEMA.schema_id]
    assert q_table.rows.filter(pl.col("quality_code") == -1).height == 9

    hist_1911 = _run(
        "maa-9999", "discharge_daily_mean", datetime(1911, 10, 1), datetime(1911, 10, 10, 23, 59, 59), tag="1911"
    )
    assert hist_1911.canonical_rows.height == 10

    hist_1968 = _run(
        "dem02a-1066", "discharge_daily_mean", datetime(1968, 12, 30), datetime(1969, 1, 5, 23, 59, 59), tag="1968"
    )
    assert hist_1968.canonical_rows.height == 6

    empty_res = _run(
        "dem02a-1066", "discharge_daily_mean", datetime(2035, 1, 1), datetime(2035, 1, 3, 23, 59, 59), tag="empty"
    )
    assert empty_res.canonical_rows.is_empty()
    assert [o.status for o in empty_res.outcomes] == [OutcomeStatus.EMPTY]

    uncat_ok = _run(
        "dem02a-1066",
        "discharge_daily_mean",
        datetime(2024, 7, 4),
        datetime(2024, 7, 6, 23, 59, 59),
        use_known=False,
        tag="uok",
    )
    assert uncat_ok.canonical_rows.height == 3
    assert uncat_ok.canonical_rows["series_id"].unique().to_list() == [
        by_pair[("dem02a-1066", "discharge_daily_mean")].series_id
    ]

    uncat_nm = _run(
        "zes21a-1066",
        "discharge_daily_mean",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
        use_known=False,
        tag="unm",
    )
    assert [o.status for o in uncat_nm.outcomes] == [OutcomeStatus.NO_MATCH]

    uncat_inv = _run(
        "INVALID-HIC-999",
        "discharge_daily_mean",
        datetime(2024, 7, 1),
        datetime(2024, 7, 3, 23, 59, 59),
        use_known=False,
        tag="uinv",
    )
    assert [o.status for o in uncat_inv.outcomes] == [OutcomeStatus.NO_MATCH]

    chunk_90 = _run(
        "zes21a-1066", "stage_tidal_10min", datetime(2024, 1, 1), datetime(2024, 4, 2, 23, 59, 59), tag="c90"
    )
    assert chunk_90.canonical_rows.height == 13392

    chunk_1825 = _run(
        "dem02a-1066", "discharge_hourly_mean", datetime(2020, 1, 1), datetime(2025, 1, 2, 23), tag="c1825"
    )
    assert chunk_1825.canonical_rows.height == 43896

    err_500 = _run(
        "dem02a-1066",
        "discharge_daily_mean",
        datetime(2024, 7, 1),
        datetime(2024, 7, 2, 23, 59, 59),
        ts_id_override="999999999",
        tag="e500",
    )
    assert err_500.canonical_rows.is_empty()
    assert [o.status for o in err_500.outcomes] == [OutcomeStatus.FAILED]
