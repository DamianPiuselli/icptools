# Public API Reference & Python Recipes

All public symbols are importable directly from the top-level `icptools` package.

---

## Public API Summary

| Group | Exported Symbols |
| :--- | :--- |
| **Models** | `Batch`, `Sample`, `Analyte`, `SampleType`, `SampleMatrix`, `StandardMix` |
| **Calibration & Pipeline** | `Processor`, `CalibrationModel`, `VALID_WEIGHTINGS`, `estimate_instrumental_lod_loq` |
| **Parsers & Prep** | `parse_agilent_counts`, `parse_agilent_calibration`, `apply_calibration_table`, `parse_sample_prep`, `apply_sample_prep`, `list_excel_sheets`, `detect_delimiter`, `detect_header_row`, `read_raw_table`, `parse_generic_counts` |
| **Profiles & Recipes** | `LabProfile`, `QCLimits`, `RunRecipe`, `SampleOverride`, `BUILTIN_STANDARD_MIXES`, `get_standard_mix` |
| **Diagnostics & QA/QC** | `DiagnosticAlert`, `run_diagnostics`, `diagnostics_to_dataframe`, `QCEvaluator`, `QCEvaluationResult`, `get_qc_summary` |
| **Excel & DataFrame Reporting** | `generate_reports`, `get_results_dataframe`, `get_calibration_summary`, `export_excel_formula_report`, `export_excel_formula_bytes`, `generate_split_dilution_report`, `export_split_dilution_report`, `export_split_dilution_bytes`, `select_optimal_dilution`, `export_multidilution_report`, `export_multidilution_bytes` |
| **HTML & Plotly Reporting** | `build_calibration_figure`, `build_istd_stability_figure`, `build_qc_summary_figure`, `render_html_report`, `export_html_report`, `export_html_report_bytes` |

---

## Recipe 1: Environmental Water Split Dilution (3-Sheet Live Excel)

```python
from pathlib import Path
from icptools import (
    Processor,
    apply_calibration_table,
    export_split_dilution_report,
    parse_agilent_calibration,
    parse_agilent_counts,
)

data_dir = Path(__file__).resolve().parent
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, parse_agilent_calibration(data_dir / "CAL.xlsx"))

proc = Processor(batch, weighting="blank_offset")
proc.process()

export_split_dilution_report(
    batch=batch,
    output_path=data_dir / "Split_Dilution_Report.xlsx",
    high_analytes=["Na23", "Mg24", "K39", "Ca44"],
    low_analytes=["Cr52", "Mn55", "Fe56", "Ni60", "Cu63", "Zn66", "As75", "Cd111", "Pb208"],
    high_units="mg/L",
    low_units="ug/L",
    weighting="blank_offset",
    include_qc_sheet=True,
)
```

---

## Recipe 2: Digested Soils (Dry Weight `mg/kg`, `MBLK`, Client Names & `1/x` WLS)

```python
from pathlib import Path
from icptools import (
    LabProfile,
    Processor,
    apply_calibration_table,
    apply_sample_prep,
    export_excel_formula_report,
    export_html_report,
    parse_agilent_calibration,
    parse_agilent_counts,
)

data_dir = Path(__file__).resolve().parent
profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")

batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, parse_agilent_calibration(data_dir / "CAL.xlsx"))
apply_sample_prep(batch, data_dir / "PREP.csv")
profile.apply_istd_preferences(batch)

batch.set_client_name("26-001", "SOIL_NORTH_01")
batch.exclude_calibration_point("Fe56", "S9")

proc = Processor(batch, weighting="1/x")
proc.process()

export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Soils_Report.xlsx",
    instrument_loqs=profile.default_loqs,
    weighting="1/x",
    include_qc_sheet=True,
)
export_html_report(batch, proc, data_dir / "Soils_Report.html", lab_name=profile.name, offline=True)
```

---

## Recipe 3: Generic European CSV / ICP-OES + Auto-Ranging Multi-Dilution

```python
from pathlib import Path
from icptools import (
    Processor,
    detect_delimiter,
    detect_header_row,
    export_multidilution_report,
    get_standard_mix,
    parse_generic_counts,
)

data_dir = Path(__file__).resolve().parent
raw = (data_dir / "run_export.csv").read_bytes()
delim = detect_delimiter(raw)
hdr = detect_header_row(raw, filename="run_export.csv", delimiter=delim)

batch = parse_generic_counts(raw, filename="run_export.csv", header_row=hdr, delimiter=delim, decimal=",")
mix = get_standard_mix("Major_Cations_1000ppm")
if mix is not None:
    batch.apply_standard_mix(mix, levels={"S0": 0.0, "S1": 1.0, "S2": 10.0, "S3": 100.0})

proc = Processor(batch, weighting="1/x^2")
proc.process()

export_multidilution_report(batch, data_dir / "MultiDilution_Report.xlsx", weighting="1/x^2", include_qc_sheet=True)
```

---

## Recipe 4: In-Memory `bytes` Processing (APIs, Notebooks, Streamlit/WASM)

```python
from icptools import (
    Processor,
    apply_calibration_table,
    export_excel_formula_bytes,
    export_html_report_bytes,
    parse_agilent_calibration,
    parse_agilent_counts,
)

batch = parse_agilent_counts(counts_bytes)
apply_calibration_table(batch, parse_agilent_calibration(cal_bytes))
proc = Processor(batch, weighting="blank_offset")
proc.process()

xlsx_bytes = export_excel_formula_bytes(batch, weighting="blank_offset", include_qc_sheet=True)
html_bytes = export_html_report_bytes(batch, proc, offline=False)
```
