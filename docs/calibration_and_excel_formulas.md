# Calibration Models & Live Excel Formula Engine

`icptools` treats **audit-ready Excel workbooks with live native formulas** as the primary analytical deliverable. Every Python calibration model has an exact counterpart in standard Excel 2007+ formulas (no Excel 365-only or CSE array formulas), verified numerically via headless LibreOffice Calc.

---

## Variance Weighting Models (`src/icptools/calibration.py`)

Each model minimizes the weighted residual sum of squares:

$$
\sum_{i=1}^{n} W_i \left(y_i - (m x_i + b)\right)^2
$$

Let $x_{\text{floor}} = \min\{x_j : x_j > 0\}$ (fallback `1.0` if no positive standard exists).

| `weighting` | Weight $W_i$ | Formulation | When to Use |
| :--- | :--- | :--- | :--- |
| `"none"` | $1$ | Ordinary least squares (OLS) | Narrow dynamic range (< 2 decades) |
| `"blank_offset"` | $1$ | $b = \overline{y[x=0]}$, $m = \frac{\sum x_i (y_i - b)}{\sum x_i^2}$ | Trace ICP-MS near LoQ (guarantees blank = `0.0 ug/L`) |
| `"1/x"` | $1 / \max(x_i, x_{\text{floor}})$ | Closed-form WLS (variance $\propto x$) | 2–4 decade ranges |
| `"1/x^2"` | $1 / \max(x_i, x_{\text{floor}})^2$ | Closed-form WLS (variance $\propto x^2$) | 3–5 decade ranges with constant `%RSD` |

### Closed-Form WLS Equations

$$
S_W = \sum W_i, \quad S_{Wx} = \sum W_i x_i, \quad S_{Wy} = \sum W_i y_i, \quad S_{Wxx} = \sum W_i x_i^2, \quad S_{Wxy} = \sum W_i x_i y_i
$$

$$
m = \frac{S_W S_{Wxy} - S_{Wx} S_{Wy}}{S_W S_{Wxx} - S_{Wx}^2}, \qquad b = \frac{S_{Wy} - m S_{Wx}}{S_W}
$$

Override individual analytes with `batch.analyte_weightings["Pb208"] = "1/x^2"`.

---

## Regression Diagnostics & Blank-Based LoD / LoQ

`CalibrationModel` populates:

- `n_points`, `min_std_conc`, `max_std_conc`, `x_floor`
- `residuals`, `back_calc_concs`, `pct_re` (`((C_calc - C_nom) / C_nom) * 100` for $C_{\text{nom}} > 0$)
- `see`: standard error of estimate $\sqrt{\sum r_i^2 / (n - 2)}$ for $n > 2$
- `bec`: background equivalent concentration $b / m$ (for $m > 0$)
- `get_calibration_summary(proc)` includes `Analyte`, `Weighting`, `Slope`, `Intercept`, `R-squared`, `Fit Successful`, `N Points`, `Max Std (ug/L)`, `BEC (ug/L)`, `Max |%RE|`.

Estimate blank-based instrumental LoD and LoQ from $\ge 2$ non-excluded calibration blanks (`SampleType.BLANK`):

```python
from icptools import estimate_instrumental_lod_loq

lod, loq = estimate_instrumental_lod_loq(batch, proc, "Pb208", lod_multiplier=3.0, loq_multiplier=10.0)
```

---

## Native Excel Formulas Emitted

### Section 1 — Calibration Table

- For `"none"` and `"blank_offset"`, each analyte emits **2 columns**: `Nominal (ug/L)` and `Ratio`.
- For `"1/x"` and `"1/x^2"`, each analyte emits **3 columns**: `Nominal (ug/L)`, `Ratio`, and `Weight (1/x)` or `Weight (1/x^2)`.
- Weight cell formulas:
  - `"1/x"`: `=1/MAX(C6, 0.5)`
  - `"1/x^2"`: `=1/(MAX(C6, 0.5)^2)`
- Slope / Intercept / $R^2$:
  - `"none"`: `=SLOPE(Y, X)`, `=INTERCEPT(Y, X)`, `=RSQ(Y, X)`
  - `"blank_offset"`: `=AVERAGE(zero_rows)` (or single zero row), `=SUMPRODUCT(X, Y - b)/SUMSQ(X)`, `=1 - SUMPRODUCT((X<>"")*(Y - (m*X + b))^2)/DEVSQ(Y)`
  - `"1/x"` / `"1/x^2"`:
    - Slope: `=(SUM(W)*SUMPRODUCT(W,X,Y)-SUMPRODUCT(W,X)*SUMPRODUCT(W,Y))/(SUM(W)*SUMPRODUCT(W,X,X)-(SUMPRODUCT(W,X))^2)`
    - Intercept: `=(SUMPRODUCT(W,Y)-m*SUMPRODUCT(W,X))/SUM(W)`
    - $R^2$: `=1-SUMPRODUCT((X<>"")*(Y-(m*X+b))^2)/DEVSQ(Y)`
- Per-analyte excluded standards emit empty (`None`) cells; `SLOPE`, `INTERCEPT`, `RSQ`, and `SUMPRODUCT` with `(X<>"")` handle row gaps cleanly.

### Section 2 — Sample Calculations & Preventing `#VALUE!`

- Instrument concentration ($\mu\text{g/L}$): `=(Ratio - b)/m`
- Optional method blank subtraction (`prep_group`-matched): `=InstrConc - $MBLK` or `=InstrConc - AVERAGE($MBLK1, $MBLK2)`
- Liquid unit conversion happens **strictly on numeric Section 2 cells**:
  - $\mu\text{g/L}$: `=ActiveConc * DF`
  - $\text{mg/L}$: `=ActiveConc * DF / 1000`
- Solid dry-weight conversion ($\text{mg/kg}$): `=((ActiveConc)*(Vol/1000)*DF)/(Mass*(1-Hum/100))`
- Sample LoQ mirrors the exact same dilution/dry-weight/unit formula.

### Section 3 — Client Report Summary

`=IF(FinalConc<SampleLoQ, "< " & TEXT(SampleLoQ, "0.00"), ROUND(FinalConc, 2))`

Because unit conversion is already applied inside Section 2, `Reporte Unificado` links directly (`='Analitos Altos'!B5`) without dividing formatted `"< LoQ"` strings, preventing `#VALUE!` errors.

---

## Headless LibreOffice Verification

`tests/golden/test_golden_pipelines.py`, `tests/test_weighted_calibration.py`, and `tests/test_exclusions_and_diagnostics.py` convert generated workbooks via:

```bash
libreoffice --headless --convert-to ods report.xlsx
libreoffice --headless --convert-to xlsx report.ods
```

and assert zero Excel error tokens (`#VALUE!`, `#REF!`, `#DIV/0!`, `#NAME?`, `#N/A`, `Err:`) plus Python ↔ Excel numerical parity (`rel=1e-4` to `1e-5`).
