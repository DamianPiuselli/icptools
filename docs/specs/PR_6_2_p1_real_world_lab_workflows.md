# Technical Specification: P1 Real-World Lab Workflows (`local_data` Parity)

- **Slice ID:** `PR 6.2`
- **Target Branch:** `master` (pending user review before push)
- **Status:** Implemented
- **Author / Date:** `icptools` / 2026-12-28

---

## 1. References & Standards

- **ISO/IEC 17025:2017:** Traceable sample preparation calculations, QA/QC target verification (`CCV`/`CRM`/`SPIKE`), and job-scoped client reporting (§7.5, §7.6, §7.7, §7.8).
- **US EPA 200.8 / 6020B:** Method blank subtraction by preparation group (`prep_group`), check-standard recovery, and matrix spike recovery.
- **Lab Workflows Addressed:** Real-world runs in `local_data/` — thin-film total mass (`SampleMatrix.FILM`), sludge `% solids`, prep-sheet `client_name`, piecewise `Hg` + multi-element curves, multi-client sequence splitting (`prep_groups` + `analytes`), and lowest-standard LoQs.

---

## 2. Mathematical Formulation & Unit Conventions

- **Liquid (`SampleMatrix.LIQUID`):**
  - Default $\mu\text{g/L}$: $\text{Conc}_{\text{final}} = \text{Conc}_{\text{active}} \times \text{DF}$.
  - $\text{mg/L}$: divide by $1000$.
- **Solid (`SampleMatrix.SOLID`, dry-weight basis):**
  - Default $\text{mg/kg}$:
    $$\text{Conc}_{\text{final}} = \frac{\text{Conc}_{\text{active}} \times (\text{Vol [mL]} / 1000) \times \text{DF}}{\text{Mass}_{\text{wet}} \text{[g]} \times (1 - \%\text{Humidity} / 100)}$$
  - $\text{g/kg}$: divide $\text{mg/kg}$ by $1000$.
  - $\% \text{ w/w}$: divide $\text{mg/kg}$ by $10000$.
  - `% Solids` input converts to $\%\text{Humidity} = 100.0 - \%\text{Solids}$ when $0 < \%\text{Solids} \le 100$.
- **Film / Filter / Swab (`SampleMatrix.FILM`, total mass):**
  - Default $\mu\text{g}$:
    $$\text{Mass}_{\text{total}} = \text{Conc}_{\text{active}} \times (\text{Vol [mL]} / 1000) \times \text{DF}$$
  - $\text{mg}$: divide $\mu\text{g}$ by $1000$.
  - Method LoQ uses the identical scaling on $\text{LoQ}_{\text{inst}}$.

---

## 3. Excel Native Formula Parity Contract

- **Section 2 Metadata Columns:**
  - `has_solid`: `Sample ID | Type | Matrix | Dilution | Mass (g) | % Humidity | Vol (mL)` (`Vol` = col `G`).
  - `has_film and not has_solid`: `Sample ID | Type | Matrix | Dilution | Vol (mL)` (`Vol` = col `E`).
  - Liquid-only: `Sample ID | Type | Matrix | Dilution`.
- **Exact Excel Formulas:**
  - `SampleMatrix.FILM` (`ug`): `=(({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})`
  - `SampleMatrix.FILM` (`mg`): `=((({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r}))/1000`
  - `SampleMatrix.SOLID` (`g/kg`): `=((({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})/({mass_col_letter}{r}*(1-{hum_col_letter}{r}/100)))/1000`
  - `SampleMatrix.SOLID` (`% w/w`): `=((({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})/({mass_col_letter}{r}*(1-{hum_col_letter}{r}/100)))/10000`
  - Matching divisors apply to numeric `Sample LoQ` cells; Section 3 `< LoQ` formatting never divides text.
- **LibreOffice Verification:** Both `FILM` (`ug`/`mg`) and `SOLID` (`g/kg`, `% w/w`) verified via `tests/lo_helper.py::evaluate_workbook_with_libreoffice` with `0` errors.

---

## 4. Public API & Data Model Contract

- `models.py`: `SampleMatrix.FILM = "Film"`.
- `pipeline.py`: `calculate_final_concentrations` supports `SampleMatrix.FILM` (total $\mu\text{g}$).
- `parsers/prep.py`: adds `client_name`, `percent_solids`, `parent_sample_id` synonyms, `FILM` matrix aliases, and `DUP`/`SPIKE` sample types.
- `reporting.py` / `multidilution.py` / `reporting_html.py`:
  - `export_excel_formula_report` supports `FILM`, `ug`, `mg`, `g/kg`, `% w/w`.
  - `export_multidilution_report` / `_bytes` accept optional `samples` and `analytes`.
  - `render_html_report` accepts optional `samples` and renders `FILM` / `g/kg` / `% w/w`.
- `profiles/recipe.py`:
  - `SampleOverride.expected_concentrations: Dict[str, float]` and `spike_concentrations: Dict[str, float]` serialized as TOML 1.0 inline tables.
  - `RunRecipe.prep_groups: List[str]` persisted under `[report]` and honored in `generate_python_script`.
- `app/helpers.py`:
  - `merge_calibration_matrices`, `suggest_loqs_from_lowest_std`, `apply_bulk_prep_to_df`, `auto_exclude_washes_in_df`, `build_qc_targets_df`, `extract_qc_targets_from_df`, `populate_qc_targets_from_standard`, `merge_qc_targets_into_overrides`, `resolve_scoped_sample_ids`.
- `app/streamlit_app.py`:
  - Tab 1 bulk prep & auto-exclude washes toolbar (with `% Humidity` / `% Solids` input).
  - Tab 2 Merge vs. Replace calibration write mode + *"Set LoQ = lowest std"*.
  - Tab 4 QC & Matrix Spike targets editor + *"Fill QC rows from standard"* shortcut.
  - Tab 5 expanded units (`g/kg`, `% w/w`, `ug`, `mg`), Output Scope (`Reported analytes` & `Filter by Prep Group`), and *"Set LoQ = lowest std"*.

---

## 5. Edge Cases, Guards & Diagnostics

- Tab 1 sample edits preserve `expected_concentrations`/`spike_concentrations` set in Tab 4 (and vice versa).
- `% Solids` is only converted when `percent_humidity` is absent on that row and `0 < solids <= 100`.
- `prep_groups` filtering includes matching `METHOD_BLANK` samples in Excel formula sheets so blank subtraction stays intact.

---

## 6. Golden Reference Example

- **Thin film (`SampleMatrix.FILM`):** `Conc_active = 20.0 ug/L`, `Vol = 100.0 mL`, `DF = 10.0` → `20.0 * 0.1 * 10.0 = 20.0 ug` (`0.020 mg`).
- **Solid ore (`% w/w`):** `Final = 50000.0 mg/kg` → `50.0 g/kg` → `5.00 % w/w`.

---

## 7. Backward Compatibility & Deprecation Plan

- All new fields/parameters are optional with defaults preserving `v0.1.0` and `PR 6.1` behavior.
- Existing `tests/golden/` snapshots remain untouched within `1e-12`.

---

## 8. Acceptance Criteria

- [ ] Spec reviewed against ISO/IEC 17025 and formula parity invariants.
- [ ] Strict `mypy` passes on `diagnostics`, `profiles`, `app`.
- [ ] LibreOffice parity passes for `SampleMatrix.FILM` (`ug`/`mg`) and `SampleMatrix.SOLID` (`g/kg`, `% w/w`).
- [ ] `make check` and `make build-wasm` exit `0`.
