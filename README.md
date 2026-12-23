# icptools

A batch-centric Python library and CLI for processing **ICP-MS** and **ICP-OES** analytical data, generating audit-ready Excel workbooks with live native formulas.

---

## Key Features

- **Object-Oriented Domain Models**: Represents analytical batches (`Batch`), samples (`Sample`), and elements/isotopes (`Analyte`).
- **Complete Analytical Pipeline**:
  - Internal Standard (IS) normalization and % ISTD recovery tracking.
  - Linear regression calibration with unweighted OLS (`none`), true variance weighting (`1/x`, `1/x^2`), or anchored blank offset (`blank_offset`), plus `%RE`, `SEE`, `BEC`, and blank-based LoD/LoQ estimation.
  - Non-destructive sample and per-analyte calibration-point exclusions with client-facing display name mapping.
  - Structured ISO 17025 / EPA ICP-MS diagnostics (`run_diagnostics`).
  - Selective digestion/method blank (`MBLK`) subtraction by preparation group (`prep_group`).
  - Physical preparation scaling: sample mass, moisture/humidity correction (% moisture to dry weight basis), digestion volume, and dilution factors.
- **Audit-Ready Excel Reports with Live Native Formulas**:
  - Generates formulas (`SLOPE`, `INTERCEPT`, `RSQ`, `SUMPRODUCT`, `SUMSQ`, `AVERAGE`, `IF`, `ROUND`, `TEXT`) in Excel.
  - Dynamically evaluates sample limits of quantification (`< LoQ`) without producing `#VALUE!` errors upon unit conversion.
  - Multi-sheet reporting for split dilutions (`export_split_dilution_report` / `export_multidilution_report`).
- **ISO 17025 / EPA QA-QC Module**:
  - Continuous calibration verification (`CCV`, `ICV`) and certified reference materials (`CRM`) recovery %.
  - Duplicate analysis (% RPD).
  - Matrix spike recovery % (`MS`).
  - Optional auditable `Control de Calidad (QA-QC)` worksheet with `PASS`/`FAIL` conditional formatting.
- **Instrument Parsers & Laboratory Preparation Logs**:
  - Agilent MassHunter Excel counts (`FQ COUNTS.xlsx`) with multi-gas collision disambiguation (`Fe56_NoGas` vs `Fe56_He`) and `CPS RSD` extraction.
  - Agilent calibration table (`CAL.xlsx`) with automated unit normalization (`ppm`, `ppb`, `ppt` to $\mu\text{g/L}$).
  - Ingestion of laboratory weighing sheets (`apply_sample_prep`) from CSV or Excel (mass, humidity, volume, dilution, prep group).
- **Reproducible Profiles & Recipes (`TOML`)**: Reusable `LabProfile` presets (preferred ISTDs, default LoQs, QC limits, custom `StandardMix` stocks) and deterministic `RunRecipe` replay plus co-locatable `process_run.py` script generation.
- **Standalone Interactive HTML Reports**: Cobalt/Navy Light/Dark companion dashboards powered by Plotly & Jinja2 (online CDN or fully embedded offline mode).
- **Interactive Browser Workbench (`icptools-app` / `stlite` WASM)**: Zero-code 6-tab Streamlit app running locally or 100% client-side in WebAssembly via GitHub Pages.
- **Command-Line Interface (CLI)**: Process runs and generate Excel reports directly with `icptools process`.

---

## Installation

```bash
git clone https://github.com/DamianPiuselli/icptools.git
cd icptools
pip install -e .
```

---

## Quick Start (Python)

```python
from icptools import (
    parse_agilent_counts,
    parse_agilent_calibration,
    apply_calibration_table,
    apply_sample_prep,
    Processor,
    export_excel_formula_report,
)

# 1. Load instrument run and calibration table
batch = parse_agilent_counts("datos/FQ_COUNTS.xlsx")
apply_calibration_table(batch, "datos/CAL.xlsx")

# 2. Ingest laboratory preparation sheet (mass, moisture, digestion volume)
apply_sample_prep(batch, "datos/PLANILLA_PREPARACION.xlsx")

# 3. Process analytical batch
proc = Processor(batch)
proc.process()

# 4. Export audit-ready Excel formula report with QA/QC sheet
export_excel_formula_report(
    batch=batch,
    output_path="reportes/Reporte_Final.xlsx",
    instrument_loqs={"Cr52": 0.2, "As75": 0.5, "Pb208": 0.1},
    include_qc_sheet=True,
    report_title="Monitoreo Ambiental 2026",
)
```

---

## Command-Line Interface (CLI)

```bash
# Process a run with Agilent counts, calibration, and prep log:
icptools process FQ_COUNTS.xlsx -c CAL.xlsx -p PREP.xlsx -o Reporte.xlsx --qc

# Check QA/QC status in terminal:
icptools qc FQ_COUNTS.xlsx -c CAL.xlsx
```

---

## Examples & Reproducible Datasets

Explore [`examples/environmental_water_study/`](examples/environmental_water_study/):
A complete, anonymized Agilent MassHunter ICP-MS batch measuring river, estuary, and urban canal waters:
- **Major cations** (Na, Mg, K, Ca) measured at 1:100 dilution and reported in $\text{mg/L}$.
- **Trace metals** (Cr, Mn, Fe, Ni, Cu, Zn, As, Cd, Pb) measured undiluted in $\mu\text{g/L}$.
- Includes raw instrument counts (`FQ_COUNTS.xlsx`), calibration table (`CAL.xlsx`), co-located processing script (`process_run.py`), and the generated 3-sheet audit-ready workbook (`Reporte_Consolidado_3_Pestanias.xlsx`).

---

## Interactive Browser Workbench

Launch the 6-tab Streamlit workbench locally:

```bash
uv run --extra app icptools-app
# or
make app
```

Build the zero-install, 100% client-side `stlite` WebAssembly (Pyodide) bundle into `_site/`:

```bash
make build-wasm
```

All laboratory files stay local inside the user's browser and never leave the device. Pushes to `master` automatically build and deploy the static bundle via [`.github/workflows/pages.yml`](.github/workflows/pages.yml).

---

## Documentation for AI Agents & Developers

See [AGENTS.md](AGENTS.md), [BACKLOG.md](BACKLOG.md), and [`docs/specs/TEMPLATE.md`](docs/specs/TEMPLATE.md) for canonical recipes, unit handling conventions, Excel formula parity contracts, and the vertical-slice development workflow.

---

## Running Tests & Checks

```bash
make check
```

Runs `ruff check .`, `ruff format --check .`, `mypy src/icptools`, and `pytest` (including golden numerical regression, headless LibreOffice Excel formula parity, and Streamlit `AppTest` smoke tests).

---

## License

MIT
