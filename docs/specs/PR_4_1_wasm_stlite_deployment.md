# Technical Specification: Zero-Install `stlite` WASM Browser Bundle & GitHub Pages CI

- **Slice ID:** `PR 4.1`
- **Target Branch:** `master` (slice `feat/wasm-stlite-deploy`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **Client-Side Privacy / ISO/IEC 17025:** Executes the full Python + `icptools` + Streamlit stack inside Pyodide WebAssembly (`@stlite/browser@1.13.0`) so raw laboratory data never leaves the analyst's browser.
- **Deployment Target:** Static GitHub Pages bundle built automatically via `.github/workflows/pages.yml`.

---

## 2. Mathematical Formulation & Unit Conventions

- Zero calculation changes; the exact packaged `icptools` wheel runs unmodified in Pyodide.

---

## 3. Excel Native Formula Parity Contract

- The WASM workbench exports identical live native Excel formula workbooks (`.xlsx`) via `openpyxl` in memory.

---

## 4. Public API & Data Model Contract

- `web/index.html`: `@stlite/browser@1.13.0` shell with Light/Dark boot banner mounting `streamlit_app.py`, `.streamlit/config.toml`, and `wheels/icptools-*.whl` with `__BUILD_ID__` cache-busting.
- `scripts/build_wasm_site.py`: `build_site(output_dir: Path, wheel_dir: Path, skip_build: bool = False) -> Path` and CLI entry point.
- `.github/workflows/pages.yml`: builds `_site/` on pushes to `master` and deploys to GitHub Pages.

---

## 5. Edge Cases, Guards & Diagnostics

- Wheel packaging check confirms both `icptools/templates/report.html` and `icptools/app/assets/theme.toml` are embedded inside `icptools-*.whl`.
- `.nojekyll` is written into `_site/` so GitHub Pages serves `.streamlit/config.toml` without Jekyll filtering.
- `_site/` is added to `.gitignore`.

---

## 6. Golden Reference Example

- `tests/test_wasm_build.py` invokes `build_site()` into `tmp_path`, asserts zero leftover template placeholders, verifies all required bundle files, and inspects the wheel ZIP contents.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive packaging/deployment tooling; zero impact on library APIs or `tests/golden/`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `web/index.html`, `scripts/build_wasm_site.py`, and `.github/workflows/pages.yml` created.
- [x] `.gitignore` ignores `_site/` and `README.md` documents the workbench and WASM build.
- [x] `tests/test_wasm_build.py`, `make check`, and `make build-wasm` pass with 0 errors.
