"""Source-only checks for RivRetrieve documentation SEO and discoverability metadata."""

from __future__ import annotations

import importlib.util
import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import yaml

from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _load_hooks():
    spec = importlib.util.spec_from_file_location("docs_hooks_seo", DOCS / "hooks.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extract_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert match is not None, f"Missing YAML frontmatter in {path.relative_to(ROOT)}"
    data = yaml.safe_load(match.group(1))
    assert isinstance(data, dict), f"Invalid YAML frontmatter in {path.relative_to(ROOT)}"
    return data


def test_robots_txt_and_search_console_verification_present():
    robots = (DOCS / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots
    assert "Allow: /" in robots
    assert "Sitemap: https://rivretrieve.github.io/sitemap.xml" in robots
    # Do not disallow /assets/station-explorer/ in robots.txt; the iframe uses meta noindex instead
    # so Googlebot can still render /map/ without blocked-resource warnings.
    assert "Disallow: /assets/station-explorer" not in robots

    verification = (DOCS / "googlebd6fde478b9c1ded.html").read_text(encoding="utf-8").strip()
    assert verification == "google-site-verification: googlebd6fde478b9c1ded.html"

    explorer_html = (ROOT / "web/station-explorer/index.html").read_text(encoding="utf-8")
    assert '<meta name="robots" content="noindex" />' in explorer_html


def test_pyproject_declares_pypi_urls_and_keywords():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    urls = project["urls"]
    assert urls["Homepage"] == "https://rivretrieve.github.io/"
    assert urls["Documentation"] == "https://rivretrieve.github.io/"
    assert urls["Station Map"] == "https://rivretrieve.github.io/map/"
    assert urls["Repository"] == "https://github.com/RivRetrieve/RivRetrieve"
    assert urls["Issues"] == "https://github.com/RivRetrieve/RivRetrieve/issues"
    assert {"hydrology", "streamflow", "river discharge"} <= set(project["keywords"])


def test_readme_links_every_provider_and_core_site_entry_points():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "https://rivretrieve.github.io/map/" in readme
    assert "https://rivretrieve.github.io/providers/" in readme
    for provider_id in BUILTIN_PROVIDER_IDS:
        assert f"https://rivretrieve.github.io/providers/{provider_id}/" in readme, provider_id


def test_mkdocs_config_enables_providers_section_index():
    mkdocs_text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert 'site_url: "https://rivretrieve.github.io/"' in mkdocs_text
    assert "- navigation.indexes" in mkdocs_text
    assert "- providers/index.md" in mkdocs_text


def test_core_docs_pages_have_unique_valid_frontmatter_descriptions():
    core_pages = [
        DOCS / "usage.md",
        DOCS / "reference.md",
        DOCS / "station-metadata.md",
        DOCS / "request-policies.md",
        DOCS / "map.md",
        DOCS / "providers/index.md",
        DOCS / "examples/camels-us.md",
        DOCS / "contributing.md",
        DOCS / "development-conventions.md",
        DOCS / "architecture.md",
        DOCS / "catalogue-evidence.md",
        DOCS / "catalogue-absence.md",
        DOCS / "catalogue-provenance.md",
        DOCS / "design/observation-store-layout.md",
        DOCS / "maintenance/testing.md",
        DOCS / "maintenance/evidence.md",
    ]
    seen: dict[str, Path] = {}
    for page in core_pages:
        meta = _extract_frontmatter(page)
        desc = meta.get("description")
        assert isinstance(desc, str) and len(desc) >= 40, (page, desc)
        assert "\u2014" not in desc, f"Em dash in meta description for {page}"
        assert desc not in seen, f"Duplicate description between {page} and {seen[desc]}"
        seen[desc] = page


def test_hooks_derive_unique_clean_descriptions_for_all_providers():
    hooks = _load_hooks()
    descriptions: dict[str, str] = {}
    for provider_id in BUILTIN_PROVIDER_IDS:
        markdown = (DOCS / "providers" / f"{provider_id}.md").read_text(encoding="utf-8")
        desc = hooks._derive_provider_description(markdown, provider_id)
        assert 60 <= len(desc) <= 165, (provider_id, len(desc), desc)
        assert provider_id in desc, (provider_id, desc)
        assert "\u2014" not in desc, (provider_id, desc)
        assert "`" not in desc and "[" not in desc and "*" not in desc, (provider_id, desc)
        assert desc not in descriptions.values(), (provider_id, desc)
        descriptions[provider_id] = desc


def test_hooks_providers_overview_renders_all_providers_uncollapsed():
    hooks = _load_hooks()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    overview = hooks._build_providers_overview(readme)
    assert "<details" not in overview
    assert "../assets/coverage-map.png" in overview
    assert "See the Argentine provider guides" not in overview
    for provider_id in BUILTIN_PROVIDER_IDS:
        assert f"({provider_id}.md)" in overview, provider_id


def test_hooks_json_ld_and_unlisted_maintenance_noindex():
    hooks = _load_hooks()
    config = {"site_url": "https://rivretrieve.github.io/", "site_description": "Test"}

    home = SimpleNamespace(
        is_homepage=True,
        canonical_url="https://rivretrieve.github.io/",
        title="Home",
        meta={"description": "Homepage summary"},
        file=SimpleNamespace(src_path="index.md"),
        parent=None,
        ancestors=[],
    )
    home_scripts = [json.loads(s) for s in hooks._build_json_ld_scripts(home, config)]
    assert [s["@type"] for s in home_scripts] == ["SoftwareSourceCode"]
    assert home_scripts[0]["codeRepository"] == "https://github.com/RivRetrieve/RivRetrieve"
    assert home_scripts[0]["image"] == "https://rivretrieve.github.io/assets/social-card.png"
    assert "https://pypi.org/project/rivretrieve/" in home_scripts[0]["sameAs"]
    assert len(home_scripts[0]["author"]) >= 4

    map_page = SimpleNamespace(
        is_homepage=False,
        canonical_url="https://rivretrieve.github.io/map/",
        title="Station Map",
        meta={"title": "Global River Gauge Station Map", "description": "Interactive map"},
        file=SimpleNamespace(src_path="map.md"),
        parent=None,
        ancestors=[],
    )
    map_scripts = [json.loads(s) for s in hooks._build_json_ld_scripts(map_page, config)]
    assert [s["@type"] for s in map_scripts] == ["WebApplication", "BreadcrumbList"]

    provider_page = SimpleNamespace(
        is_homepage=False,
        canonical_url="https://rivretrieve.github.io/providers/us_usgs/",
        title="United States (USGS)",
        meta={"description": "USGS guide"},
        file=SimpleNamespace(src_path="providers/us_usgs.md"),
        parent=SimpleNamespace(title="Providers"),
        ancestors=[SimpleNamespace(title="Providers")],
    )
    provider_scripts = [json.loads(s) for s in hooks._build_json_ld_scripts(provider_page, config)]
    assert [s["@type"] for s in provider_scripts] == ["BreadcrumbList"]
    assert [item["name"] for item in provider_scripts[0]["itemListElement"]] == [
        "RivRetrieve",
        "Providers",
        "United States (USGS)",
    ]

    unlisted = SimpleNamespace(
        is_homepage=False,
        canonical_url="https://rivretrieve.github.io/maintenance/provider-ports/",
        title="Provider ports",
        meta={},
        file=SimpleNamespace(src_path="maintenance/provider-ports.md"),
        parent=None,
        ancestors=[],
    )
    assert hooks._is_unlisted_maintenance_page(unlisted) is True
    assert hooks._build_json_ld_scripts(unlisted, config) == []

    listed = SimpleNamespace(
        is_homepage=False,
        canonical_url="https://rivretrieve.github.io/maintenance/testing/",
        title="Choosing Useful Tests",
        meta={"description": "Testing guide"},
        file=SimpleNamespace(src_path="maintenance/testing.md"),
        parent=SimpleNamespace(title="Development"),
        ancestors=[SimpleNamespace(title="Development")],
    )
    assert hooks._is_unlisted_maintenance_page(listed) is False
    assert [json.loads(s)["@type"] for s in hooks._build_json_ld_scripts(listed, config)] == ["BreadcrumbList"]
