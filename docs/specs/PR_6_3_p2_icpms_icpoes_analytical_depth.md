# Technical Specification: P2 ICP-MS / ICP-OES Analytical Depth

- **Slice ID:** `PR 6.3`
- **Target Branch:** `master` (pending user review before push)
- **Status:** Implemented
- **Author / Date:** `icptools` / 2026-12-28

---

## 1. References & Standards

- **ISO/IEC 17025:2017:** Non-destructive rejection audit trail (§7.5), acquisition timestamp traceability, and spectral/polyatomic interference verification (§7.6, §7.7).
- **ICP-MS / ICP-OES Practice:** Multi-isotope (`Fe56`/`Fe57`) and multi-gas (`No Gas`/`He`/`H2`) comparison for polyatomic interferences (`ArO+`, `ArCl+`, `CaO+`), and multi-wavelength (`Fe 238.204`/`Fe 259.940`) / dual-view (`Axial`/`Radial`) ICP-OES long-format exports (Agilent ICP Expert, Thermo iTEVA/Qtegra, PerkinElmer Syngistix).

---

## 2. Mathematical Formulation & Unit Conventions

- **Multi-Line Interference % Difference:**
  For an element $E$ with calibrated instrument concentrations $\{c_1, \dots, c_k\}$ across $k \ge 2$ lines in sample $s$ (positive concentrations only):
  $$\%\text{Diff} = \frac{\max(c) - \min(c)}{\frac{1}{2}(\max(c) + \min(c))} \times 100$$
  Flagged as `"INTERFERENCE?"` when $\%\text{Diff} > \text{threshold}$ (default `15.0%`).
- **Log–Log Calibration Visualization:**
  Displays strictly positive standards ($x > 0, y > 0$) and geometric grid $x \in [\min x_+, \max x_+]$ with $\hat{y} = m x + b > 0$ on log–log axes, plus log-$x$ `%RE` residuals.

---

## 3. Excel Native Formula Parity Contract

- No changes to existing Excel formula templates; `apply_preferred_lines` populates `RunRecipe.analytes` so Excel and HTML reports emit only the analyst's chosen interference-free isotope/wavelength per element while preserving full formula parity.

---

## 4. Public API & Data Model Contract

- `models.py`:
  - `Analyte.view_mode: Optional[str] = None` (e.g., `"Axial"`, `"Radial"`).
  - `Sample.acq_datetime: Optional[str] = None` (ISO-formatted or raw acquisition timestamp string).
- `parsers/agilent.py`:
  - `_open_excel_source`: falls back to sheet `0` when default `sheet_name="Sheet1"` is absent.
  - `parse_agilent_counts`: imports `Rjct=True` rows non-destructively (`excluded=True`, `exclusion_reason="Rejected in MassHunter"`) and stores `Acq. Date-Time` in `sample.acq_datetime`.
- `parsers/generic.py`:
  - `is_long_format_table(df, *, decimal=".") -> bool`
  - `parse_generic_counts(..., layout: Literal["auto", "wide", "long"] = "auto")` auto-detects and pivots long-format ICP-OES/MS exports (`Sample`, `Element/Wavelength`, `View/Mode`, `Intensity`, `%RSD`, `Acq. Date-Time`).
  - `infer_generic_column_mapping` includes `"layout": "long" | "wide"`.
- `reporting_html.py`:
  - `build_calibration_figure(..., log_scale=False, show_unknowns=False, batch=None)`
  - `build_istd_stability_figure` includes `acq_datetime` in hover text when present.
  - `build_line_comparison_figure(batch, element, *, streamlit_theme=False) -> go.Figure`
- `app/helpers.py`:
  - `get_multiline_elements(batch) -> Dict[str, List[str]]`
  - `build_line_comparison_df(batch, processor, *, max_diff_pct=15.0) -> pd.DataFrame`
  - `apply_preferred_lines(batch, preferred_by_element) -> List[str]`
  - `build_samples_editor_df` includes read-only `"Acq. Date-Time"` when populated.
- `app/streamlit_app.py`:
  - Tab 0 shows long-format auto-pivot banner and `View Mode` in detected analytes table.
  - Tab 1 displays read-only `Acq. Date-Time` when present.
  - Tab 3 adds **Flagged only**, **Prev / Next analyte**, **Log–Log axes**, and **Overlay unknowns**.
  - Tab 5 renders **Multi-Isotope / Multi-Wavelength Interference Comparison** + preferred-line selector when multi-line elements exist.

---

## 5. Edge Cases, Guards & Diagnostics

- Wide-format CSV/Excel files with ≥ 1 wide analyte column are never misclassified as long-format.
- Log–log mode safely omits `x <= 0` or `y <= 0` points (e.g., calibration blank `x = 0`).
- `Rjct=True` rows are excluded from calibration, QC, diagnostics, and reports via `Sample.excluded = True`.

---

## 6. Golden Reference Example

- Long-format ICP-OES CSV with `Fe 238.204` (`Axial`), `Fe 259.940` (`Radial`), and `Y 371.029 (ISTD)` pivots into a `Batch` with `raw_intensities`, `raw_rsds`, `view_mode`, and `acq_datetime`.
- Multi-line comparison with `Fe56_He = 45.0 ug/L` and `Fe56_NoGas = 90.0 ug/L` yields `Max %Diff = 66.7%` and `Status = "INTERFERENCE?"`.

---

## 7. Backward Compatibility & Deprecation Plan

- All new fields and keyword arguments are optional with backward-compatible defaults.
- `tests/golden/` snapshots remain untouched within `1e-12`.

---

## 8. Acceptance Criteria

- [ ] Strict `mypy` passes on `diagnostics`, `profiles`, `app`.
- [ ] Unit tests cover Agilent `Rjct`/`acq_datetime`/sheet fallback, long-format ICP-OES parsing, multi-line interference comparison, log–log/unknown overlay, and Streamlit `AppTest` smoke.
- [ ] `make check` and `make build-wasm` exit `0`.
