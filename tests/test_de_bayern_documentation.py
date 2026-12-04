"""Germany (Bavaria) GKD Bayern documentation checks over a retained recorded response."""

from __future__ import annotations

import io
import json
import re
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.transport import TransportRequest, TransportResponse

ROOT = Path(__file__).resolve().parents[1]
_SCOPE = "maintenance/observations/de_bayern/retrieval"
_VERBATIM_HEADER = "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"


@pytest.mark.recorded(_SCOPE)
def test_de_bayern_page_example_matches_recorded_response(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    page = (ROOT / "docs/providers/de_bayern.md").read_text(encoding="utf-8")
    assert _VERBATIM_HEADER in page
    blocks = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.S)
    assert len(blocks) == page.count("```python") == 1

    base = retained_evidence_root / _SCOPE / "verification_web" / "docs-daily-q-16005701-202406"
    body = base.with_suffix(".body").read_bytes()
    rcpt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    source = urlsplit(str(rcpt["url"]))
    expected_params = {k: v[0] for k, v in parse_qs(source.query, keep_blank_values=True).items()}

    class _ExactDocReplay:
        def send(self, request: TransportRequest) -> TransportResponse:
            actual_params = {str(k): str(v) for k, v in (request.params or {}).items() if v is not None}
            assert request.url == f"{source.scheme}://{source.netloc}{source.path}"
            assert actual_params == expected_params
            return TransportResponse(
                content=body,
                status_code=int(rcpt["http_status"]),
                retrieved_at=datetime.fromisoformat(str(rcpt["retrieved_at"])),
                content_type="text/html; charset=UTF-8",
                url=request.url,
                request_parameters=actual_params,
            )

    monkeypatch.setattr(discovery, "HttpClient", lambda: _ExactDocReplay())
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    namespace: dict[str, object] = {}
    for index, (code, expected) in enumerate(blocks, 1):
        output = io.StringIO()
        with redirect_stdout(output):
            exec(compile(code, f"de_bayern.md:block-{index}", "exec"), namespace)
        assert output.getvalue() == expected, index


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_de_bayern_page_catalogue_count_units_header_and_index() -> None:
    page = (ROOT / "docs/providers/de_bayern.md").read_text(encoding="utf-8")
    assert _VERBATIM_HEADER in page
    assert "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de" in page
    assert len(rr.find(provider="de_bayern").locations) == 593
    candidates = rr.series(rr.find(provider="de_bayern", station="16005701"))
    rows = candidates.select("quantity", "source_unit", "unit").unique().rows()
    assert ("discharge", "m³/s", "m3/s") in rows
    assert ("stage", "cm", "m") in rows
    assert ("temperature", "°C", "degC") in rows
    assert "providers/de_bayern.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/de_bayern.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "providers/de_bayern.md" in (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
