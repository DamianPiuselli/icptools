# Technical Specification: TOML `LabProfile`, `RunRecipe`, Built-in `StandardMix` Catalog & `process_run.py` Generator

- **Slice ID:** `PR 2.1`
- **Target Branch:** `master` (slice `feat/profiles-and-recipes`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.5, §7.11):** Reproducible processing records (`RunRecipe`), reusable laboratory method configuration (`LabProfile`), and co-located executable provenance scripts (`process_run.py`).

---

## 2. Mathematical Formulation & Unit Conventions

- No new mathematical estimator is introduced; `RunRecipe.apply_to_batch()` delegates deterministically to `Batch`, `StandardMix`, and `Processor`.
- All `StandardMix` stock concentrations are stored in **$\text{mg/L}$** (scaled relative to `reference_element` when applying nominal levels), and all `default_loqs` / `instrument_loqs` are in **$\mu\text{g/L}$**.

---

## 3. Excel Native Formula Parity Contract

- Replaying a `RunRecipe` on a `Batch` produces identical `Processor` fits, concentrations (`1e-12` tolerance), and Excel formula workbooks (honoring `default_weighting`, `analyte_weightings`, `excluded_samples`, `excluded_cal_points`, `client_name`, and `report_mode`).

---

## 4. Public API & Data Model Contract

Strictly typed package `src/icptools/profiles/` (`disallow_untyped_defs = true`, `no_implicit_optional = true`):
- `standards_mixes.py`: `BUILTIN_STANDARD_MIXES`, `get_standard_mix(name, custom_mixes=None)`.
- `profile.py`: `QCLimits`, `LabProfile` (`from_toml_text`, `from_toml`, `to_toml`, `save_toml`, `apply_istd_preferences`).
- `recipe.py`: `SampleOverride`, `RunRecipe` (`to_toml`, `save_toml`, `from_toml_text`, `from_toml`, `apply_to_batch`, `from_batch`, `generate_python_script`).
- Exported from `icptools.profiles` and `icptools`.

---

## 5. Edge Cases, Guards & Diagnostics

- Empty `[lab].name` raises `ValueError`.
- Invalid `default_weighting`, `analyte_weightings` entry, `parser_mode`, or `report_mode` raises `ValueError`.
- TOML keys containing spaces, dots, or special characters are safely double-quoted via `json.dumps`.
- `tomllib` (Python 3.11+) falls back cleanly to `tomli` (Python 3.10).

---

## 6. Golden Reference Example

- Capturing and replaying a `RunRecipe` on `examples/environmental_water_study/` yields identical calibration slopes, intercepts, $R^2$, and final concentrations to `1e-12`.
- `generate_python_script()` passes `ast.parse()` and executes cleanly in a temporary directory.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive module under `src/icptools/profiles/`; zero changes to existing `v0.1.0` modules or `tests/golden/`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `standards_mixes.py`, `profile.py`, `recipe.py`, and `__init__.py` implemented with strict `mypy`.
- [x] Exported from `src/icptools/__init__.py`.
- [x] `tests/test_profiles_and_recipes.py` and `make check` pass with 0 errors.
