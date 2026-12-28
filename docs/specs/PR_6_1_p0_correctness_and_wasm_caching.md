# Technical Specification: P0 Correctness, QA/QC Parity, Multi-Dilution Unit Consistency, ISTD Unassignment, WASM Caching & Test Hygiene

- **Slice ID:** `PR 6.1`
- **Target Branch:** `master` (direct vertical slice, pending user review before push)
- **Status:** Implemented
- **Author / Date:** `icptools` / 2026-12-28

---

## 1. References & Standards

- **ISO/IEC 17025:2017:** Control of data, traceability, configurable QC acceptance criteria, and validation of calculations (§7.5, §7.6, §7.7, §7.11).
- **US EPA / Analytical Methods:** EPA 200.8 / EPA 6020B (ICP-MS ISTD recovery, CCV, CRM, DUP RPD, MS recovery, MBLK).
- **Instrument / Vendor Format:** Applies across Agilent MassHunter and generic CSV/Excel exports, live Excel formula reports, HTML companion reports, and the Streamlit/`stlite` WASM workbench.

---

## 2. Mathematical Formulation & Unit Conventions

- **Unit Invariants:**
  - Instrument concentration in vial: $\mu\text{g/L}$.
  - Liquid final concentration: $\mu\text{g/L}$ or $\text{mg/L}$ ($\text{Conc}_{\text{final}} = \text{Conc}_{\text{inst}} \times \text{DF}$, divided by $1000$ for $\text{mg/L}$).
  - Solid dry-weight final concentration: $\text{mg/kg}$ ($\text{Conc}_{\text{final}} = \frac{\text{Conc}_{\text{inst}} \times (\text{Vol [mL]} / 1000) \times \text{DF}}{\text{Mass}_{\text{wet}} \text{[g]} \times (1 - \%\text{Humidity} / 100)}$).
- **Multi-Dilution Unit Consistency:**
  - Default sheet unit for each `DF_*x` tab in `export_multidilution_report`:
    1. Explicit `units[str(df_factor)]` (or `units[str(int(df_factor))]` when integer-valued), if provided.
    2. Explicit `unit` parameter, if provided.
    3. `"mg/kg"` if any active `UNKNOWN` sample has `matrix == SampleMatrix.SOLID`, otherwise `"ug/L"` (uniform across all `DF_*x` sheets so auto-ranging never mixes $\mu\text{g/L}$ and $\text{mg/L}$ silently).
  - When an explicit per-DF `units` mapping causes selected samples for the same analyte to span both $\mu\text{g/L}$ and $\text{mg/L}$, the unified column normalizes to `target_u = unit or "ug/L"` by multiplying by $1000$ ($\text{mg/L} \rightarrow \mu\text{g/L}$) or dividing by $1000$ ($\mu\text{g/L} \rightarrow \text{mg/L}$) on **numeric** Section 2 cells before applying the `< LoQ` text qualification.
- **Explicit ISTD Unassignment:**
  - `RunRecipe.analyte_to_is` uses the empty-string sentinel `""` (or `"(None)"`) to explicitly remove an analyte's internal standard pairing (`batch.analyte_to_is.pop(analyte, None)`), causing `Processor.perform_is_correction()` to use raw CPS directly.
- **Wash Sample Detection (`is_wash_sample`):**
  - Case-insensitive substring match against `("lavado", "wash", "rinse", "enjuague", "acid blank")` in `sample.sample_name` or `sample.sample_id`.

---

## 3. Excel Native Formula Parity Contract

Live native Excel formulas remain the **primary analytical deliverable** for `icptools`.

- **Exact Excel Formula(s):**
  - Uniform-unit multi-dilution unified cell (unchanged):
    ```excel
    ='DF_10x'!B5
    ```
  - Mixed-unit explicit-override multi-dilution unified cell (Section 2 numeric cells only, avoiding `#VALUE!`):
    ```excel
    =IF(('DF_100x'!F18*1000)<('DF_100x'!E18*1000), "< " & TEXT('DF_100x'!E18*1000, "0.00"), ROUND('DF_100x'!F18*1000, 2))
    ```
    (with factor `/1000` when converting `ug/L -> mg/L`, or no factor when source unit already matches `target_u`).
  - `Control de Calidad (QA-QC)` worksheet evaluates using caller-supplied `QCLimits` (`is_recovery`, `ccv`, `crm`, `spike`, `dup_rpd_max`).
  - `export_split_dilution_report` unified sheet subtitle reflects actual distinct dilution factors in `high_samples` (e.g., `1:100`, `1:50`, or `Diluidas`), and low-analyte number formats follow `decimals` or `_get_loq_format_and_decimals(instrument_loqs.get(a, 0.1))`.
- **LibreOffice Verification:**
  - Consolidated helper `tests/lo_helper.py::evaluate_workbook_with_libreoffice(xlsx_path)` runs LibreOffice headless with an isolated `-env:UserInstallation=<tmp_profile_uri>` for both `--convert-to ods` and `--convert-to xlsx`, asserting zero Excel errors (`#VALUE!`, `#REF!`, `#DIV/0!`, `#NAME?`, `#N/A`, `Err:`) and numerical parity against Python.

---

## 4. Public API & Data Model Contract

- `reporting.py`:
  - `is_wash_sample(sample: Sample) -> bool`
  - `_write_qc_worksheet(wb, batch, title="Control de Calidad (QA-QC)", qc_limits=None)`
  - `export_excel_formula_report(..., qc_limits=None)` (also returns `"sample_rows"` and `"analyte_col_info"` in `meta` when `return_metadata=True`)
  - `export_excel_formula_bytes(..., qc_limits=None)`
  - `export_split_dilution_report(..., qc_limits=None)`
  - `export_split_dilution_bytes(..., qc_limits=None)`
- `reporting_html.py`:
  - `_apply_theme(fig, title, height=360, *, streamlit_theme=False)`
  - `build_calibration_figure(processor, analyte, max_re_pct=15.0, *, streamlit_theme=False)`
  - `build_istd_stability_figure(batch, is_limits=(70.0, 120.0), *, streamlit_theme=False)`
  - `build_qc_summary_figure(qc_df, *, streamlit_theme=False)`
  - `render_html_report(..., qc_limits=None)` (propagates all `QCLimits` fields and passes `min_r2` to `templates/report.html`)
- `multidilution.py`:
  - `export_multidilution_report(..., unit=None, qc_limits=None)`
  - `export_multidilution_bytes(..., unit=None, qc_limits=None)`
- `profiles/recipe.py`:
  - `RunRecipe.apply_to_batch` honors `""` / `"(None)"` sentinel in `analyte_to_is` to unassign ISTDs.
  - `RunRecipe.generate_python_script` passes `qc_limits=recipe.qc_limits` (and `unit=recipe.unit` for `multidilution`).
- `profiles/profile.py`:
  - `LabProfile.apply_istd_preferences` skips empty `target_is` values cleanly.
- `app/helpers.py`:
  - `extract_analyte_method_from_df` emits `""` for `"(None)"` rows.
  - `extract_sample_overrides_from_df(batch, edited_df, *, base_batch=None)` emits minimal diffs when `base_batch` is given.
  - `build_client_preview_df` uses `is_wash_sample(s)` and a uniform unit in `multidilution` mode.
  - `export_workbook_bytes` / `export_html_bytes` forward `qc_limits=recipe.qc_limits` (and `unit=recipe.unit`).
- `app/streamlit_app.py`:
  - Two-tier `@st.cache_data` caching (`_cached_base_batch`, `_cached_processed_run` with `copy.deepcopy`).
  - Synced nonces (`samples_editor_nonce`, `loq_editor_nonce`, `method_editor_nonce`) and unsaved-edit banners.
  - Tab 3 ISTD selectbox includes `"(None)"`.
  - Plotly charts pass `streamlit_theme=True` for clean Light/Dark theme legibility.

---

## 5. Edge Cases, Guards & Diagnostics

- Missing `qc_limits` defaults to existing `QCEvaluator` / `run_diagnostics` defaults for full backward compatibility.
- `DUPLICATE` samples are excluded from `samples_by_name` in `export_multidilution_report` so unified links never turn blank when `client_samples` filters out `DUPLICATE`.
- Always `copy.deepcopy` cached `Batch` objects inside `_cached_processed_run` before applying `LabProfile` / `RunRecipe` mutations so cached base batches stay immutable across reruns.
- Empty/missing ISTD preferences never raise `KeyError` or corrupt `analyte_to_is`.

---

## 6. Golden Reference Example

1. **Custom `QCLimits` propagation:** Setting `QCLimits(ccv=(95.0, 105.0))` on a CCV recovering `92.0%` yields `PASS` under default `90–110%` and `FAIL` in both the Excel `Control de Calidad (QA-QC)` worksheet and HTML companion report under `95–105%`.
2. **Multi-dilution liquid 1x + 100x:** With no explicit `units` map, both `DF_1x` and `DF_100x` default to `ug/L`; `Reporte Unificado` links directly with matching `(ug/L)` header and exact LibreOffice parity (no 1000× discrepancy).
3. **ISTD unassignment:** `analyte_to_is={"Cr52": ""}` removes `Cr52` from `batch.analyte_to_is`, so `is_corrected_intensities["Cr52"] == raw_intensities["Cr52"]`.

---

## 7. Backward Compatibility & Deprecation Plan

- All new parameters (`qc_limits`, `unit`, `streamlit_theme`, `base_batch`) are optional with defaults preserving existing behavior.
- Existing `tests/golden/` snapshots remain untouched (within `1e-12` tolerance).
- **Intentional fix:** `export_multidilution_report` now defaults `DF_*x` sheets uniformly to `mg/kg` (solid) or `ug/L` (liquid) unless an explicit `units` map or `unit` override is provided, fixing the silent 1000× header/value mismatch.

---

## 8. Acceptance Criteria

- [ ] Spec reviewed against ISO/IEC 17025 and unit/formula parity invariants.
- [ ] Implementation added in target modules with strict `mypy` passing on `diagnostics`, `profiles`, `app`.
- [ ] Unit tests + worked reference tests pass.
- [ ] Headless LibreOffice Excel formula parity tests pass with 0 errors using isolated profile.
- [ ] Existing `tests/golden/` suite passes unchanged (within `1e-12`).
- [ ] `make check` (`ruff check`, `ruff format --check`, `mypy src/icptools`, `pytest`) and `make build-wasm` exit `0`.
