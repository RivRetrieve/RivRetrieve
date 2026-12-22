"""Italy (Tuscany) Regione Toscana SIR documentation checks over packaged catalogues and retained captures."""

from __future__ import annotations

import ast
import io
import re
import socket
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import ReplayTransport
from tests.test_it_sir_retrieval_recorded import _envelope_from_capture

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/it_sir.md"
_SCOPE = "maintenance/observations/it_sir/retrieval"


def test_it_sir_page_prose_and_offline_discovery(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Italy (Tuscany, SIR) offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    assert " -- " not in page
    for forbidden in (
        "product_id",
        "result.outcomes",
        "minimum_interval_seconds",
        "max_in_flight",
        "discharge_daily",
        "stage_daily",
        "stage_daily_historical",
        "`gc`",
        "sentinels masked",
        "sentinels to `null`",
    ):
        assert forbidden not in page
    assert "0.0" in page
    assert "verbatim" in page.lower()
    assert (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |" in page
    )

    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 2

    tree = ast.parse(blocks[0])
    fetch_index = next(
        index
        for index, statement in enumerate(tree.body)
        if isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "fetch"
    )
    namespace: dict[str, object] = {}
    exec(
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "it_sir.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "it_sir.md:inspect", "exec"), namespace)
    assert namespace["series_table"].height == 2
    assert namespace["station_info"].height == 1


@pytest.mark.recorded(_SCOPE)
def test_it_sir_page_example_matches_retained_capture(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    envelope = _envelope_from_capture(
        retained_evidence_root,
        "access",
        "samples/TOS01004005_idro_p.csv",
        "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport((envelope,)))

    page = PAGE.read_text(encoding="utf-8")
    py_block = re.findall(r"```python\n(.*?)```", page, re.DOTALL)[0]
    expected_out = re.findall(r"```text\n(.*?)```", page, re.DOTALL)[0]

    buf = io.StringIO()
    with redirect_stdout(buf):
        exec(compile(py_block, "it_sir.md:example", "exec"), {})
    assert buf.getvalue() == expected_out
