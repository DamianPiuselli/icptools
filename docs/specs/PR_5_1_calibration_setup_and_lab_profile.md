# Technical Specification: Dedicated Calibration Setup Matrix, Reusable `LabProfile` Calibration Tables & Full `RunRecipe` Reproducibility

- **Slice ID:** `PR 5.1`
- **Target Branch:** `feat/calibration-setup-and-lab-profile`
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017:** Control of data, method traceability, reproducibility of calibration curves, and validation of calculations (§7.5, §7.6, §7.7, §7.11).
- **US EPA / Analytical Methods:** EPA 200.8 / EPA 6020B multi-element ICP-MS calibration workflows (analyte × standard concentration matrices, per-analyte ISTD pairing, per-analyte variance weighting, instrumental LoQs).
- **Instrument / Vendor Formats:** Agilent MassHunter (`CAL.xlsx` / `FQ_COUNTS.xlsx`), Thermo Qtegra, PerkinElmer Syngistix, and generic wide CSV/Excel calibration matrices.

---

## 2. Mathematical Formulation & Unit Conventions

- **Unit Invariants:**
  - All calibration table concentrations in `LabProfile.calibration_table` and `RunRecipe.calibration_concentrations` are stored in **$\mu\text{g/L}$** (instrument vial units).
  - Certified `StandardMix` stock concentrations remain in **$\text{mg/L}$** (ppm).
- **StandardMix Matrix Generation:**
  - **Nominal mode** (`mode="nominal"`): given nominal value $C_{\text{nom}}$ ($\mu\text{g/L}$) and reference element $r$:
    $$C_{e} = \begin{cases} 0.0 & C_{\text{nom}} \le 0 \\ C_{\text{nom}} \cdot \frac{\text{stock}[e]}{\text{stock}[r]} & C_{\text{nom}} > 0 \end{cases}$$
  - **Dilution factor mode** (`mode="dilution"`): given dilution factor $\text{DF}$ from stock ($\text{mg/L}$):
    $$C_{e} = \begin{cases} 0.0 & \text{DF} \le 0 \\ \frac{\text{stock}[e] \cdot 1000.0}{\text{DF}} & \text{DF} > 0 \end{cases}$$
- **Non-Negative Validation:** Every concentration in `LabProfile.calibration_table` and `RunRecipe.calibration_concentrations` must satisfy $C \ge 0.0$; negative entries raise `ValueError`.

---

## 3. Excel Native Formula Parity Contract

This slice does **not** alter the Excel formula layout or regression math in `calibration.py` or `reporting.py`. All existing Excel formula invariants (`SLOPE`, `INTERCEPT`, `RSQ`, `SUMPRODUCT` WLS, zero `#VALUE!` text division) remain unchanged and continue to be verified via `tests/golden/` and headless LibreOffice Calc.

---

## 4. Public API & Data Model Contract

### 4.1 Extended `LabProfile` (`src/icptools/profiles/profile.py`)

New optional fields (100% backward-compatible with existing TOML files):

- `analyte_weightings: Dict[str, str] = field(default_factory=dict)` — validated against `VALID_WEIGHTINGS`.
- `high_analytes: List[str] = field(default_factory=list)`
- `low_analytes: List[str] = field(default_factory=list)`
- `high_units: str = "mg/L"`
- `low_units: str = "ug/L"`
- `calibration_table: Dict[str, Dict[str, float]] = field(default_factory=dict)` — `{level_key: {analyte_or_element: conc_ug_L}}`.

New TOML sections emitted by `to_toml()` (when non-empty) and parsed by `from_toml_text(...)`:

```toml
[analyte_weightings]
Cr52 = "blank_offset"
Pb208 = "1/x^2"

[analyte_groups]
high_analytes = ["Na23", "Mg24", "K39", "Ca44"]
low_analytes = ["Cr52", "Cu63", "As75", "Pb208"]
high_units = "mg/L"
low_units = "ug/L"

[calibration_table.1]
Cr = 0.0
Pb = 0.0

[calibration_table.2]
Cr = 1.0
Pb = 1.0
```

New methods:

- `apply_calibration_table(self, batch: Batch, *, overwrite: bool = False) -> Dict[str, str]`
  - Returns `{sample_id: matched_level_key}`.
  - Matches non-excluded `BLANK`/`STANDARD` samples using a 4-tier inference cascade:
    1. **Level attribute** (`s.level`): canonical number (`"1"`, `"1.5"`), plus case-insensitive `"Level <n>"`, `"L<n>"`, `"S<n>"`.
    2. **Exact name/ID**: case-insensitive trimmed match against `s.sample_id` or `s.sample_name`.
    3. **Blank / trailing number heuristic**: `BLANK` matches an all-zero level key; otherwise trailing digits in `sample_name`/`sample_id` (e.g., `"Std 2"` → `"2"`) match a numeric key.
    4. **Positional fallback**: only when Priorities 1–3 yield zero matches and `len(candidates) == len(self.calibration_table)`, sort candidates by `(level, seq_idx)` and keys naturally (numeric first, then lexicographic) and pair 1-to-1.
  - Resolves analyte concentrations by exact `analyte_name` first, then case-insensitive `analyte.element`.
- `apply_to_batch(self, batch: Batch, *, overwrite_calibration: bool = False) -> Dict[str, str]`
  - Applies `apply_istd_preferences`, merges `analyte_weightings` without clobbering existing batch overrides, and calls `apply_calibration_table`.
- `@classmethod def from_batch(...) -> "LabProfile"`
  - Snapshots a processed/configured `Batch` (and optional `Processor`) into a reusable `LabProfile`, with explicit toggles (`include_istd`, `key_istd_by_element`, `include_analyte_weightings`, `include_loqs`, `include_calibration_table`, `include_analyte_groups`).

### 4.2 Extended `RunRecipe` (`src/icptools/profiles/recipe.py`)

- `SampleOverride.level: Optional[float] = None` — serialized under `[[sample_overrides]]`, applied in `apply_to_batch`.
- `RunRecipe.calibration_concentrations: Dict[str, Dict[str, float]] = field(default_factory=dict)` — `{sample_id: {analyte_name: conc_ug_L}}`, serialized under `[calibration.concentrations.<sample_id>]`.
- Replay order in `RunRecipe.apply_to_batch(...)`:
  1. `batch.reset_exclusions()`
  2. `sample_overrides` (so edited `sample_type`, `level`, `matrix`, prep math, `client_name`, and `excluded` are applied **before** calibration)
  3. `analyte_to_is` and `analyte_weightings`
  4. `standard_mix_name` + `standard_mix_levels` (if configured)
  5. `calibration_concentrations` (if non-empty, authoritative): clears quantitative `known_concentrations` **only** on `BLANK`/`STANDARD` samples (never touching `QC`/`CCV`/`CRM`/`SPIKE` samples), then applies the recorded matrix
  6. `excluded_samples` and `excluded_cal_points`
  7. `Processor(batch, weighting=self.default_weighting).process()`
- `RunRecipe.from_batch(...)` captures `calibration_concentrations` from every non-excluded `BLANK`/`STANDARD` sample with quantitative `known_concentrations`.
- `RunRecipe.generate_python_script(..., cal_filename=None)` reproduces manual or profile-derived calibrations identically without requiring `CAL.xlsx`.

### 4.3 Pure-Python Workbench Helpers (`src/icptools/app/helpers.py`)

Zero `streamlit` dependency, strict `mypy`, PyArrow/WASM-safe native Python scalars:

- Updated `build_samples_editor_df` / `extract_sample_overrides_from_df` to include editable `"Level"`.
- `get_calibration_standards(batch)`
- `extract_calibration_concentrations_from_batch(batch)`
- `build_calibration_matrix_df(batch)` / `extract_calibration_matrix_from_df(batch, edited_df)`
- `build_analyte_method_df(batch, default_weighting, instrument_loqs)` / `extract_analyte_method_from_df(edited_df)`
- `build_standard_mix_matrix(batch, mix, levels, *, mode="nominal", reference_element=None)`
- `parse_calibration_file_to_matrix(batch, data, filename, *, sheet_name=0)` (supports Agilent `CAL.xlsx` and wide CSV/Excel matrices)

### 4.4 7-Tab Workbench (`src/icptools/app/streamlit_app.py`)

- `0. Import`
- `1. Samples & prep` (adds editable `Level` column)
- `2. Calibration setup` (upload `CAL.xlsx`/CSV, generate from `StandardMix`, apply from `LabProfile`, editable Analyte × Standard matrix, bulk Analyte Method Table, and save `LabProfile.toml`)
- `3. Curves & fit` (regression summary, curve + `%RE` plots, per-analyte point exclusion)
- `4. QA/QC & diagnostics`
- `5. Results & dilutions`
- `6. Export & profile` (Excel, HTML, `RunRecipe.toml` with full calibration concentrations, `process_run.py`, and configurable `LabProfile.toml` download)

CRM/QC reference materials in `LabProfile` are intentionally deferred to a future slice.

---

## 5. Edge Cases, Guards & Diagnostics

- Missing `sample_id` in `calibration_concentrations` is ignored safely rather than crashing replay.
- `QC`/`CCV`/`CRM`/`SPIKE` samples retain their `known_concentrations` when `calibration_concentrations` is applied.
- Piecewise calibration (e.g., Hg calibrated in separate vials) is supported via blank/`NaN` cells in the matrix DataFrame.
- Sidebar `LabProfile` uploader is gated by a content signature (`_loaded_profile_sig`) so uploaded profiles apply defaults once without overwriting subsequent analyst edits on Streamlit reruns.
- Dynamic `st.data_editor` widgets use session nonces (`cal_editor_nonce`, `method_editor_nonce`) incremented on programmatic fills/resets to prevent stale state.
- Negative concentrations raise `ValueError` in `LabProfile` and `RunRecipe` constructors and are rejected during matrix extraction.

---

## 6. Golden Reference Example

Given a batch without `CAL.xlsx` containing standards `S0` (`BLANK`, `Level=1`), `S1` (`STANDARD`, `Level=2`), `S2` (`STANDARD`, `Level=3`), and analytes `Cr52`, `Pb208`:
- Storing `calibration_concentrations = {"S0": {"Cr52": 0.0, "Pb208": 0.0}, "S1": {"Cr52": 1.0, "Pb208": 0.5}, "S2": {"Cr52": 10.0, "Pb208": 5.0}}` in `RunRecipe` and replaying via `generate_python_script(cal_filename=None)` produces identical slopes, intercepts, and $R^2$ values to imperative `Processor.process()` and emits an Excel report with 0 formula errors.

---

## 7. Backward Compatibility & Deprecation Plan

- All existing `LabProfile` and `RunRecipe` TOML files without the new sections continue to load unchanged with empty defaults.
- All `v0.1.0` public APIs and `tests/golden/` remain unchanged.

---

## 8. Acceptance Criteria

- [x] Spec reviewed against ISO/IEC 17025 and unit/formula parity invariants.
- [x] `LabProfile` extensions (`analyte_weightings`, `analyte_groups`, `calibration_table`, `apply_calibration_table`, `apply_to_batch`, `from_batch`) implemented with strict `mypy`.
- [x] `RunRecipe` extensions (`SampleOverride.level`, `calibration_concentrations`, updated replay order, `from_batch`, `cal_filename=None` codegen) implemented with strict `mypy`.
- [x] Pure-Python workbench helpers and guidance updated (zero `streamlit` import, strict `mypy`).
- [x] 7-tab Streamlit workbench implemented with dedicated Calibration Setup matrix, bulk method table, gated sidebar profile load, and `LabProfile.toml` generation.
- [x] `examples/profiles/example_lab_profile.toml`, `docs/profiles_recipes_and_parsers.md`, and `README.md` updated.
- [x] Tests pass across `tests/test_profiles_and_recipes.py`, `tests/test_app_helpers.py`, `tests/test_app_smoke.py`, `tests/golden/`, and `make check` + `make build-wasm`.
