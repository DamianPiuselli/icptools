---
name: icptools-data-processing
description: >-
  Use this skill whenever processing, calibrating, auditing, or reporting ICP-MS or ICP-OES
  data files (Agilent MassHunter FQ_COUNTS.xlsx/CAL.xlsx, generic CSV/TSV/Excel, ICP-OES
  wavelength exports, sample preparation sheets) with icptools. Covers TOML LabProfile and
  RunRecipe workflows, StandardMix presets, true variance weighting (1/x, 1/x^2, blank_offset,
  none), non-destructive exclusions, client name mapping, blank-based LoD/LoQ estimation,
  structured diagnostics, ISO/IEC 17025 / EPA 200.8/6020B QA/QC, live native Excel formula
  workbooks, standalone HTML dashboards, and co-located process_run.py provenance scripts.
---

# `icptools` ICP-MS & ICP-OES Data Processing Skill

Use this skill whenever **analyzing laboratory ICP-MS or ICP-OES runs** with **icptools** (for extending the library itself, use [`icptools-dev-workflow`](../icptools-dev-workflow/SKILL.md)).

```mermaid
flowchart TD
    A["1. Inspect Raw Files & LabProfile"] --> B["2. Ingest Counts, CAL / StandardMix & Prep Sheet"]
    B --> C["3. Non-Destructive Triage, Client Names & Exclusions"]
    C --> D["4. Calibrate (OLS / blank_offset / 1/x / 1/x^2) & Estimate LoQ"]
    D --> E["5. Run Diagnostics & ISO 17025 QA/QC Audit"]
    E --> F["6. Choose Report Mode (Standard / Split / Multi-Dilution)"]
    F --> G["7. Export Co-Located Excel, HTML, RunRecipe.toml & process_run.py"]
```

---

## Agent Decision Tables

### 1. Choosing the Right Ingestion Path

| Input Format | Recommended Function(s) | Notes |
| :--- | :--- | :--- |
| Agilent MassHunter CPS Excel (`FQ_COUNTS.xlsx`) | `parse_agilent_counts()` | Auto-disambiguates multi-gas modes (`Fe56_NoGas` vs `Fe56_He`), extracts `CPS RSD`, parses `Dilution` or comment (`DIL 1:100`). |
| Agilent MassHunter calibration table (`CAL.xlsx`) | `parse_agilent_calibration()` + `apply_calibration_table()` | Normalizes `ppm`/`mg/L`, `ppb`/`ug/L`, `ppt`/`ng/L` to $\mu\text{g/L}$ and updates ISTD assignments. |
| Multi-element stock solution (e.g., Merck Certipur VI) | `get_standard_mix()` + `batch.apply_standard_mix(mix, levels)` | Built-ins: `Merck_Certipur_VI`, `EPA_200_8_Mix_10ppm`, `Major_Cations_1000ppm`. |
| Generic CSV/TSV/Excel or ICP-OES wavelengths | `detect_delimiter()`, `detect_header_row()`, `parse_generic_counts()` | Supports European `;` / `,` decimals, preamble lines, isotopes (`52 Cr [He]`, `Pb208`), and wavelengths (`Fe 238.204`). |
| Lab weighing / digestion sheet (EN or ES headers) | `apply_sample_prep()` | Maps `mass`, `percent_humidity`, `final_volume`, `dilution_factor`, `prep_group`, `matrix`, `sample_type`. |
| In-memory uploads (Streamlit / WASM) | Pass `bytes` or `BinaryIO` directly | All parsers and `export_*_bytes()` helpers run purely in memory without writing to disk. |

### 2. Choosing Calibration Weighting

| `weighting` Mode | Variance Weight $W_i$ | When to Use | Live Excel Formulas |
| :--- | :--- | :--- | :--- |
| `"none"` | $1$ | Narrow linear ranges (< 2 decades) | `SLOPE`, `INTERCEPT`, `RSQ` |
| `"blank_offset"` | $1$ (anchored at $x = 0$) | Trace ICP-MS near LoQ to prevent negative blanks | `AVERAGE` + `SUMPRODUCT` + `SUMSQ` |
| `"1/x"` | $1 / \max(x_i, x_{\text{floor}})$ | 2–4 decade ranges where variance $\propto x$ | Emits `Weight` column + exact closed-form `SUMPRODUCT` WLS |
| `"1/x^2"` | $1 / \max(x_i, x_{\text{floor}})^2$ | Wide ranges (3–5 decades) with constant `%RSD` | Emits `Weight` column + exact closed-form `SUMPRODUCT` WLS |

Override individual analytes via `batch.analyte_weightings["Fe56"] = "1/x^2"` without changing the global default.

### 3. Choosing Report & Export Mode

| Scenario | Exporter | Output |
| :--- | :--- | :--- |
| Single dilution or digested solids (`mg/kg` dry weight) | `export_excel_formula_report()` | Single live-formula sheet (+ optional `Control de Calidad (QA-QC)` sheet). |
| Major cations diluted (e.g. 1:100, `mg/L`) + traces undiluted (`ug/L`) | `export_split_dilution_report()` | 3 live-formula sheets (`Analitos Altos`, `Analitos Bajos`, `Reporte Unificado` linking cleanly without `#VALUE!`). |
| N dilutions per sample (auto-ranging best in-range dilution) | `export_multidilution_report()` | One sheet per dilution level (`DF_1x`, `DF_10x`, ...) + `Reporte Unificado` + optional full QA/QC sheet. |
| Interactive visual companion report | `export_html_report(..., offline=True)` | Standalone Cobalt/Navy Light/Dark Plotly + Jinja2 HTML dashboard. |
| Reproducible single-run audit record | `RunRecipe.save_toml()` + `generate_python_script()` | Co-located `recipe.toml` and executable `process_run.py` replaying exact decisions. |

---

## Step-by-Step Standard Operating Procedure

### Step 1: Load Raw Data, `LabProfile` & Prep Sheet (Co-Located)

Always co-locate `process_run.py`, `recipe.toml`, and generated reports in the **same directory as the raw run files**:

```python
from pathlib import Path

from icptools import (
    LabProfile,
    Processor,
    RunRecipe,
    apply_calibration_table,
    apply_sample_prep,
    diagnostics_to_dataframe,
    estimate_instrumental_lod_loq,
    export_excel_formula_report,
    export_html_report,
    get_calibration_summary,
    get_qc_summary,
    parse_agilent_calibration,
    parse_agilent_counts,
    run_diagnostics,
)

data_dir = Path(__file__).resolve().parent

profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, parse_agilent_calibration(data_dir / "CAL.xlsx"))
profile.apply_istd_preferences(batch)

# Optional: load lab weighing/humidity/digestion log
if (data_dir / "PREP.xlsx").exists():
    apply_sample_prep(batch, data_dir / "PREP.xlsx")
```

### Step 2: Non-Destructive Triage & Client Name Mapping

Never delete samples or overwrite raw `sample_id` / `raw_intensities`:

```python
# Exclude rinse washes or failed injections (retained on Batch for auditability)
batch.exclude_sample("WASH_01", reason="Acid rinse blank")

# Exclude a saturated or flyer calibration standard for a single analyte only
batch.exclude_calibration_point("Fe56", "S9")

# Map laboratory sample code to client-facing name without losing raw ID
batch.set_client_name("26-001", "RIVER_SITE_ALPHA")
```

### Step 3: Calibrate, Set Weightings & Estimate Blank-Based LoQs

```python
# Optional per-analyte override
batch.analyte_weightings["Cr52"] = "blank_offset"

proc = Processor(batch, weighting=profile.default_weighting)
proc.process()

cal_summary = get_calibration_summary(proc)
print(cal_summary.to_string(index=False))

# Suggest instrumental LoQs from replicate CalBlk readings (returns (None, None) if < 2 blanks)
loqs = dict(profile.default_loqs)
for analyte_name in proc.calibration_models:
    _, est_loq = estimate_instrumental_lod_loq(batch, proc, analyte_name)
    if est_loq is not None and est_loq > 0:
        loqs[analyte_name] = round(est_loq, 3)
```

### Step 4: Run Structured Diagnostics & ISO 17025 QA/QC

```python
alerts = run_diagnostics(
    batch,
    proc,
    is_limits=profile.qc_limits.is_recovery,
    max_rsd_pct=profile.qc_limits.max_rsd_pct,
    min_r2=profile.qc_limits.min_r2,
    max_cal_re_pct=profile.qc_limits.max_cal_re_pct,
    max_low_std_re_pct=profile.qc_limits.max_low_std_re_pct,
    instrument_loqs=loqs,
)
print(diagnostics_to_dataframe(alerts).to_string(index=False))

qc_df = get_qc_summary(
    batch,
    is_limits=profile.qc_limits.is_recovery,
    ccv_limits=profile.qc_limits.ccv,
    crm_limits=profile.qc_limits.crm,
    spike_limits=profile.qc_limits.spike,
    dup_rpd_max=profile.qc_limits.dup_rpd_max,
)
print(qc_df.to_string(index=False))
```

### Step 5: Export Live Excel Workbook, HTML Dashboard & `RunRecipe.toml`

```python
xlsx_path = data_dir / "Analytical_Report.xlsx"
export_excel_formula_report(
    batch=batch,
    output_path=xlsx_path,
    instrument_loqs=loqs,
    weighting=profile.default_weighting,
    include_qc_sheet=True,
    report_title="Environmental Trace Metals Run",
)

export_html_report(
    batch=batch,
    processor=proc,
    output_path=data_dir / "Analytical_Report.html",
    lab_name=profile.name,
    instrument_loqs=loqs,
    is_limits=profile.qc_limits.is_recovery,
    offline=True,
)

recipe = RunRecipe.from_batch(
    batch,
    proc,
    report_mode="standard",
    instrument_loqs=loqs,
    report_title="Environmental Trace Metals Run",
    qc_limits=profile.qc_limits,
    notes="Excluded WASH_01 rinse and saturated Fe56 S9.",
)
recipe.save_toml(data_dir / "run_recipe.toml")
```

---

## Validation Checklist Before Delivering Results

1. **Calibration Quality:** Confirm every fitted analyte has `Fit Successful == True`, `R-squared >= 0.995`, and acceptable `Max |%RE|` (`<= 15%`, `<= 20%` at lowest standard).
2. **Zero Excel Formula Errors:** Inspect raw formulas (`openpyxl.load_workbook(..., data_only=False)`) and, when LibreOffice is installed, evaluate headlessly (`libreoffice --headless --convert-to ods` $\rightarrow$ `--convert-to xlsx`) asserting none of `#VALUE!`, `#REF!`, `#DIV/0!`, `#NAME?`, `#N/A`, `Err:` appear.
3. **QA/QC & Diagnostics:** Review `diagnostics_to_dataframe(alerts)` (especially `ISTD_RECOVERY_OUT_OF_RANGE`, `SAMPLE_OVER_RANGE`, and `HIGH_METHOD_BLANK`) and `get_qc_summary(batch)` (`PASS`/`FAIL` for `ISTD`, `CCV`, `CRM`, `DUP`, `SPIKE`).
4. **Co-Location & Reproducibility:** Verify `process_run.py`, `run_recipe.toml`, `.xlsx`, and `.html` reside next to the raw instrument files.

---

## Common Agent Pitfalls & Guardrails

1. **Never divide `"< LoQ"` text cells in Excel:** Always pass `unit="mg/L"` (or `high_units="mg/L"`) to the exporter so unit conversion happens on numeric Section 2 cells before the conditional `IF(... < LoQ, ...)` string formatting in Section 3.
2. **Do not confuse `1/x` with `1/x^2`:** As of `PR 1.1`, `weighting="1/x"` applies true variance weighting $W_i = 1 / \max(x_i, x_{\text{floor}})$, and `weighting="1/x^2"` applies $W_i = 1 / \max(x_i, x_{\text{floor}})^2$.
3. **Keep `final_volume` in mL and `mass` in g:** `Sample` dry-weight math divides `final_volume / 1000.0` internally to convert $\text{mL} \rightarrow \text{L}$ so solid results come out in $\text{mg/kg}$ dry weight.
4. **Never mutate raw data or delete rows:** Use `batch.exclude_sample()`, `batch.exclude_calibration_point()`, and `batch.set_client_name()` so Excel exports, HTML reports, and `RunRecipe.toml` remain auditable.
5. **Respect `examples/environmental_water_study/` and `local_data/`:** Never overwrite checked-in reference data or reports when testing scripts.
