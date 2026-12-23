# Lab Profiles, Run Recipes & Multi-Vendor Parsers

---

## `LabProfile.toml` (Reusable Laboratory Configuration)

A `LabProfile` stores reusable defaults across batches: lab branding, default weighting, preferred ISTD pairings (matched by analyte name or element symbol), default instrumental LoQs ($\mu\text{g/L}$), QA/QC limits, and custom `StandardMix` stocks.

See [`examples/profiles/example_lab_profile.toml`](../examples/profiles/example_lab_profile.toml):

```python
from icptools import LabProfile, QCLimits, StandardMix

profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")
profile.apply_istd_preferences(batch)
```

---

## Built-in `StandardMix` Catalog

| Preset Name | Reference Element | Notes |
| :--- | :--- | :--- |
| `"Merck_Certipur_VI"` | `Cr` | 30 elements (`Fe`, `Zn`, `As`, `B`, `Se` at `100 mg/L`; `Na`, `Mg`, `K`, `Ca` at `1000 mg/L`; trace metals at `10 mg/L`) |
| `"EPA_200_8_Mix_10ppm"` | `Cr` | 20 common environmental metals at equal `10.0 mg/L` |
| `"Major_Cations_1000ppm"` | `Na` | `Na`, `Mg`, `K`, `Ca` at `1000.0 mg/L` |

```python
from icptools import get_standard_mix

mix = get_standard_mix("Merck_Certipur_VI", custom_mixes=profile.standard_mixes)
if mix is not None:
    batch.apply_standard_mix(mix, levels={"S0": 0.0, "S1": 0.5, "S2": 5.0, "S3": 50.0, "S4": 250.0})
```

---

## `RunRecipe.toml` & `process_run.py` Code Generator

A `RunRecipe` captures every analyst decision for one batch (parser settings, sample exclusions, client names, prep overrides, per-analyte weightings, ISTD mappings, excluded calibration points, LoQs, report mode, QC limits, and audit notes) and replays it deterministically:

```python
from icptools import RunRecipe

# Capture from a processed batch
recipe = RunRecipe.from_batch(
    batch,
    proc,
    report_mode="split_dilution",
    instrument_loqs=loqs,
    high_analytes=["Na23", "Mg24", "K39", "Ca44"],
    low_analytes=["Cr52", "Cu63", "As75", "Pb208"],
    notes="Verified duplicates and excluded wash.",
)
recipe.save_toml("run_recipe.toml")

# Generate a co-locatable executable Python script
script_text = recipe.generate_python_script(
    counts_filename="FQ_COUNTS.xlsx",
    cal_filename="CAL.xlsx",
    output_filename="Reporte_Final.xlsx",
)

# Replay later on the same raw files
reloaded = RunRecipe.from_toml("run_recipe.toml")
proc_replay = reloaded.apply_to_batch(batch, process=True)
```

---

## Parsers & In-Memory (`bytes`) I/O

All parsers accept filesystem paths (`str`/`Path`), raw `bytes`, or binary streams (`BinaryIO`), making them compatible with both local Python scripts and browser/WASM execution (`stlite`).

### Agilent MassHunter (`src/icptools/parsers/agilent.py`)
- `parse_agilent_counts(source, sheet_name="Sheet1", batch_name=None, is_mapping=None, include_gas_mode=False)`
  - Disambiguates multi-gas collisions (`Fe56_NoGas` vs `Fe56_He`), extracts `CPS RSD`, reads dilution factors from explicit columns or comments (`DIL 1:100`, `x50`, `DF 10`).
- `parse_agilent_calibration(source, sheet_name="Sheet1")` + `apply_calibration_table(batch, cal_data_or_file, override_is=True)`
  - Normalizes `ppm`/`mg/L` ($\times 1000$), `ppb`/`ug/L` ($\times 1$), `ppt`/`ng/L` ($\times 0.001$) to $\mu\text{g/L}$.

### Generic Multi-Vendor CSV / TSV / Excel & ICP-OES (`src/icptools/parsers/generic.py`)
- `list_excel_sheets(source, filename=None)`
- `detect_delimiter(data: bytes)` (`,`, `;`, `\t`)
- `detect_header_row(data: bytes, filename="", sheet_name=0, delimiter=None)` (uses `csv.reader` so single-field preamble lines never break header scanning)
- `read_raw_table(source, *, filename=None, sheet_name=0, header_row=0, delimiter=None, decimal=".")`
- `parse_generic_counts(...)`: supports ICP-MS isotopes (`52 Cr [He]`, `Cr52`, `208Pb`) and ICP-OES wavelengths (`Fe 238.204`, `Ca 317.933 nm`), European decimal commas (`decimal=","`), and explicit column overrides (`sample_col`, `type_col`, `analyte_cols`, `istd_cols`).

### Sample Preparation Sheets (`src/icptools/parsers/prep.py`)
- `parse_sample_prep(source, sheet_name=0, filename=None)` and `apply_sample_prep(batch, prep_data, id_column=None, sheet_name=0, filename=None)`.
- Recognizes both **English** and **Spanish** column headers (`Sample ID`/`Muestra`, `Mass (g)`/`Masa (g)`, `% Humidity`/`% Humedad`, `Volume (mL)`/`Volumen (mL)`, `DF`/`Factor Dilución`, `Prep Group`/`Lote`, `Matrix`/`Matriz`, `Sample Type`/`Tipo Muestra`).
