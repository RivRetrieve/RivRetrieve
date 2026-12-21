# Update Station Explorer Vite for Security Alert #96

- **Type:** Standalone vision (no associated GitHub issue)
- **Target alert:** [GitHub Dependabot Alert #96](https://github.com/RivRetrieve/RivRetrieve/security/dependabot/96) (`GHSA-p4f5-76q4-ffq7` / `CVE-2026-140097`, critical)

## Problem and Desired Outcome

GitHub flags an open critical Dependabot alert (#96) on `vite@7.3.7` in `web/station-explorer/package-lock.json` (`GHSA-p4f5-76q4-ffq7` / `CVE-2026-140097`: unescaped `__vite-browser-external:` and `__vite-optional-peer-dep:` virtual module IDs permit remote code execution when the Vite dev server is explicitly exposed to the network via `--host` or `server.host`).

In the same lockfile, `npm audit` also reports one moderate transitive finding on `semver@6.3.1` (`GHSA-rfgr-cjwv-66j6`: ReDoS in range parsing, vulnerable range `>= 6.0.0, < 6.3.2`), which GitHub auto-dismissed as Dependabot Alert #95.

**Desired outcome:** Patch `vite` within the Vite 7 line to resolve Dependabot Alert #96 (`>= 7.3.8, < 8.0.0`), raise the manifest lower bound so lockfile-less installs cannot resolve a vulnerable Vite 7 release, and bring `npm audit` to `0` vulnerabilities by updating transitive `semver` to a patched `6.x` release (`>= 6.3.2, < 7.0.0`) with minimal lockfile churn.

## Verified Repository Facts

Facts verified on `main` (`196f785b`):

- `web/station-explorer/package.json` declares devDependencies `"vite": "^7.2.0"`, `"@vitejs/plugin-react": "^5.1.0"`, and `"vitest": "^5.0.3"`.
- `web/station-explorer/package-lock.json` (`lockfileVersion: 3`, all `"resolved"` URLs under `https://registry.npmjs.org/`) locks:
  - `vite` at `7.3.7` (vulnerable range `>= 7.0.0, < 7.3.8`; first patched Vite 7 release: `7.3.8`).
  - `@vitejs/plugin-react` at `5.2.0` (peerDep `vite: "^4.2.0 || ^5.0.0 || ^6.0.0 || ^7.0.0 || ^8.0.0"`; note the manifest lower bound `5.1.0` declares a Vite peer range through `^7.0.0`).
  - `vitest` at `5.0.3` (peerDep `vite: "^6.4.0 || ^7.0.0 || ^8.0.0"`) and `@vitest/mocker` at `5.0.3` (peerDep `vite: "^6.0.0 || ^7.0.0 || ^8.0.0"`).
  - `semver` at `6.3.1` (transitive via `@vitejs/plugin-react@5.2.0` -> `@babel/core@7.29.7` and `@babel/helper-compilation-targets@7.29.7`, both requiring `"semver": "^6.3.1"`; patched in `6.3.2`).
- `web/station-explorer/playwright.config.ts` launches the Vite dev server bound to `127.0.0.1:5174` (loopback only, not exposed to the network). `vite` is a `devDependency` used for the documentation station explorer and is not shipped in the Python package.
- `.github/workflows/check-docs.yml` (on push to `main` touching `web/**`) and `.github/workflows/publish-pypi.yml` (during docs deployment) run on Node 22 with `npm --prefix web/station-explorer ci` and `npm --prefix web/station-explorer run build` (`tsc --noEmit && vite build`). The build output directory `docs/assets/station-explorer/` is gitignored.
- No other open Dependabot or code-scanning alerts exist on the repository at `196f785b`.

## Settled Decisions

1. **Stay on Vite 7 (`7.3.8`, or a later patched `7.x` if superseded) rather than migrating to Vite 8.**
   - Vite 8 introduces a major bundler transition (Rolldown) and would widen risk beyond a targeted security patch. Both `@vitejs/plugin-react` (`^5.1.0` / locked `5.2.0`) and `vitest` (`5.0.3`) already support Vite `7.3.8` without major upgrades.
2. **Raise the `vite` floor in `web/station-explorer/package.json` from `"^7.2.0"` to `"^7.3.8"` (or the chosen patched `7.x` release).**
   - Prevents fresh installs without the lockfile from resolving a vulnerable `7.x` version while keeping the range within Vite 7.
3. **Perform a minimal targeted lockfile update in `web/station-explorer/package-lock.json`.**
   - Update only the root `""` devDependency constraint for `vite` (`"^7.3.8"`, or the chosen patched `7.x`), `node_modules/vite` (`7.3.7` -> `7.3.8` or later patched `7.x`), and transitive `node_modules/semver` (`6.3.1` -> `6.3.2` or later patched `6.x`), plus any direct dependency change strictly required by the patched `vite` release (if any), with zero unrelated dependency churn and all resolved URLs kept on `https://registry.npmjs.org/`.

## Scope Boundaries and Exclusions

- **In scope:**
  - `web/station-explorer/package.json` (raising the `"vite"` devDependency range to `"^7.3.8"` or a later patched `7.x` release).
  - `web/station-explorer/package-lock.json` (updating `vite` to `7.3.8` or later patched `7.x`, root `vite` constraint to match, and transitive `semver` to `6.3.2` or later patched `6.x`).
- **Explicitly out of scope:**
  - Migrating to Vite 8 or upgrading `@vitejs/plugin-react` to a new major version.
  - Updating unrelated npm packages or any Python dependencies (`pyproject.toml`, `uv.lock`).
  - Changing application code, `vite.config.ts`, `vitest.config.ts`, `playwright.config.ts`, or `.github/workflows/check-docs.yml`.
  - Committing gitignored build output under `docs/assets/station-explorer/`.

## Constraints and Open Implementation Choices

- Keep `lockfileVersion: 3` and keep every `"resolved"` URL on `https://registry.npmjs.org/`.
- Preserve compatibility with Node 22 (used by `.github/workflows/check-docs.yml`).
- **Open to the implementing agent:** Exact npm command used (for example `npm audit fix` vs. targeted install) as long as the lockfile diff contains only the intended changes and passes `npm ci`.

## Externally Observable Evidence of Success

1. `web/station-explorer/package.json` specifies `"vite": "^7.3.8"` (or a later patched `7.x`, floor `>= 7.3.8`, within Vite 7).
2. `web/station-explorer/package-lock.json` keeps `lockfileVersion: 3`, resolves `vite` to `7.3.8` (or a patched `>= 7.3.8, < 8.0.0` release if superseded) and `semver` to `6.3.2` (or `>= 6.3.2, < 7.0.0`), keeps all `"resolved"` URLs on `https://registry.npmjs.org/`, and changes no unrelated packages.
3. `npm --prefix web/station-explorer ci` exits `0`.
4. `npm --prefix web/station-explorer audit` reports `found 0 vulnerabilities`.
5. `npm --prefix web/station-explorer ls vite semver` shows clean deduplicated resolution with no unmet or invalid peer dependencies.
6. `npm --prefix web/station-explorer run test` passes (10 test files, 48 tests).
7. `npm --prefix web/station-explorer run build` (`tsc --noEmit && vite build`) succeeds using Vite `7.3.8` (or the chosen patched `7.x` release).
8. `npm --prefix web/station-explorer run test:browser` passes with `0` failures (3 tests in `tests/docs.spec.ts` skip when `DOCS_URL` is unset, matching the baseline).
9. After the implementation PR merges to `main`, Dependabot Alert #96 resolves and `.github/workflows/check-docs.yml` passes.
