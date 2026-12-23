# Technical Specification: 6-Tab Interactive Streamlit ICP-MS/OES Workbench (`icptools-app`)

- **Slice ID:** `PR 3.2`
- **Target Branch:** `master` (slice `feat/streamlit-workbench`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.5, §7.7, §7.11):** Guided analyst workflow with non-destructive exclusions, live native Excel formula export, reproducible `RunRecipe.toml`, and co-locatable `process_run.py`.
- **Visual Identity:** Cobalt/Navy dual-mode Light/Dark theme (`#1D4ED8` / `#F8FAFC` / `#0F172A` light; `#3B82F6` / `#0F172A` / `#1E293B` dark) matching `isotools`.

---

## 2. Mathematical Formulation & Unit Conventions

- Zero new mathematical estimators inside `streamlit_app.py`; all computation delegates to `icptools.app.helpers`, `RunRecipe`, `Processor`, `QCEvaluator`, and `run_diagnostics`.

---

## 3. Excel Native Formula Parity Contract

- Tab 5 exports live native Excel formula workbooks (`standard`, `split_dilution`, or `multidilution`) with optional QA/QC worksheet directly via `export_workbook_bytes`.

---

## 4. Public API & Data Model Contract

- `pyproject.toml`: optional `[project.optional-dependencies].app = ["streamlit>=1.50.0"]`, `streamlit` in `[dependency-groups].dev`, console script `icptools-app = "icptools.app.cli:main"`, `package-data` includes `icptools.app` `assets/*.toml`.
- `src/icptools/app/cli.py`: launches `streamlit run streamlit_app.py` with packaged Cobalt/Navy theme fallback.
- `src/icptools/app/streamlit_app.py`: landing page, persistent context bar, 6 lazy tabs (`st.tabs(..., key="active_tab", on_change="rerun")`), `@st.cache_data` caching, and Previous/Next guided navigation.

---

## 5. Edge Cases, Guards & Diagnostics

- Missing `streamlit` in minimal installs exits cleanly from `icptools-app` with install instructions.
- Widget keys are never mutated after instantiation (`_pending_tab` / `_pending_toast` applied at top of script before rendering).
- All interactive tables preserve native Python scalar types for PyArrow/WASM compatibility.

---

## 6. Golden Reference Example

- `tests/test_app_smoke.py` verifies landing page, guided Next/Previous navigation, Home reset, all 3 built-in demos across all 6 tabs, and Tab 5 `recipe.toml` preview/downloads via `streamlit.testing.v1.AppTest`.

---

## 7. Backward Compatibility & Deprecation Plan

- Streamlit remains an optional extra (`icptools[app]`); core `import icptools` never imports `streamlit`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `pyproject.toml`, `Makefile`, theme configs, `cli.py`, and `streamlit_app.py` implemented.
- [x] `tests/test_app_smoke.py` and `uv lock --check && make check` pass with 0 errors.
