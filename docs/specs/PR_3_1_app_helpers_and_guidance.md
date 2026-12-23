# Technical Specification: Pure-Python Workbench Helpers, Demos & Guidance

- **Slice ID:** `PR 3.1`
- **Target Branch:** `master` (slice `feat/app-helpers-and-guidance`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.5, §7.7, §7.11):** Non-destructive sample/calibration triage, contextual QA/QC action cues, and reproducible export dispatchers.
- **Architectural Separation:** Zero `streamlit` dependency inside `helpers.py` and `guidance.py` so all UI logic is unit-testable in headless CI and Pyodide/WASM.

---

## 2. Mathematical Formulation & Unit Conventions

- Delegates all fitting, ISTD correction, blank subtraction, dilution, and dry-weight math to `Batch`, `Processor`, `CalibrationModel`, `estimate_instrumental_lod_loq`, and `run_diagnostics`.
- All instrumental LoQs remain in $\mu\text{g/L}$; liquid client views report in $\mu\text{g/L}$ or $\text{mg/L}$; solid client views report in $\text{mg/kg}$ dry weight.

---

## 3. Excel Native Formula Parity Contract

- `export_workbook_bytes(batch, recipe)` dispatches directly to `export_excel_formula_bytes`, `export_split_dilution_bytes`, or `export_multidilution_bytes`, preserving live native Excel formulas as the primary deliverable.

---

## 4. Public API & Data Model Contract

Strictly typed (`disallow_untyped_defs = true`, `no_implicit_optional = true`) under `src/icptools/app/`:
- `helpers.py`: `DemoBundle`, `load_batch_from_bytes`, `build_demo_dataset`, `evaluate_istd_cue`, `evaluate_calibration_cue`, `evaluate_overrange_cue`, `build_samples_editor_df`, `extract_sample_overrides_from_df`, `build_calibration_points_df`, `build_client_preview_df`, `suggest_loqs_from_blanks`, `export_workbook_bytes`, `export_html_bytes`, `export_script_text`.
- `guidance.py`: `AUTHOR_NAME`, `AUTHOR_EMAIL`, `GITHUB_*`, `FIELD_HELP`, `WEIGHTING_DESCRIPTIONS`, `REPORT_MODE_DESCRIPTIONS`, `WORKFLOW_STEPS`, `DEMO_CARDS_META`, `EXPECTED_FILES_GUIDE`, `GLOSSARY_ENTRIES`, `build_starter_prep_csv_bytes`, `build_starter_generic_csv_bytes`, `build_export_readiness_summary`.

---

## 5. Edge Cases, Guards & Diagnostics

- Demo datasets are generated purely in memory (zero filesystem dependencies for WASM compatibility).
- `load_batch_from_bytes` falls back gracefully to worksheet `0` if a requested sheet name does not exist in the uploaded workbook.
- All DataFrames returned to Streamlit use native Python scalars (`str`, `float`, `bool`) to prevent PyArrow/WASM serialization errors.

---

## 6. Golden Reference Example

- All three demo bundles (`water_split_dilution`, `soil_digestion`, `mixed_standard_mix`) round-trip through `load_batch_from_bytes` $\rightarrow$ `recipe.apply_to_batch` $\rightarrow$ Excel/HTML/`process_run.py` exports without error.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive module under `src/icptools/app/`; zero impact on existing core APIs or `tests/golden/`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `src/icptools/app/__init__.py`, `helpers.py`, and `guidance.py` implemented with strict `mypy` and zero `streamlit` import.
- [x] `tests/test_app_helpers.py` and `make check` pass with 0 errors.
