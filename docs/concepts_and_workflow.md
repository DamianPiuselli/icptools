# Concepts & Workflow

`icptools` is a batch-centric library for **ICP-MS** and **ICP-OES** data reduction that supports three seamless execution modes using the exact same underlying engine:

1. **Direct Python scripts** (`process_run.py` co-located with raw data)
2. **CLI & AI-agent-assisted workflows** (`icptools` CLI + `RunRecipe.toml` + `.agents/skills/`)
3. **Interactive browser workbench** (`icptools-app` locally or zero-install `stlite` WebAssembly on GitHub Pages)

```mermaid
flowchart LR
    A["Raw Counts<br/>(Agilent / Generic CSV / Excel)"] --> B["Batch<br/>(Samples + Analytes + ISTDs)"]
    C["Calibration<br/>(CAL.xlsx / StandardMix)"] --> B
    D["Sample Prep Sheet<br/>(Mass, % Humidity, Vol, DF)"] --> B
    B --> E["Non-Destructive Triage<br/>(exclude_sample / exclude_cal_point / client_name)"]
    E --> F["Processor Pipeline<br/>IS Recovery -> IS Ratio -> Cal -> MBLK -> Prep Math"]
    F --> G["Diagnostics & ISO 17025 QA/QC"]
    G --> H["Excel Formulas (.xlsx)<br/>HTML Dashboard (.html)<br/>RunRecipe.toml & process_run.py"]
```

---

## Domain Model (`src/icptools/models.py`)

- **`Analyte`**: Isotope or ICP-OES line (`name`, `element`, `mass`, `is_internal_standard`, `gas_mode`, `raw_name`).
- **`Sample`**: Single injection or preparation unit (`sample_id`, `sample_type`, `matrix`, `prep_group`, `mass`, `percent_humidity`, `final_volume`, `dilution_factor`, `raw_intensities`, `raw_rsds`, `known_concentrations`, `expected_concentrations`, `spike_concentrations`, `parent_sample_id`).
- **`Batch`**: Container holding `samples`, `analytes`, `analyte_to_is`, `analyte_calibration_standards`, `analyte_weightings`, and `excluded_cal_points`.
- **`StandardMix`**: Certified multi-element stock solution in $\text{mg/L}$ with optional `reference_element` scaling.

### Sample Types (`SampleType`)

| Enum Member | String Value | Role |
| :--- | :--- | :--- |
| `SampleType.BLANK` | `"BLK"` | Calibration blank ($x = 0$) |
| `SampleType.STANDARD` | `"STD"` | Calibration standard |
| `SampleType.QC` | `"QC"` | Check standard (`CCV`, `ICV`, `CRM`) |
| `SampleType.METHOD_BLANK` | `"MBLK"` | Digestion / procedural blank (subtracted per `prep_group`) |
| `SampleType.DUPLICATE` | `"DUP"` | Field or analytical duplicate (`% RPD`) |
| `SampleType.SPIKE` | `"SPIKE"` | Matrix spike (`% Recovery`) |
| `SampleType.UNKNOWN` | `"UNK"` | Client unknown sample |

---

## Unit Invariants

- **Instrument concentration in vial:** $\mu\text{g/L}$.
- **Liquid sample (`SampleMatrix.LIQUID`):** $\mu\text{g/L}$ (or $\text{mg/L}$ via `unit="mg/L"`):

$$
C_{\text{final}} = C_{\text{blank-corr}} \times \text{DF}
$$

- **Solid sample (`SampleMatrix.SOLID`, dry-weight basis):** $\text{mg/kg}$:

$$
C_{\text{final}} = \frac{C_{\text{blank-corr}} \times (\text{Vol [mL]} / 1000) \times \text{DF}}{\text{Mass}_{\text{wet}} \text{[g]} \times (1 - \%\text{Humidity} / 100)}
$$

---

## Non-Destructive Exclusions & Client Name Mapping

Raw instrument identifiers and intensities are never overwritten or deleted:

- `batch.exclude_sample("WASH_01", reason="Acid rinse")` sets `sample.excluded = True`. Excluded samples are omitted from ISTD baseline calculation, calibration fitting, method blank averaging, QA/QC, and client exports, while remaining on `batch.samples`.
- `batch.exclude_calibration_point("Fe56", "S9")` excludes a single standard for `Fe56` only (leaving it active for other analytes).
- `batch.set_client_name("26-001", "RIVER_ALPHA")` sets `sample.client_name`. All client-facing reports display `sample.display_name` (`client_name or sample_name or sample_id`).
- `batch.reset_exclusions()` restores all excluded samples and calibration points.

---

## Co-Location & Reproducibility

For ISO/IEC 17025 provenance, keep raw instrument exports (`FQ_COUNTS.xlsx`, `CAL.xlsx`, prep sheet) together with:

- `process_run.py` (hand-written or generated via `recipe.generate_python_script()`)
- `run_recipe.toml` (`RunRecipe.save_toml()`)
- The generated live-formula `.xlsx` workbook and optional `.html` companion dashboard.
