"""documentation examples : MarkdownPythonBlocks × PublicAPI → ExecutableContracts."""

import ast
import re
import runpy
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import rivretrieve as rr

ROOT = Path(__file__).resolve().parents[1]


def python_blocks(path: Path) -> list[str]:
    return re.findall(r"```python\n(.*?)```", path.read_text(), re.DOTALL)


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_camels_example_selects_documented_gauges_without_network(monkeypatch, capsys):
    def refuse_network(*args, **kwargs):
        raise AssertionError("Offline selection must not retrieve observations")

    monkeypatch.setattr(rr, "fetch", refuse_network)
    block = python_blocks(ROOT / "docs/examples/camels-us.md")[0]
    tree = ast.parse(block)
    fetch_index = next(
        index
        for index, statement in enumerate(tree.body)
        if isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "fetch"
    )
    scope = {}
    exec(compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "camels-us.md", "exec"), scope)
    expected = pl.DataFrame(
        {
            "provider_id": ["usgs_nwis"] * 3,
            "station_id": ["01013500", "01022500", "01030500"],
            "product_id": ["discharge_daily_mean"] * 3,
        }
    )
    assert_frame_equal(rr.as_frame(scope["camels"]).select(expected.columns), expected)


PAGES = [
    "README.md",
    "docs/README.md",
    "docs/usage.md",
    "docs/architecture.md",
    "docs/reference.md",
    "docs/examples/camels-us.md",
    "docs/request-policies.md",
    "docs/station-metadata.md",
    "docs/catalogue-evidence.md",
    "docs/maintenance/evidence.md",
    "docs/catalogue-provenance.md",
    "docs/catalogue-absence.md",
    "docs/design/observation-store-layout.md",
    "docs/development-conventions.md",
    "docs/contributing.md",
    "docs/maintenance/testing.md",
    "docs/maintenance/station-explorer-preview.md",
    "CONTEXT.md",
]


def test_documentation_local_links_and_python_syntax():
    pages = [*PAGES, *(str(path.relative_to(ROOT)) for path in (ROOT / "docs/providers").glob("*.md"))]
    for name in pages:
        path = ROOT / name
        text = path.read_text()
        for block in python_blocks(path):
            ast.parse(block)
        for destination in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
            if "://" in destination or destination.startswith("mailto:"):
                continue
            local, _, fragment = destination.partition("#")
            target = (path.parent / local).resolve() if local else path
            assert target.exists(), (name, destination)
            if fragment and target.suffix == ".md":
                content = target.read_text()
                if target == ROOT / "docs/reference.md":
                    content += (ROOT / "docs/_generated/reference-tables.md").read_text()
                headings = re.findall(r"^#{1,6} (.+)$", content, re.MULTILINE)
                anchors = [re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings]
                assert fragment in anchors, (name, destination, anchors)


def test_readme_links_work_outside_the_repository():
    text = (ROOT / "README.md").read_text()
    destinations = re.findall(r"\]\(([^)]+)\)", text)
    relative = [destination for destination in destinations if not destination.startswith(("https://", "mailto:", "#"))]
    assert relative == [], f"PyPI needs absolute README links: {relative}"


def test_documentation_home_keeps_interactive_map_link(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("documentation_hooks", ROOT / "docs/hooks.py")
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    monkeypatch.setattr(hooks, "INDEX_MD_PATH", tmp_path / "index.md")
    monkeypatch.setattr(hooks, "DOCS_DIR", tmp_path)
    app = tmp_path / "assets/station-explorer"
    app.mkdir(parents=True)
    (app / "index.html").write_text("<html></html>")
    (app / "catalogue.json").write_text("{}")
    (tmp_path / "assets/coverage-map.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    commands = []
    monkeypatch.setattr(hooks.subprocess, "run", lambda command, **kwargs: commands.append(command))
    hooks.on_pre_build({})
    assert len(commands) == 2
    assert Path(commands[0][1]).name == "generate_reference.py"
    assert commands[0][-1] == "--check"
    assert Path(commands[1][1]).name == "metadata_fields.py"
    assert commands[1][-1] == "--check"
    home = hooks.INDEX_MD_PATH.read_text()
    assert "[**Interactive Station Map**](map.md)" in home
    assert "](assets/coverage-map.png)" in home
    assert "https://rivretrieve.github.io/assets/coverage-map.png" not in home


@pytest.mark.parametrize("missing", ["index.html", "catalogue.json"])
def test_documentation_requires_prepared_station_explorer(tmp_path, monkeypatch, missing):
    import importlib.util

    spec = importlib.util.spec_from_file_location("documentation_hooks", ROOT / "docs/hooks.py")
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    monkeypatch.setattr(hooks, "DOCS_DIR", tmp_path)
    monkeypatch.setattr(hooks, "INDEX_MD_PATH", tmp_path / "index.md")
    monkeypatch.setattr(hooks.subprocess, "run", lambda *args, **kwargs: None)
    app = tmp_path / "assets/station-explorer"
    app.mkdir(parents=True)
    for name in {"index.html", "catalogue.json"} - {missing}:
        (app / name).write_text("synthetic prepared asset")
    with pytest.raises(RuntimeError, match="station-explorer-preview") as error:
        hooks.on_pre_build({})
    assert missing in str(error.value)


def test_documentation_requires_generated_coverage_map(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("documentation_hooks", ROOT / "docs/hooks.py")
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    monkeypatch.setattr(hooks, "DOCS_DIR", tmp_path)
    monkeypatch.setattr(hooks, "INDEX_MD_PATH", tmp_path / "index.md")
    monkeypatch.setattr(hooks.subprocess, "run", lambda *args, **kwargs: None)
    app = tmp_path / "assets/station-explorer"
    app.mkdir(parents=True)
    (app / "index.html").write_text("<html></html>")
    (app / "catalogue.json").write_text("{}")
    with pytest.raises(RuntimeError, match=r"coverage-map\.png"):
        hooks.on_pre_build({})


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_generated_reference_is_current():
    namespace = runpy.run_path(str(ROOT / "scripts/generate_reference.py"))
    assert (ROOT / "docs/_generated/reference-tables.md").read_text() == namespace["render_tables"]()


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_station_metadata_examples_match_documented_output(capsys):
    scope = {}
    for index, block in enumerate(python_blocks(ROOT / "docs/station-metadata.md"), start=1):
        expected = "".join(line[2:] + "\n" for line in block.splitlines() if line.startswith("# "))
        exec(compile(block, f"station-metadata.md:block-{index}", "exec"), scope)
        assert capsys.readouterr().out == expected, f"Metadata example {index} output changed"


def test_generated_service_policies_table_is_current():
    namespace = runpy.run_path(str(ROOT / "scripts/generate_reference.py"))
    start = namespace["SERVICE_POLICIES_START"]
    end = namespace["SERVICE_POLICIES_END"]
    text = (ROOT / "docs/request-policies.md").read_text(encoding="utf-8")
    assert start in text and end in text
    section = text.split(start, 1)[1].split(end, 1)[0].strip() + "\n"
    assert section == namespace["render_service_policies_table"]()


def test_service_policies_generator_surfaces_all_services_bounds_and_drift(tmp_path):
    from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
    from rivretrieve._internal.providers.registration import load_manifest
    from rivretrieve._internal.request_policy import AuthTier, RequestPolicy, resolve_service_policy

    namespace = runpy.run_path(str(ROOT / "scripts/generate_reference.py"))
    table = namespace["render_service_policies_table"]()
    data_rows = [line for line in table.splitlines() if line.startswith("| [`")]
    assert len(data_rows) == 38
    for provider_id in BUILTIN_PROVIDER_IDS:
        assert f"[`{provider_id}`](providers/{provider_id}.md)" in table

    rows_by_key = {}
    for row in data_rows:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        rows_by_key[(cells[1].strip("`"), cells[2])] = cells

    assert "page max 10,000 (publisher)" in rows_by_key[("ch_foen.bafu_graphql", "public")][6]
    assert "500 / 5 min" in rows_by_key[("ch_foen.bafu_graphql", "public")][7]
    assert "page max 20,000 (publisher)" in rows_by_key[("ee_est.keskkonnaandmed", "public")][6]
    assert "page 2,500 (publisher max 20,000)" in rows_by_key[("fr_hubeau.api", "public")][6]
    assert "page 500 (correctness)" in rows_by_key[("fi_syke.odata", "public")][6]
    assert "window 366 d (publisher)" in rows_by_key[("br_ana.hidroweb", "keyed")][6]
    assert rows_by_key[("pe_senamhi.api", "public")][4] == "1 s (publisher)"
    assert rows_by_key[("pe_senamhi.api", "public")][5] == "1 (publisher)"
    assert "page 50,000 (publisher)" in rows_by_key[("usgs_nwis.waterdata", "anonymous")][6]
    assert "unpublished per IP (publisher)" in rows_by_key[("usgs_nwis.waterdata", "anonymous")][7]
    assert "page 50,000 (publisher)" in rows_by_key[("usgs_nwis.waterdata", "keyed")][6]
    assert "1,000 / h per account" in rows_by_key[("usgs_nwis.waterdata", "keyed")][7]

    with pytest.raises(ValueError, match="marker"):
        namespace["update_marked_section"](
            "no markers here",
            namespace["SERVICE_POLICIES_START"],
            namespace["SERVICE_POLICIES_END"],
            table,
        )

    ref_copy = tmp_path / "reference-tables.md"
    pol_copy = tmp_path / "request-policies.md"
    ref_copy.write_text(namespace["render_tables"](), encoding="utf-8")
    pol_copy.write_text(
        f"{namespace['SERVICE_POLICIES_START']}\n{table}{namespace['SERVICE_POLICIES_END']}\n",
        encoding="utf-8",
    )
    namespace["sync_reference_files"](ref_copy, pol_copy, check=True)

    pol_copy.write_text(
        f"{namespace['SERVICE_POLICIES_START']}\n| drifted |\n{namespace['SERVICE_POLICIES_END']}\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit):
        namespace["sync_reference_files"](ref_copy, pol_copy, check=True)

    pol_copy.write_text(
        f"{namespace['SERVICE_POLICIES_START']}\n{table}{namespace['SERVICE_POLICIES_END']}\n",
        encoding="utf-8",
    )
    ref_copy.write_text("drifted\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        namespace["sync_reference_files"](ref_copy, pol_copy, check=True)

    first_declared = load_manifest(BUILTIN_PROVIDER_IDS)[0]
    first_policy = first_declared.declaration.service_policies[0]
    divergent = resolve_service_policy(
        first_policy,
        provider_ids=(first_declared.provider_id,),
        auth_tier=AuthTier.PUBLIC,
        caller_policy=RequestPolicy(timeout_seconds=15.0),
        env={},
        dotenv={},
    )
    with pytest.raises(ValueError, match="timeout_seconds"):
        namespace["validate_uniform_transport_defaults"]([divergent])


def test_provider_pages_document_request_policy_consistently():
    from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS

    for provider_id in BUILTIN_PROVIDER_IDS:
        path = ROOT / "docs/providers" / f"{provider_id}.md"
        assert path.is_file(), f"Missing provider page: {path}"
        text = path.read_text(encoding="utf-8")
        assert "../usage.md#request-policies-and-rate-limits" not in text, provider_id

        table_lines = []
        in_table = False
        for line in text.splitlines():
            if line.startswith("|"):
                in_table = True
                table_lines.append(line)
            elif in_table:
                break

        policy_rows = [line for line in table_lines if line.startswith("| Request policy |")]
        assert len(policy_rows) == 1, (provider_id, policy_rows)
        row = policy_rows[0]
        assert f'`rr.policy("{provider_id}")`' in row, (provider_id, row)
        assert "](../request-policies.md#policies-by-provider)" in row, (provider_id, row)


def test_request_policies_examples_match_documented_output(capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("RIVRETRIEVE_MAX_QUOTA_WAIT", raising=False)
    monkeypatch.delenv("RIVRETRIEVE_MAX_IN_FLIGHT", raising=False)
    monkeypatch.chdir(tmp_path)
    scope = {}
    for index, block in enumerate(python_blocks(ROOT / "docs/request-policies.md"), start=1):
        expected = "".join(line[2:] + "\n" for line in block.splitlines() if line.startswith("# "))
        exec(compile(block, f"request-policies.md:block-{index}", "exec"), scope)
        assert capsys.readouterr().out == expected, f"Request policies example {index} output changed"


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_metadata_fields_check_detects_clean_drifted_and_missing_markers(tmp_path):
    namespace = runpy.run_path(str(ROOT / "docs/scripts/metadata_fields.py"))
    start = namespace["START"]
    end = namespace["END"]
    sync_page = namespace["sync_page"]
    generated = namespace["table"]()

    sync_page(ROOT / "docs/station-metadata.md", check=True)

    page_copy = tmp_path / "station-metadata.md"
    page_copy.write_text(f"Header\n\n{start}\n{generated}\n{end}\n\nFooter\n", encoding="utf-8")
    sync_page(page_copy, check=True)

    page_copy.write_text(f"Header\n\n{start}\n| drifted |\n{end}\n\nFooter\n", encoding="utf-8")
    with pytest.raises(SystemExit) as drifted:
        sync_page(page_copy, check=True)
    assert drifted.value.code != 0
    assert "--write" in str(drifted.value)

    for malformed in (
        f"Header\n{generated}\n{end}\n",
        f"Header\n{start}\n{generated}\n",
        f"Header\n{end}\n{generated}\n{start}\n",
        f"{start}\n{start}\n{generated}\n{end}\n",
    ):
        page_copy.write_text(malformed, encoding="utf-8")
        with pytest.raises(SystemExit) as bad_markers:
            sync_page(page_copy, check=True)
        assert bad_markers.value.code != 0
        assert "marker" in str(bad_markers.value).lower()

    with pytest.raises(SystemExit) as missing:
        sync_page(tmp_path / "does-not-exist.md", check=True)
    assert missing.value.code != 0


def test_metadata_fields_cli_check_and_mutual_exclusion():
    script = str(ROOT / "docs/scripts/metadata_fields.py")
    checked = subprocess.run([sys.executable, script, "--check"], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr

    conflict = subprocess.run([sys.executable, script, "--check", "--write"], capture_output=True, text=True)
    assert conflict.returncode != 0
