# Technical Specification: P3 Architecture, Helper Deduplication, Strict Typing & Full CLI Parity

- **Slice ID:** `PR 6.4`
- **Target Branch:** `master` (pending user review before push)
- **Status:** Implemented
- **Author / Date:** `icptools` / 2026-12-28

---

## 1. References & Standards

- **Maintainability & Modularity:** Single-source-of-truth helpers for ISTD pairing, duplicate parent matching, LoQ/unit scaling, and Excel workbook styling; modular workbench tabs (`app/tabs/*`) compatible with both local Streamlit and `stlite` WASM wheel packaging.
- **Type Safety:** Package-wide strict `mypy` (`disallow_untyped_defs = true`, `no_implicit_optional = true`) across `icptools` and `icptools.*`.
- **Scope Note:** Multi-language (`EN`/`ES`) report localization is intentionally omitted per user preference.

---

## 2. Public API & Module Architecture

- **`src/icptools/utils.py`**:
  - `STANDARD_ATOMIC_MASS: Dict[str, float]`
  - `assign_internal_standards(batch: Batch, is_mapping: Optional[Dict[str, str]] = None, *, overwrite: bool = True) -> Dict[str, str]`
  - `resolve_duplicate_parent(batch: Batch, sample: Sample) -> Optional[Sample]` (supports `parent_sample_id`, `ALPHA`/`BETA`, `_dup`/` dup`/`(dup)`, and `1a`/`1b` or `1-a`/`1-b` pairs)
  - `get_loq_format_and_decimals(loq_val: Optional[float]) -> Tuple[str, int]`
  - `compute_sample_loq_and_value(sample: Sample, analyte: str, instrument_loq: float, target_unit: str) -> Tuple[float, float, int]`
  - `format_loq_value(val: float, sample_loq: float, decimals: int) -> str`
- **`src/icptools/excel_styles.py`**:
  - `ExcelStyles` dataclass + `build_excel_styles() -> ExcelStyles`
  - `auto_fit_columns(ws: Any, *, formula_placeholder: str = "1234567.89", min_width: int = 13) -> None`
  - `write_qc_worksheet(wb: Any, batch: Batch, title: str = "Control de Calidad (QA-QC)", qc_limits: Optional[Any] = None) -> Any`
- **Workbench Modularization (`src/icptools/app/`)**:
  - `demos.py`: `DemoKey`, `DemoBundle`, `build_demo_dataset` (re-exported from `helpers.py` for backward compatibility).
  - `state.py`: `TAB_LABELS`, session-state initialization, recipe sync, `@st.cache_data` loaders/exporters, unsaved-edits check, and navigation helpers.
  - `tabs/`: `tab_import.py`, `tab_samples.py`, `tab_calibration.py`, `tab_curves.py`, `tab_qc.py`, `tab_results.py`, `tab_export.py`.
  - `streamlit_app.py`: lean orchestrator (~320 LOC) calling the 7 tab renderers.
- **Upgraded CLI (`src/icptools/cli.py`)**:
  - `icptools process <counts>`: adds `--generic`, `--header-row`, `--delimiter`, `--decimal`, `--layout`, `--sheet`, `--profile`, `--recipe`, `--mode`, `--high-analytes`, `--low-analytes`, `--analytes`, `--prep-groups`, `--html`, `--offline`.
  - `icptools qc <counts>`: adds `--generic`, `--prep`, `--profile`, `--recipe`, `--sheet`.
  - `icptools diagnostics <counts>`: prints structured `DiagnosticAlert` table and supports `--fail-on-error`.

---

## 3. Excel Native Formula Parity Contract

- No formula changes; refactoring shared styles and `write_qc_worksheet` preserves 100% numerical and structural parity verified via `tests/golden/test_golden_pipelines.py` (`1e-12` tolerance) and headless LibreOffice.

---

## 4. Backward Compatibility

- All existing public imports from `icptools`, `icptools.reporting`, and `icptools.app.helpers` remain intact.
- Existing CLI flags (`process`, `qc`) remain 100% backward compatible.

---

## 5. Acceptance Criteria

- [ ] Package-wide strict `mypy` passes with 0 errors across `src/icptools`.
- [ ] `tests/test_utils.py`, `tests/test_cli.py`, and updated `tests/test_wasm_build.py` pass.
- [ ] `make check` and `make build-wasm` exit `0`.
