# Technical Specification: Weighted Calibration (`1/x`, `1/x^2`, `blank_offset`), Regression Diagnostics & Native Excel WLS Parity

- **Slice ID:** `PR 1.1`
- **Target Branch:** `master` (slice `feat/weighted-calibration-parity`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.6, §7.7, §7.11):** Validation of calibration models, regression residual verification, and traceable spreadsheets.
- **US EPA 6020B / 200.8:** ICP-MS weighted linear calibration across multi-decade dynamic ranges, %RE back-calculated calibrator checks, and blank-based LoD/LoQ estimation.

---

## 2. Mathematical Formulation & Unit Conventions

- **Unit Invariants:** Calibration abscissa $x_i$ is in $\mu\text{g/L}$ (instrument concentration in vial); ordinate $y_i$ is the internal-standard-corrected intensity ratio (or raw CPS if no ISTD is assigned).
- **Variance Weighting Models ($W_i$ minimizing $\sum_i W_i (y_i - (m x_i + b))^2$):**
  - Let $x_{\text{floor}} = \min\{x_j : x_j > 0\}$ (fallback `1.0` if no positive standard exists).
  - `"none"` (OLS): $W_i = 1$.
  - `"blank_offset"`: $b = \overline{y[x = 0]}$ (OLS intercept fallback if no zero standard exists), $m = \frac{\sum_i x_i (y_i - b)}{\sum_i x_i^2}$.
  - `"1/x"` (WLS, variance $\propto x$): $W_i = 1 / \max(x_i, x_{\text{floor}})$.
  - `"1/x^2"` (WLS, variance $\propto x^2$): $W_i = 1 / \max(x_i, x_{\text{floor}})^2$.
- **Closed-Form Weighted Least Squares (exact solution for `"1/x"` and `"1/x^2"`):**

$$
S_W = \sum W_i, \quad S_{Wx} = \sum W_i x_i, \quad S_{Wy} = \sum W_i y_i, \quad S_{Wxx} = \sum W_i x_i^2, \quad S_{Wxy} = \sum W_i x_i y_i
$$

$$
m = \frac{S_W S_{Wxy} - S_{Wx} S_{Wy}}{S_W S_{Wxx} - S_{Wx}^2}, \qquad b = \frac{S_{Wy} - m S_{Wx}}{S_W}
$$

- **Regression Diagnostics:**
  - Residual: $r_i = y_i - (m x_i + b)$.
  - Coefficient of determination (unweighted vs. observations): $R^2 = 1 - \frac{\sum r_i^2}{\sum (y_i - \bar{y})^2}$.
  - Standard error of estimate: $\text{SEE} = \sqrt{\frac{\sum r_i^2}{n - 2}}$ for $n > 2$, else `0.0`.
  - Background equivalent concentration: $\text{BEC} = b / m$ when $m > 0$, else `None`.
  - Back-calculated percent relative error: $\%RE_i = \frac{((y_i - b)/m) - x_i}{x_i} \times 100$ for $x_i > 0$, else `None`.
  - Blank-based instrumental LoD/LoQ: $\text{LoD} = \frac{k_{\text{LoD}} \cdot s_{\text{blk}}}{m}$, $\text{LoQ} = \frac{k_{\text{LoQ}} \cdot s_{\text{blk}}}{m}$ using sample std $s_{\text{blk}}$ (`ddof=1`) across $\ge 2$ calibration blanks (`SampleType.BLANK`).

---

## 3. Excel Native Formula Parity Contract

- **Layout Preservation:** When an analyte uses `"none"` or `"blank_offset"`, Section 1 keeps the exact 2-column layout (`Nominal`, `Ratio`), preserving every existing column index in `v0.1.0`.
- **WLS Weight Column:** Only when an analyte uses `"1/x"` or `"1/x^2"` is a third column `f"{a} Weight ({a_wt})"` emitted immediately after `Ratio`.
- **Exact Excel 2007+ Formulas (no CSE/array-only or Excel 365 functions):**
  - Weight cell (row `r`, nominal col `nom_let`):
    - `"1/x"`: `=1/MAX({nom_let}{r},{x_floor})`
    - `"1/x^2"`: `=1/(MAX({nom_let}{r},{x_floor})^2)`
  - Slope: `=(SUM(W)*SUMPRODUCT(W,X,Y)-SUMPRODUCT(W,X)*SUMPRODUCT(W,Y))/(SUM(W)*SUMPRODUCT(W,X,X)-(SUMPRODUCT(W,X))^2)`
  - Intercept: `=(SUMPRODUCT(W,Y)-{slope_ref}*SUMPRODUCT(W,X))/SUM(W)`
  - $R^2$: `=1-SUMPRODUCT((X<>"")*(Y-({slope_ref}*X+{int_ref}))^2)/DEVSQ(Y)`
- **LibreOffice Verification:** Headless LibreOffice (`--convert-to ods` $\rightarrow$ `--convert-to xlsx`) validates zero formula errors and `rel=1e-5` parity for `"1/x"`, `"1/x^2"`, and mixed per-analyte weightings.

---

## 4. Public API & Data Model Contract

- `src/icptools/calibration.py`:
  - `VALID_WEIGHTINGS = ("none", "blank_offset", "1/x", "1/x^2")`
  - `CalibrationModel` adds `x_floor`, `n_points`, `min_std_conc`, `max_std_conc`, `standard_ids`, `x_values`, `y_values`, `weights`, `residuals`, `back_calc_concs`, `pct_re`, `see`, `bec`.
  - `estimate_instrumental_lod_loq(batch, processor, analyte_name, lod_multiplier=3.0, loq_multiplier=10.0) -> Tuple[Optional[float], Optional[float]]`
- `src/icptools/reporting.py`:
  - `get_calibration_summary(processor)` adds `N Points`, `Max Std (ug/L)`, `BEC (ug/L)`, `Max |%RE|`.
- `src/icptools/cli.py`:
  - Adds `"1/x^2"` to `-w/--weighting` choices.

---

## 5. Edge Cases, Guards & Diagnostics

- Invalid `weighting` raises `ValueError`.
- Fewer than 2 standards or degenerate denominator (`denom == 0.0`) leaves `fit_successful = False`.
- Zero nominal concentration uses `x_floor` (smallest positive standard) to avoid division by zero while matching Excel `MAX(x, x_floor)`.
- `estimate_instrumental_lod_loq` returns `(None, None)` when `< 2` valid blanks exist, fit failed, or `slope <= 0`.

---

## 6. Golden Reference Example

Multi-decade calibration `[0.0, 0.5, 5.0, 50.0, 500.0] ug/L` with heteroscedastic noise verified against independent NumPy closed-form WLS (`1e-12`) and LibreOffice Calc (`1e-5`).

---

## 7. Backward Compatibility & Deprecation Plan

- **Intentional fix:** `weighting="1/x"` previously passed `w = 1/x` to `np.polyfit`, which minimized $\sum (w_i r_i)^2 = \sum (r_i^2 / x_i^2)$ (i.e. variance weighting `1/x^2`). It now applies true variance weighting `1/x`, and `1/x^2` is exposed explicitly.
- Existing `"none"` and `"blank_offset"` golden snapshots and Excel column indices remain bit-for-bit unchanged.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `CalibrationModel` and `estimate_instrumental_lod_loq` implemented.
- [x] `get_calibration_summary` and `export_excel_formula_report` WLS formulas implemented.
- [x] `tests/test_weighted_calibration.py` (including headless LibreOffice parity) passes.
- [x] Existing `tests/golden/` and `make check` pass with 0 errors.
