# Lab Profiles, Run Recipes & Multi-Vendor Parsers

---

## `LabProfile.toml` (Reusable Laboratory Configuration)

A `LabProfile` stores reusable defaults across batches: lab branding, default weighting, preferred ISTD pairings (matched by analyte name or element symbol), per-analyte weighting overrides (`[analyte_weightings]`), default instrumental LoQs ($\mu\text{g/L}$), split-dilution analyte groups (`[analyte_groups]`), hybrid calibration intent (`[calibration_mix]` + element-keyed `[calibration_table.<level>]` overrides/additions in $\mu\text{g/L}$), QA/QC limits, and custom `StandardMix` stocks.

See [`examples/profiles/example_lab_profile.toml`](../examples/profiles/example_lab_profile.toml):

```python
from icptools import LabProfile, QCLimits, StandardMix

profile = LabProfile.from_toml("examples/profiles/example_lab_profile.toml")

# Apply ISTDs, per-analyte weightings, expand [calibration_mix], and overlay [calibration_table]
matched = profile.apply_to_batch(batch, overwrite_calibration=False)
print("Matched standards:", matched)

# First-run capture: hybrid [calibration_mix] + only manual additions/tweaks in [calibration_table]
saved_profile = LabProfile.from_batch(
    batch,
    proc,
    name="Environmental & Trace Metals Laboratory",
    short_name="ETML",
    instrument_loqs=loqs,
    standard_mix_name="Merck_Certipur_VI",
    standard_mix_mode="nominal",
    standard_mix_levels={"S0": 0.0, "S1": 1.0, "S2": 10.0, "S3": 50.0, "S4": 100.0},
    high_analytes=["Na23", "Mg24", "K39", "Ca44"],
    low_analytes=["Cr52", "Cu63", "As75", "Pb208"],
    key_istd_by_element=True,
    key_calibration_by_element=True,
)
saved_profile.save_toml("my_lab_profile.toml")
```

When applying a saved calibration profile, `apply_calibration_table()` expands `[calibration_mix]` across **whatever analytes are present in the new batch** (so elements from the bottle that were not measured in the original batch still auto-populate), then overlays `[calibration_table]` entries (manual additions like single-element `Hg` or tweaked levels). Both passes use a 4-tier inference cascade:
1. `sample.level` (canonical numeric key, `"Level <n>"`, `"L<n>"`, `"S<n>"`).
2. Exact case-insensitive match of `sample_id` or `sample_name`.
3. `BLANK` samples matching an all-zero level key, or trailing digits matching a numeric key.
4. Positional fallback only if Tiers 1–3 find zero matches and the standard count equals the profile key count.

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

A `RunRecipe` captures every analyst decision for one batch—parser settings, sample overrides (including editable `SampleOverride.level`), sample exclusions, client names, prep overrides, per-analyte weightings, ISTD mappings, **full per-standard calibration concentrations (`[calibration.concentrations."<sample_id>"]`)**, excluded calibration points, LoQs, report mode, QC limits, and audit notes—so manual or profile-derived calibrations replay identically even without `CAL.xlsx`:

```python
from icptools import RunRecipe

# Capture from a processed batch (automatically records calibration_concentrations)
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

# Generate a co-locatable executable Python script (pass cal_filename=None if no CAL.xlsx was used)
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
