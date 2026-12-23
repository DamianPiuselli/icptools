# QA/QC, Structured Diagnostics & Interactive HTML Reports

---

## ISO/IEC 17025 & EPA QA/QC (`src/icptools/qc.py`)

`QCEvaluator` and `get_qc_summary()` evaluate all non-excluded samples against configurable thresholds (`QCLimits` in `LabProfile` / `RunRecipe`):

| Check Type | Default Limits | Formula |
| :--- | :--- | :--- |
| `ISTD` | `70–120%` | $(\text{CPS}_{\text{sample}} / \overline{\text{CPS}}_{\text{CalBlk}}) \times 100$ |
| `CCV` / `ICV` | `90–110%` | $(\text{Found} / \text{Target}) \times 100$ |
| `CRM` | `80–120%` | $(\text{Found} / \text{Target}) \times 100$ |
| `DUP` | `<= 20% RPD` | $\frac{|C_1 - C_2|}{(C_1 + C_2)/2} \times 100$ |
| `SPIKE` (MS) | `75–125%` | $\frac{C_{\text{spiked}} - C_{\text{parent}}}{C_{\text{added}}} \times 100$ |

Duplicate parent matching supports explicit `parent_sample_id`, `" ALPHA"`/`" BETA"`, and `"_dup"` naming conventions.

When `include_qc_sheet=True`, all three Excel exporters (`export_excel_formula_report`, `export_split_dilution_report`, `export_multidilution_report`) append a formatted `Control de Calidad (QA-QC)` worksheet via the shared `_write_qc_worksheet()` helper.

---

## Structured Diagnostics (`src/icptools/diagnostics.py`)

`run_diagnostics(batch, processor, ...)` returns `List[DiagnosticAlert]` (convertible with `diagnostics_to_dataframe()`):

| Code | Severity | Category | Trigger Condition |
| :--- | :--- | :--- | :--- |
| `ISTD_RECOVERY_OUT_OF_RANGE` | `error` / `warning` | `istd` | `< 50%` or `> 150%` (`error`), or outside `is_limits` (`warning`) |
| `HIGH_CPS_RSD` | `warning` | `rsd` | `raw_rsds[a] > max_rsd_pct` while `raw_intensities[a] > 0` |
| `CAL_FIT_FAILED` | `error` | `calibration` | `not model.fit_successful` |
| `CAL_LOW_R2` | `warning` | `calibration` | `model.r_squared < min_r2` (default `0.995`) |
| `CAL_HIGH_PCT_RE` | `warning` | `calibration` | `|pct_re| > max_low_std_re_pct` (`20%`) at min std, or `> max_cal_re_pct` (`15%`) otherwise |
| `SAMPLE_OVER_RANGE` | `warning` | `range` | Unknown sample `instrument_concentrations[a] > model.max_std_conc` |
| `HIGH_METHOD_BLANK` | `warning` | `blank` | Method blank `instrument_concentrations[a] >= instrument_loqs[a]` |
| `UNPAIRED_DUPLICATE` | `info` | `duplicate` | `SampleType.DUPLICATE` without a resolvable parent sample |

---

## Standalone Interactive HTML Reports (`src/icptools/reporting_html.py`)

Companion dashboard powered by **Plotly** and **Jinja2** using the Cobalt/Navy Light/Dark theme (with interactive theme toggle):

- **KPI Strip**: active/excluded samples, quantified analytes, calibration $R^2$ pass count, QA/QC pass rate, alert counts.
- **Client Results**: `< LoQ` badges and amber `▲` over-range indicators.
- **Calibration Curves & `%RE` Residuals**: interactive 2-row subplots per analyte.
- **ISTD Stability**: `% Recovery` vs. injection sequence order with shaded acceptable band.
- **QA/QC & Diagnostics**: PASS/FAIL stacked breakdown chart and full tables.

```python
from icptools import export_html_report, export_html_report_bytes

# Online mode (small file, loads Plotly from CDN)
export_html_report(batch, proc, "Report.html", lab_name="My Lab", instrument_loqs=loqs, offline=False)

# Offline air-gapped mode (embeds Plotly JS directly inside the HTML)
raw_html = export_html_report_bytes(batch, proc, lab_name="My Lab", instrument_loqs=loqs, offline=True)
```

Reusable Plotly figure builders are exported directly for notebooks or custom dashboards:
`build_calibration_figure(processor, analyte)`, `build_istd_stability_figure(batch)`, and `build_qc_summary_figure(qc_df)`.
