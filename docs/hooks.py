"""MkDocs build hooks for RivRetrieve documentation.

Automatically:
1. Syncs the root README.md into docs/index.md, adjusting internal links and adding frontmatter.
2. Populates docs/providers/index.md from README.md so the provider directory never drifts.
3. Derives factual per-page meta descriptions for provider guides when not explicitly set.
4. Marks unlisted maintenance pages noindex and attaches JSON-LD structured data.
5. Requires the prepared station explorer app and catalogue assets.
6. Automatically fixes and resolves relative markdown links:
   - External repo files (src/, tests/, maintenance/, .env) become GitHub blob links.
   - Cross-references to README.md become proper relative paths to index.md.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = REPO_ROOT / "docs"
README_PATH = REPO_ROOT / "README.md"
INDEX_MD_PATH = DOCS_DIR / "index.md"
CITATION_PATH = REPO_ROOT / "CITATION.cff"
SITE_URL = "https://rivretrieve.github.io/"
GITHUB_REPO_URL = "https://github.com/RivRetrieve/RivRetrieve"
GITHUB_REPO_BLOB = f"{GITHUB_REPO_URL}/blob/main"
PYPI_URL = "https://pypi.org/project/rivretrieve/"
PROVIDERS_OVERVIEW_MARKER = "<!-- rivretrieve:providers-overview -->"
MAP_STATS_MARKER = "<!-- rivretrieve:map-stats -->"
MAP_SUMMARY_MARKER = "<!-- rivretrieve:map-summary -->"
DEFAULT_SITE_DESCRIPTION = (
    "Open-source Python package for finding and downloading river discharge, stage, and "
    "water temperature observations from national and regional agencies worldwide."
)

_PROVIDER_ROW_RE = re.compile(
    r"^\|\s*(?P<country>[^|]+?)\s*\|\s*(?P<agency>[^|]+?)\s*\|\s*`(?P<provider>[^`]+)`\s*\|\s*(?P<stations>[\d,]+)\s*\|\s*(?P<access>[^|]+?)\s*\|$",
    re.MULTILINE,
)


def _strip_markdown(text: str) -> str:
    """Remove inline markdown formatting for plain-text metadata fields."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"[*_]+", "", text)
    return " ".join(text.split())


def _truncate_description(text: str, max_length: int = 165) -> str:
    """Keep meta descriptions concise without splitting words mid-token."""
    clean = " ".join(text.split())
    if len(clean) <= max_length:
        return clean
    clipped = clean[: max_length - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{clipped}."


def _readme_provider_stats(readme_text: str) -> tuple[int, int, int]:
    """Return (provider_count, country_count, total_stations) parsed from README.md."""
    matches = list(_PROVIDER_ROW_RE.finditer(readme_text))
    if not matches:
        return (0, 0, 0)
    countries = {m.group("country").strip() for m in matches}
    total_stations = sum(int(m.group("stations").replace(",", "")) for m in matches)
    return (len(matches), len(countries), total_stations)


def _build_homepage_description(readme_text: str) -> str:
    """Build a factual homepage meta description reflecting current README coverage."""
    providers, countries, stations = _readme_provider_stats(readme_text)
    if providers and countries and stations:
        return (
            f"Download river discharge, stage, and water temperature observations in Python "
            f"from {providers} providers across {countries} countries ({stations:,} gauges)."
        )
    return DEFAULT_SITE_DESCRIPTION


def _build_providers_overview(readme_text: str) -> str:
    """Build the uncollapsed /providers/ overview markdown from README.md."""
    providers, countries, stations = _readme_provider_stats(readme_text)
    intro = (
        f"RivRetrieve currently retrieves observations from {providers} national and regional "
        f"providers across {countries} countries ({stations:,} catalogued river gauges). "
        "Select any agency below for station coverage, quantities, credentials, request policies, "
        "and data reuse terms."
        if providers
        else "Select a provider below for station coverage, quantities, credentials, and reuse terms."
    )

    provider_block_match = re.search(
        r"<details>\s*<summary>Providers and access</summary>\s*(.+?)\s*</details>",
        readme_text,
        re.DOTALL,
    )
    coming_soon_match = re.search(
        r"<details>\s*<summary>Countries coming soon</summary>\s*(.+?)\s*</details>",
        readme_text,
        re.DOTALL,
    )

    sections = [
        intro,
        "",
        "![Countries with implemented providers in solid green and countries coming soon in orange stripes.](../assets/coverage-map.png)",
        "",
        "*Boundaries: [Natural Earth](https://www.naturalearthdata.com/). Their depiction implies no position on territorial status.*",
        "",
        "## Supported providers",
        "",
    ]

    if provider_block_match:
        provider_block = provider_block_match.group(1).strip()
        table_lines = [line for line in provider_block.splitlines() if line.startswith("|")]
        if table_lines:
            table_md = "\n".join(table_lines)
            # Turn absolute provider guide links into relative links inside docs/providers/.
            table_md = re.sub(
                r"https://rivretrieve\.github\.io/providers/([a-z0-9_]+)/",
                r"\1.md",
                table_md,
            )
            sections.append(table_md)
            sections.append("")
            sections.append(
                "Station counts show gauges with supported series in the packaged catalogues, "
                "not guaranteed current data availability. See each provider page for network "
                "scope, credentials, and reuse terms."
            )
            sections.append("")

    if coming_soon_match:
        sections.extend(
            [
                "## Countries coming soon",
                "",
                coming_soon_match.group(1).strip(),
                "",
            ]
        )

    sections.append(
        "Know a data source we are missing? Suggest it in a "
        f"[GitHub issue]({GITHUB_REPO_URL}/issues) with source links and access details."
    )
    return "\n".join(sections)


def _derive_provider_description(markdown: str, provider_id: str) -> str:
    """Derive a concise, factual meta description from a provider guide's heading and summary table."""
    h1_match = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
    heading = _strip_markdown(h1_match.group(1)) if h1_match else provider_id

    rows: dict[str, str] = {}
    for line in markdown.splitlines():
        if line.startswith("|") and not line.startswith("|---") and not line.startswith("| |"):
            parts = [cell.strip() for cell in line.strip("|").split("|")]
            if len(parts) == 2 and parts[0]:
                rows.setdefault(parts[0], _strip_markdown(parts[1]))
        elif rows and not line.startswith("|"):
            break

    raw_quantities = rows.get("Quantities") or rows.get("Variables") or "river observations"
    # Keep only the primary phrase before any parenthetical note or semicolon.
    quantities = re.split(r"[;(]", raw_quantities, maxsplit=1)[0].strip().rstrip(".")
    quantities = quantities[0].lower() + quantities[1:] if quantities else "river observations"

    raw_stations = (
        rows.get("Stations in the catalogue") or rows.get("Selectable stations") or rows.get("Stations") or ""
    )
    count_match = re.search(r"\b(\d{1,3}(?:,\d{3})*|\d+)\b", raw_stations)
    detail = f"{provider_id}; {count_match.group(1)} catalogued gauges" if count_match else provider_id

    return _truncate_description(f"Download {quantities} data from {heading} in Python with RivRetrieve ({detail}).")


def _load_citation_authors_and_doi() -> tuple[list[dict[str, str]], str | None]:
    """Read author metadata and Zenodo DOI from CITATION.cff if available."""
    if not CITATION_PATH.is_file():
        return ([], None)
    data = yaml.safe_load(CITATION_PATH.read_text(encoding="utf-8")) or {}
    authors: list[dict[str, str]] = []
    for entry in data.get("authors", []):
        given = entry.get("given-names", "").strip()
        family = entry.get("family-names", "").strip()
        name = f"{given} {family}".strip()
        if not name:
            continue
        person: dict[str, str] = {"@type": "Person", "name": name}
        if entry.get("orcid"):
            person["sameAs"] = entry["orcid"]
        authors.append(person)
    doi_url: str | None = None
    for identifier in data.get("identifiers", []):
        if identifier.get("type") == "doi" and identifier.get("value"):
            doi_url = f"https://doi.org/{identifier['value']}"
            break
    return (authors, doi_url)


def _serialize_json_ld(payload: dict) -> str:
    """Serialize a JSON-LD dict safely for embedding inside an HTML <script> tag."""
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def _is_unlisted_maintenance_page(page) -> bool:
    """Return True for docs/maintenance/ pages that are not linked in site navigation."""
    src_path = page.file.src_path.replace("\\", "/")
    return src_path.startswith("maintenance/") and page.parent is None and not page.ancestors


def _build_json_ld_scripts(page, config: dict) -> list[str]:
    """Build serialized JSON-LD structured data payloads for the given page."""
    if _is_unlisted_maintenance_page(page):
        return []

    site_url = config.get("site_url") or SITE_URL
    if not site_url.endswith("/"):
        site_url += "/"
    canonical = page.canonical_url or site_url
    description = (page.meta or {}).get("description") or config.get("site_description") or DEFAULT_SITE_DESCRIPTION
    src_path = page.file.src_path.replace("\\", "/")

    if page.is_homepage:
        authors, doi_url = _load_citation_authors_and_doi()
        same_as = [GITHUB_REPO_URL, PYPI_URL]
        if doi_url:
            same_as.append(doi_url)
        software: dict = {
            "@context": "https://schema.org",
            "@type": "SoftwareSourceCode",
            "name": "RivRetrieve",
            "description": description,
            "url": site_url,
            "codeRepository": GITHUB_REPO_URL,
            "downloadUrl": PYPI_URL,
            "sameAs": same_as,
            "license": "https://opensource.org/licenses/MIT",
            "programmingLanguage": "Python",
            "image": f"{site_url}assets/social-card.png",
        }
        if authors:
            software["author"] = authors
        return [_serialize_json_ld(software)]

    scripts: list[str] = []

    if src_path == "map.md":
        scripts.append(
            _serialize_json_ld(
                {
                    "@context": "https://schema.org",
                    "@type": "WebApplication",
                    "name": "RivRetrieve Interactive Station Map",
                    "description": description,
                    "url": canonical,
                    "applicationCategory": "ScienceApplication",
                    "operatingSystem": "Any",
                    "isAccessibleForFree": True,
                    "image": f"{site_url}assets/social-card.png",
                }
            )
        )

    breadcrumbs: list[dict] = [{"@type": "ListItem", "position": 1, "name": "RivRetrieve", "item": site_url}]
    if src_path.startswith("providers/") and src_path != "providers/index.md":
        breadcrumbs.append(
            {
                "@type": "ListItem",
                "position": 2,
                "name": "Providers",
                "item": f"{site_url}providers/",
            }
        )
    page_title = (page.meta or {}).get("title") or page.title or src_path
    breadcrumbs.append(
        {
            "@type": "ListItem",
            "position": len(breadcrumbs) + 1,
            "name": str(page_title),
            "item": canonical,
        }
    )
    scripts.append(
        _serialize_json_ld(
            {
                "@context": "https://schema.org",
                "@type": "BreadcrumbList",
                "itemListElement": breadcrumbs,
            }
        )
    )
    return scripts


def on_pre_build(config: dict) -> None:
    """Invoked before building the docs site."""
    # Check committed factual tables before any build preparation writes files.
    subprocess.run([sys.executable, str(REPO_ROOT / "scripts/generate_reference.py"), "--check"], check=True)
    subprocess.run([sys.executable, str(REPO_ROOT / "docs/scripts/metadata_fields.py"), "--check"], check=True)

    app = DOCS_DIR / "assets" / "station-explorer"
    missing = [name for name in ("index.html", "catalogue.json") if not (app / name).is_file()]
    if missing:
        raise RuntimeError(
            f"Station explorer assets are missing: {', '.join(missing)}. "
            "Follow docs/maintenance/station-explorer-preview.md to export the catalogue "
            "and build the frontend before building or serving the documentation."
        )

    coverage_map = DOCS_DIR / "assets" / "coverage-map.png"
    social_card = DOCS_DIR / "assets" / "social-card.png"
    missing_maps = [path.name for path in (coverage_map, social_card) if not path.is_file()]
    if missing_maps:
        raise RuntimeError(
            f"Coverage map asset is missing: {', '.join(f'docs/assets/{name}' for name in missing_maps)}. "
            "Run `uv run python docs/scripts/coverage_map.py --out docs/assets/coverage-map.png` "
            "before building or serving the documentation."
        )

    # 1. Sync README.md to docs/index.md
    if README_PATH.is_file():
        raw_readme = README_PATH.read_text(encoding="utf-8")
        content = raw_readme

        # Replace links pointing to docs/ subpaths: (docs/foo.md) -> (foo.md)
        content = re.sub(r"\((?:\./)?docs/([^)#\s]+)", r"(\1", content)

        # Replace LICENSE link
        content = re.sub(
            r"\[LICENSE\]\(LICENSE\)",
            f"[LICENSE]({GITHUB_REPO_BLOB}/LICENSE)",
            content,
        )

        # Add link to interactive map and use the locally generated coverage map
        map_note = (
            '\n\n!!! tip "Interactive Station Explorer"\n'
            "    Looking for specific gauges? Explore the available stations worldwide on our "
            "[**Interactive Station Map**](map.md).\n"
        )
        content = content.replace(
            "![Countries with implemented providers in solid green and countries coming soon in orange stripes; implemented providers are listed in the table below.](https://rivretrieve.github.io/assets/coverage-map.png)",
            "![Countries with implemented providers in solid green and countries coming soon in orange stripes; implemented providers are listed in the table below.](assets/coverage-map.png)"
            + map_note,
        )

        # Rewrite internal rivretrieve.github.io provider links to relative paths for instant nav and strict checks
        content = re.sub(
            r"\(https://rivretrieve\.github\.io/providers/([a-z0-9_]+)/(#[^)\s]*)?\)",
            lambda m: f"(providers/{m.group(1)}.md{m.group(2) or ''})",
            content,
        )
        content = content.replace("(https://rivretrieve.github.io/providers/)", "(providers/index.md)")
        content = content.replace("(https://rivretrieve.github.io/map/)", "(map.md)")

        # Ensure <details> tags include markdown="1" so Python-Markdown parses inner tables/markdown
        content = re.sub(r"<details(?![^>]*markdown=)>", r'<details markdown="1">', content)

        homepage_description = _build_homepage_description(raw_readme)
        frontmatter = f"---\ndescription: {json.dumps(homepage_description)}\n---\n\n"
        INDEX_MD_PATH.write_text(frontmatter + content, encoding="utf-8")


def on_page_markdown(markdown: str, page, config: dict, files) -> str:
    """Populate generated overview pages, derive provider descriptions, and rewrite relative links."""
    page_src_path = page.file.src_path.replace("\\", "/")

    if page_src_path == "providers/index.md" and PROVIDERS_OVERVIEW_MARKER in markdown and README_PATH.is_file():
        readme_text = README_PATH.read_text(encoding="utf-8")
        markdown = markdown.replace(PROVIDERS_OVERVIEW_MARKER, _build_providers_overview(readme_text))
        providers, countries, stations = _readme_provider_stats(readme_text)
        if providers and countries and stations:
            page.meta["description"] = (
                f"Browse all {providers} national and regional river data providers in RivRetrieve "
                f"across {countries} countries ({stations:,} catalogued gauges) with access guides."
            )

    if page_src_path == "map.md" and README_PATH.is_file():
        readme_text = README_PATH.read_text(encoding="utf-8")
        providers, countries, stations = _readme_provider_stats(readme_text)
        if providers and countries and stations:
            markdown = markdown.replace(
                MAP_STATS_MARKER,
                f"{providers} providers · {countries} countries · {stations:,} catalogued gauges",
            )
            markdown = markdown.replace(
                MAP_SUMMARY_MARKER,
                (
                    f"Explore {stations:,} catalogued river gauging stations from {providers} "
                    f"national and regional providers across {countries} countries. "
                    "Supported agencies include USGS (United States), ANA (Brazil), BoM (Australia), "
                    "ECCC (Canada), Hub'Eau and HydroPortail (France), Environment Agency and NRFA "
                    "(United Kingdom), NVE (Norway), Syke (Finland), and national or regional "
                    "services across Europe, South America, Asia, and Africa."
                ),
            )
            page.meta["description"] = (
                f"Interactive map of {stations:,} river discharge, stage, and water temperature "
                f"gauging stations across {providers} providers in {countries} countries with RivRetrieve."
            )
        else:
            markdown = markdown.replace(MAP_STATS_MARKER, "Global river gauging stations")
            markdown = markdown.replace(
                MAP_SUMMARY_MARKER,
                "Explore catalogued river gauging stations from national and regional providers worldwide.",
            )

    if (
        page_src_path.startswith("providers/")
        and page_src_path != "providers/index.md"
        and not page.meta.get("description")
    ):
        provider_id = Path(page_src_path).stem
        page.meta["description"] = _derive_provider_description(markdown, provider_id)

    current_doc_path = DOCS_DIR / page.file.src_path
    current_dir = current_doc_path.parent

    def replacer(match: re.Match) -> str:
        text = match.group(1)
        href = match.group(2).strip()

        # Preserve web links, anchors, mailto, etc.
        if href.startswith(("http://", "https://", "mailto:", "#", "javascript:")):
            return match.group(0)

        url_target, sep, anchor = href.partition("#")
        if not url_target:
            return match.group(0)

        # Strip any formatting/attributes like {:target="_blank"}
        attr = ""
        if "}" in anchor:
            anchor_part, brace, rest = anchor.partition("{")
            anchor = anchor_part.strip()
            attr = "{" + rest

        try:
            resolved = (current_dir / url_target).resolve()
        except Exception:
            return match.group(0)

        # 1. External files outside docs/ or excluded provider_ports directory
        if (resolved.is_relative_to(REPO_ROOT) and not resolved.is_relative_to(DOCS_DIR)) or (
            resolved.is_relative_to(DOCS_DIR / "provider_ports")
        ):
            rel_root = resolved.relative_to(REPO_ROOT).as_posix()
            url_type = "tree" if resolved.is_dir() else "blob"
            new_url = f"{GITHUB_REPO_URL}/{url_type}/main/{rel_root}"
            if anchor:
                new_url += f"#{anchor}"
            return f"[{text}]({new_url}{attr})"

        # 2. Links to README.md (or docs/README.md) -> target docs/index.md
        if resolved in (REPO_ROOT / "README.md", DOCS_DIR / "README.md"):
            target_path = DOCS_DIR / "index.md"
            rel_path = os.path.relpath(target_path, current_dir).replace("\\", "/")
            if anchor == "providers":
                anchor = "river-data-and-where-to-find-them"
            new_url = rel_path + (f"#{anchor}" if anchor else "")
            return f"[{text}]({new_url}{attr})"

        # 3. If target is inside docs, normalize relative path
        if resolved.is_relative_to(DOCS_DIR):
            rel_path = os.path.relpath(resolved, current_dir).replace("\\", "/")
            new_url = rel_path + (f"#{anchor}" if anchor else "")
            return f"[{text}]({new_url}{attr})"

        return match.group(0)

    # Replace markdown link patterns: [text](href)
    pattern = re.compile(r"\[([^\]]+)\]\(([^)\s]+(?:\s+[^)]+)?)\)")
    markdown = pattern.sub(replacer, markdown)

    # Ensure <details> tags allow nested markdown parsing
    return re.sub(r"<details(?![^>]*markdown=)>", r'<details markdown="1">', markdown)


def on_page_context(context: dict, page, config: dict, nav) -> dict:
    """Attach robots directives and JSON-LD structured data before template rendering."""
    if _is_unlisted_maintenance_page(page):
        page.meta["robots"] = "noindex"
    page.meta["json_ld_scripts"] = _build_json_ld_scripts(page, config)
    return context
