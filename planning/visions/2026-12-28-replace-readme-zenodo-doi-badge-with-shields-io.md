# Replace README Zenodo DOI Badge with Shields.io

## Outcome and motivation

Replace the root `README.md` DOI badge image source (`https://zenodo.org/badge/DOI/10.5281/zenodo.25577404.svg`) with a Shields.io static badge (`https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue`), while keeping the badge link target pointed at the Zenodo Concept DOI (`https://doi.org/10.5281/zenodo.25577404`).

On GitHub, the Zenodo-hosted DOI badge intermittently renders as a broken image (`DOI` alt text) even though the Markdown syntax and Concept DOI are valid. Live HTTP inspection on 2026-12-28 showed why:

- `https://zenodo.org/badge/DOI/10.5281/zenodo.25577404.svg` returns `200 OK` (`image/svg+xml`), but sends `cache-control: no-cache, max-age=0`, `pragma: no-cache`, and `x-ratelimit-limit: 120`.
- Because of `no-cache`, GitHub's image proxy (`camo.githubusercontent.com`) gets `x-cache: MISS` and fetches from `zenodo.org` live on each request (observed 0.7s–2.2s Camo responses and multi-second direct stalls). When Zenodo slows down past Camo's upstream timeout or rate-limits shared Camo egress IPs (`429`), GitHub displays a broken image instead of a cached badge.
- By contrast, the three adjacent badges in `README.md` are all cacheable on `img.shields.io` (`cache-control: max-age=21600, s-maxage=21600` / 6 hours for the dynamic `PyPI version` badge; `cache-control: max-age=432000, s-maxage=432000` / 5 days for the static `Python ≥3.13` and `Documentation` badges).

Because `10.5281/zenodo.25577404` is RivRetrieve's permanent Zenodo **Concept DOI** (which always resolves to the latest release), the text displayed on the badge never changes across releases. Rendering the SVG via Shields.io removes the live Zenodo/Camo fragility, avoids losing any dynamic information, and matches the styling of the adjacent Shields.io badges.

## Settled decisions and constraints

- **Badge image URL:** Use `https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue` (no `.svg` suffix, matching the adjacent `python` and `docs` Shields.io badge URLs in `README.md`).
- **Badge link target:** Keep `https://doi.org/10.5281/zenodo.25577404` unchanged.
- **Alt text:** Keep `DOI`.
- **Expected Markdown line in `README.md`:**
  ```markdown
  [![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue)](https://doi.org/10.5281/zenodo.25577404)
  ```

## Scope boundaries

### In scope
- Update the DOI badge line in root `README.md` (currently line 6).

### Out of scope
- Do not change the Concept DOI value (`10.5281/zenodo.25577404`), the `## Citation` section of `README.md`, or `CITATION.cff`.
- Do not edit or commit `docs/index.md` (it is gitignored and generated automatically from `README.md` during docs builds).
- Do not change the other three badges (`PyPI version`, `Python ≥3.13`, `Documentation`) or any unrelated text in `README.md`.
- Do not modify Zenodo integration or repository settings.

## Repository facts

- Root `README.md` line 6 (`[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25577404.svg)](https://doi.org/10.5281/zenodo.25577404)`) was added in commit `3004dab4` (PR #1624) alongside the `## Citation` section and `CITATION.cff` Concept DOI entry.
- `README.md` is the only tracked file referencing `zenodo.org/badge`.
- `docs/hooks.py` (`on_pre_build`) copies `README.md` directly into the gitignored `docs/index.md` without rewriting external badge URLs, so updating `README.md` propagates automatically to `docs/index.md` on docs builds (and to the published documentation homepage and PyPI on the next release).
- `.github/workflows/check-docs.yml` and `.github/workflows/test.yml` trigger on pushes to `main` touching `README.md` (not on `pull_request` events). Locally, `uv run pytest tests/test_documentation.py` (or `uv run pytest --logic-only`) checks `README.md` link contracts and `docs/hooks.py` `on_pre_build` without requiring pre-built station explorer assets.
- Live verification on 2026-12-28 confirmed:
  - `https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue` returns `200 OK` with `content-type: image/svg+xml;charset=utf-8`, `cache-control: max-age=432000, s-maxage=432000`, and an SVG labeled `DOI: 10.5281/zenodo.25577404` (`#555` / `#007ec6`, `192x20`).
  - `https://doi.org/10.5281/zenodo.25577404` resolves via `302` redirects to `https://zenodo.org/records/25583297` (`200 OK`).
- This is a standalone vision with no associated GitHub issue.

## Observable evidence of success

- Root `README.md` uses the Shields.io badge URL `https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue` linked to `https://doi.org/10.5281/zenodo.25577404`, with no remaining references to `zenodo.org/badge`.
- Fetching `https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25577404-blue` returns HTTP `200` `image/svg+xml` displaying `DOI` and `10.5281/zenodo.25577404`, and `https://doi.org/10.5281/zenodo.25577404` resolves to the Zenodo record.
- No unrelated files (including `CITATION.cff` or `docs/index.md`) are modified, and local documentation tests (`uv run pytest tests/test_documentation.py`) and repository checks pass.
