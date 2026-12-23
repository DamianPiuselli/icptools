# Technical Specification: Standalone Interactive HTML Report (`Plotly` + `Jinja2`)

- **Slice ID:** `PR 2.2`
- **Target Branch:** `master` (slice `feat/html-reporting`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.8):** Clear, traceable analytical reporting with QA/QC verification, calibration diagnostics, and analyst audit notes.
- **Design System Parity:** Matches the Cobalt/Navy Light/Dark theme (`#1D4ED8` / `#F8FAFC` / `#0F172A` light; `#3B82F6` / `#0F172A` / `#1E293B` dark) used in `isotools`.

---

## 2. Mathematical Formulation & Unit Conventions

- Delegates all calculations to `Processor`, `CalibrationModel`, `QCEvaluator`, and `run_diagnostics`.
- Client results apply dynamic sample LoQ qualification:
  - Liquid: $\text{LoQ}_{\text{sample}} = \text{LoQ}_{\text{inst}} \times \text{DF}$ (divided by $1000$ for $\text{mg/L}$).
  - Solid (dry weight): $\text{LoQ}_{\text{sample}} = \frac{\text{LoQ}_{\text{inst}} \times (\text{Vol [mL]} / 1000) \times \text{DF}}{\text{Mass}_{\text{wet}} \times (1 - \%\text{Humidity} / 100)}$.
- Values `< LoQ_sample` render as neutral `"< X.XX"` badges; unknowns with `instrument_concentrations[a] > model.max_std_conc` display an amber over-range flag.

---

## 3. Excel Native Formula Parity Contract

- HTML reports are a **companion visualization and dashboard** to the live Excel formula workbook (which remains the primary auditable deliverable). Numerical values use the exact same unit and LoQ formulas.

---

## 4. Public API & Data Model Contract

- `pyproject.toml`: add `plotly>=5.18.0`, `jinja2>=3.1.0`, `pillow>=9.0.0`, and `[tool.setuptools.package-data]` `"icptools" = ["templates/*.html"]`.
- `src/icptools/reporting_html.py`:
  - `build_calibration_figure(processor: Processor, analyte: str, max_re_pct: float = 15.0) -> go.Figure`
  - `build_istd_stability_figure(batch: Batch, is_limits: Tuple[float, float] = (70.0, 120.0)) -> go.Figure`
  - `build_qc_summary_figure(qc_df: pd.DataFrame) -> go.Figure`
  - `render_html_report(batch, processor, *, report_title=None, lab_name=..., logo_path=None, instrument_loqs=None, unit=None, analytes=None, is_limits=(70.0, 120.0), notes=None, offline=False) -> str`
  - `export_html_report(batch, processor, output_path, **kwargs) -> Path`
  - `export_html_report_bytes(batch, processor, **kwargs) -> bytes`
- Exported from `src/icptools/__init__.py`.

---

## 5. Edge Cases, Guards & Diagnostics

- Template loaded via `importlib.resources.files("icptools").joinpath("templates")` with Jinja2 `autoescape=True` (works inside wheels and Pyodide/WASM).
- Empty batches, missing ISTDs, failed calibration fits, or empty QA/QC DataFrames render clean placeholder Plotly figures instead of raising exceptions.
- Missing/invalid `logo_path` is skipped gracefully.

---

## 6. Golden Reference Example

- Verified with both `offline=False` (CDN Plotly tag) and `offline=True` (embedded Plotly JS, no external `cdn.plot.ly` script tag, > 500 KB) on batches containing `< LoQ`, over-range, QC PASS/FAIL, and diagnostic alerts.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive module and template; zero impact on existing Excel exporters or `tests/golden/`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `pyproject.toml` updated and `uv sync --dev` completed.
- [x] `src/icptools/templates/report.html` and `src/icptools/reporting_html.py` implemented.
- [x] Exported from `src/icptools/__init__.py`.
- [x] `tests/test_html_reporting.py` and `uv lock --check && make check` pass with 0 errors.
