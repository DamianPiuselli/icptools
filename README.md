[![Tests](https://github.com/DamianPiuselli/icptools/actions/workflows/main.yml/badge.svg)](https://github.com/DamianPiuselli/icptools/actions/workflows/main.yml)
[![Lint & Typecheck](https://github.com/DamianPiuselli/icptools/actions/workflows/lint.yml/badge.svg)](https://github.com/DamianPiuselli/icptools/actions/workflows/lint.yml)
[![Deploy Workbench (WASM)](https://github.com/DamianPiuselli/icptools/actions/workflows/pages.yml/badge.svg)](https://github.com/DamianPiuselli/icptools/actions/workflows/pages.yml)

# icptools

**icptools** is a batch-centric Python library, CLI, and browser-ready workbench for **ICP-MS** and **ICP-OES** data processing, built around **audit-ready Excel workbooks with live native formulas** as the primary ISO/IEC 17025 deliverable.

Use the exact same calculation engine across three workflows:
- **Direct Python scripts** (`process_run.py` co-located with raw exports)
- **CLI & AI-agent-assisted processing** (`icptools` CLI + `RunRecipe.toml` + `.agents/skills/`)
- **Zero-code interactive workbench** (`icptools-app` locally or 100% client-side `stlite` WebAssembly in the browser)

---

## Key Features

- **Batch-Centric Domain Model**: Encapsulates `Batch`, `Sample`, `Analyte`, and `StandardMix` with strict unit invariants ($\mu\text{g/L}$, $\text{mg/L}$, $\text{mg/kg}$ dry weight).
- **Weighted Calibration & Live Excel WLS Parity**: Supports `"none"` (OLS), `"blank_offset"`, `"1/x"` ($W_i = 1/\max(x_i, x_{\text{floor}})$), and `"1/x^2"` ($W_i = 1/\max(x_i, x_{\text{floor}})^2$) with `%RE`, `SEE`, `BEC`, blank-based LoD/LoQ estimation (`estimate_instrumental_lod_loq`), and exact native Excel `SLOPE`/`INTERCEPT`/`RSQ`/`SUMPRODUCT` formulas verified in headless LibreOffice.
- **Non-Destructive Triage & Client Name Mapping**: Exclude washes/flyers (`exclude_sample`), exclude individual standards for a single analyte (`exclude_calibration_point`), and map client-facing names (`set_client_name`) without losing raw IDs or intensities.
- **Multi-Vendor & In-Memory Parsers**: Agilent MassHunter (`FQ_COUNTS.xlsx` + `CAL.xlsx`), sample preparation sheets (EN/ES headers, mass, `% humidity`, volume, DF, `prep_group`), and generic CSV/TSV/Excel or ICP-OES wavelength exports (`Fe 238.204`) — all supporting `path`, `bytes`, and `BinaryIO`.
- **ISO/IEC 17025 QA/QC & Diagnostics**: `QCEvaluator` (`ISTD`, `CCV`/`ICV`, `CRM`, `DUP` `% RPD`, `SPIKE` `% Rec`), structured `run_diagnostics()` alerts, and a formatted `Control de Calidad (QA-QC)` Excel worksheet across all report modes.
- **Multi-Dilution Reporting**: Single-sheet standard reports, 3-sheet split-dilution reports (`Analitos Altos`, `Analitos Bajos`, `Reporte Unificado`), and auto-ranging N-dilution workbooks (`export_multidilution_report`) — with zero `#VALUE!` text-division errors.
- **Reproducible `LabProfile` & `RunRecipe` (`TOML`)**: Built-in `StandardMix` catalog (`Merck_Certipur_VI`, `EPA_200_8_Mix_10ppm`, `Major_Cations_1000ppm`), reusable lab profiles with calibration tables and `LabProfile.from_batch()`, deterministic recipe replay capturing full calibration concentrations, and co-locatable `process_run.py` code generation.
- **Interactive HTML Reports & Browser Workbench**: Standalone Plotly/Jinja2 HTML dashboards (Light/Dark, online or `offline=True`) and a 7-tab Streamlit/`stlite` WASM workbench with a dedicated Analyte × Standard calibration matrix editor and bulk method table.

```mermaid
flowchart LR
    A["Raw Counts<br/>Agilent / Generic CSV / Excel"] --> B["Batch + Prep Sheet<br/>Mass · % Humidity · Vol · DF"]
    C["CAL.xlsx / StandardMix<br/>+ LabProfile.toml"] --> B
    B --> D["Non-Destructive Triage<br/>Exclusions · Client Names"]
    D --> E["Processor<br/>IS Recovery -> IS Ratio -> Cal<br/>(OLS / blank_offset / 1/x / 1/x^2)<br/>-> MBLK -> Dry-Weight Math"]
    E --> F["Diagnostics & QA/QC<br/>ISTD · CCV · CRM · DUP · SPIKE"]
    F --> G["Live Excel (.xlsx)<br/>HTML Dashboard (.html)<br/>RunRecipe.toml · process_run.py"]
```

---

## Installation

```bash
# Core library
pip install git+https://github.com/DamianPiuselli/icptools.git

# With the local interactive Streamlit workbench
pip install "icptools[app]"

# Local development (uv)
uv sync --dev
```

---

## Three Ways to Use `icptools`

### 1. Direct Python Processing

```python
from pathlib import Path
from icptools import (
    LabProfile,
    Processor,
    RunRecipe,
    apply_calibration_table,
    apply_sample_prep,
    export_excel_formula_report,
    export_html_report,
    get_calibration_summary,
    get_qc_summary,
    parse_agilent_calibration,
    parse_agilent_counts,
)

data_dir = Path("my_run")
profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")

# 1. Ingest counts, calibration, and optional prep log
batch = parse_agilent_counts(data_dir / "FQ_COUNTS.xlsx")
apply_calibration_table(batch, parse_agilent_calibration(data_dir / "CAL.xlsx"))
profile.apply_istd_preferences(batch)
# apply_sample_prep(batch, data_dir / "PREP.xlsx")

# 2. Optional non-destructive triage
# batch.exclude_sample("WASH_01", reason="Acid rinse")
# batch.exclude_calibration_point("Fe56", "S9")
# batch.set_client_name("26-001", "RIVER_ALPHA")

# 3. Calibrate and inspect summary & QA/QC
proc = Processor(batch, weighting=profile.default_weighting)
proc.process()
print(get_calibration_summary(proc).to_string(index=False))
print(get_qc_summary(batch).to_string(index=False))

# 4. Export co-located live-formula Excel, offline HTML dashboard, and RunRecipe.toml
export_excel_formula_report(
    batch=batch,
    output_path=data_dir / "Analytical_Report.xlsx",
    instrument_loqs=profile.default_loqs,
    weighting=profile.default_weighting,
    include_qc_sheet=True,
    report_title="Environmental Water Monitoring",
)
export_html_report(
    batch=batch,
    processor=proc,
    output_path=data_dir / "Analytical_Report.html",
    lab_name=profile.name,
    instrument_loqs=profile.default_loqs,
    offline=True,
)
RunRecipe.from_batch(batch, proc, instrument_loqs=profile.default_loqs).save_toml(data_dir / "run_recipe.toml")
```

### 2. Interactive Browser Workbench (No Code Required)

Launch the 7-tab Streamlit workbench locally:

```bash
uv run --extra app icptools-app
# or: make app
```

Build the zero-install, 100% client-side `stlite` WebAssembly (Pyodide) site into `_site/`:

```bash
make build-wasm
```

All laboratory files stay local inside the user's browser and never leave the device. Pushes to `master` automatically build and deploy the static site via [`.github/workflows/pages.yml`](.github/workflows/pages.yml).

### 3. CLI & AI-Agent-Assisted Workflows

```bash
# Process a batch and export live-formula Excel with QA/QC sheet
icptools process FQ_COUNTS.xlsx -c CAL.xlsx -p PREP.xlsx -w blank_offset -o Report.xlsx --qc

# Inspect QA/QC summary directly in the terminal
icptools qc FQ_COUNTS.xlsx -c CAL.xlsx
```

For AI-agent-assisted lab processing (Claude Code, Codex, Antigravity, etc.), point your agent at [`.agents/skills/icptools-data-processing/SKILL.md`](.agents/skills/icptools-data-processing/SKILL.md) and [`AGENTS.md`](AGENTS.md). Every run co-locates its `process_run.py`, `run_recipe.toml`, and `.xlsx` report with the raw data.

---

## Documentation

1. **[Concepts & Workflow](docs/concepts_and_workflow.md)** — Domain model (`Batch`, `Sample`, `Analyte`), unit invariants, non-destructive exclusions, client name mapping, and co-location.
2. **[Calibration & Live Excel Formulas](docs/calibration_and_excel_formulas.md)** — `none`, `blank_offset`, `1/x`, and `1/x^2` WLS math, `%RE`/`SEE`/`BEC`, blank-based LoD/LoQ, exact Excel formulas, and LibreOffice parity verification.
3. **[Lab Profiles, Run Recipes & Parsers](docs/profiles_recipes_and_parsers.md)** — `LabProfile.toml`, built-in `StandardMix` catalog, `RunRecipe.toml`, `process_run.py` generator, Agilent/generic/ICP-OES parsers, and in-memory `bytes` I/O.
4. **[QA/QC, Diagnostics & HTML Reports](docs/qaqc_diagnostics_and_reporting.md)** — ISO 17025 / EPA 200.8/6020B limits, all 8 `DiagnosticAlert` codes, and standalone Plotly/Jinja2 HTML reports.
5. **[Public API Reference & Recipes](docs/api_and_recipes.md)** — Complete symbol table and copy-pasteable Python workflows.
6. **[AGENTS.md](AGENTS.md)** — Guía práctica en español para agentes de IA y desarrolladores (con 7 recetas).
7. **[AI Agent Data-Processing Skill](.agents/skills/icptools-data-processing/SKILL.md)** — Standard operating runbook for AI agents analyzing ICP-MS/ICP-OES batches.
8. **[AI Agent Developer Workflow Skill](.agents/skills/icptools-dev-workflow/SKILL.md)** — Vertical-slice, spec-first development workflow with LibreOffice parity gates.
9. **[BACKLOG.md](BACKLOG.md)** — Completed Phases 0–4 roadmap and slice history.

---

## Examples

- [`examples/environmental_water_study/`](examples/environmental_water_study/) — Complete anonymized Agilent MassHunter ICP-MS batch (1:100 major cations in $\text{mg/L}$ + undiluted traces in $\mu\text{g/L}$), co-located `process_run.py`, and 3-sheet live-formula report.
- [`examples/profiles/example_lab_profile.toml`](examples/profiles/example_lab_profile.toml) — Starter `LabProfile.toml` with preferred ISTDs, default LoQs, QC limits, and a custom `StandardMix`.

---

## Running Tests & Checks

```bash
make check
```

Runs `ruff check .`, `ruff format --check .`, `mypy src/icptools`, and `pytest` (including golden numerical regression, headless LibreOffice Excel formula parity, Streamlit `AppTest` smoke tests, and WASM wheel packaging checks).

---

## Author, Contact & Bug Reports

Developed and maintained by **Damian Piuselli**.

- **GitHub:** [@DamianPiuselli](https://github.com/DamianPiuselli) · [DamianPiuselli/icptools](https://github.com/DamianPiuselli/icptools)
- **Bug Reports & Feature Requests:** [GitHub Issues](https://github.com/DamianPiuselli/icptools/issues)
- **Email:** [damianpiuselli@gmail.com](mailto:damianpiuselli@gmail.com)

---

## License

MIT
