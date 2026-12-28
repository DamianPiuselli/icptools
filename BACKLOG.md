# icptools Development Backlog

Roadmap for evolving **icptools** from a script-first ICP-MS/ICP-OES processing library (`v0.1.0`) into an ISO/IEC 17025-aligned, browser-ready analytical workbench (`v1.0`) while preserving live native Excel formula reports as the primary deliverable.

---

## Phase 0: Agent-Driven Development Setup

- [x] **Golden Numerical & Excel Formula Regression Suite (`tests/golden/`)**
  - Freeze deterministic `v0.1.0` outputs (`environmental_water_ols`, `environmental_water_blank_offset`, `synthetic_mixed_matrix`, `solid_moisture_and_qc`) to `1e-12` tolerance, plus headless LibreOffice Excel formula parity checks (`0` errors).
- [x] **Modern Toolchain & CI (`ruff` + `mypy` + `pytest` + `Makefile`)**
  - Configure `pyproject.toml` (`requires-python >= 3.10`, `ruff`, incremental `mypy`, `pytest` markers), `Makefile` (`make check`), and GitHub Actions workflows (`.github/workflows/lint.yml`, `.github/workflows/main.yml`).
- [x] **Specs, Workflow Skill & Agent Rules**
  - Add `docs/specs/TEMPLATE.md`, `.agents/skills/icptools-dev-workflow/SKILL.md`, this slice-by-slice backlog, and update `AGENTS.md` with relative links and developer pipeline guidance.

---

## Phase 1: Core ICP-MS Analytical Engine & Excel Formula Parity

- [x] **PR 1.1 — Correct Weighted Calibration (`1/x`, `1/x^2`, `blank_offset`), Diagnostics & Native Excel WLS Parity** (`feat/weighted-calibration-parity`)
  - *Depends on:* Phase 0
  - *Scope:* Spec in `docs/specs/`; fix `weighting="1/x"` to use true variance weighting ($w_i = 1/\sqrt{x_i}$ in `np.polyfit`, minimizing $\sum \frac{1}{x_i}(y_i - \hat{y}_i)^2$) and add explicit `weighting="1/x^2"` ($w_i = 1/x_i$); add regression diagnostics (`residuals`, `pct_re`, `see`, `max_std_conc`, `min_std_conc`, `bec`) and blank-based LoD/LoQ estimator ($3\sigma/m$, $10\sigma/m$); emit live native Excel WLS formulas verified against Python via headless LibreOffice.
  - *Acceptance:* LibreOffice-evaluated Excel cells match Python for `none`, `blank_offset`, `1/x`, and `1/x^2`; existing `tests/golden/` unchanged; `make check` passes.

- [x] **PR 1.2 — Non-Destructive Exclusions, Client Name Mapping & Structured Diagnostics** (`feat/exclusions-and-diagnostics`)
  - *Depends on:* Phase 0 *(can run in parallel with PR 1.1)*
  - *Scope:* Spec in `docs/specs/`; add `Sample.excluded: bool = False`, `Sample.client_name: Optional[str] = None`, and `Batch.excluded_cal_points: Dict[str, List[str]]`; create `src/icptools/diagnostics.py` (strict `mypy`) emitting structured ICP-MS alerts (ISTD recovery drift/suppression, high CPS RSD, calibrator `%RE > 15%`, over-range `> Max Std`, significant `MBLK` vs. LoQ, unpaired duplicates).
  - *Acceptance:* Excluded samples/standards are preserved for audit while omitted from fits/reports; `tests/golden/` unchanged; `make check` passes.

- [x] **PR 1.3 — In-Memory (`bytes`) I/O, Generic Multi-Vendor Reader & Complete Multi-Dilution QA/QC Sheet** (`feat/inmemory-io-and-generic-reader`)
  - *Depends on:* PR 1.2
  - *Scope:* Spec in `docs/specs/`; accept `bytes`/`BytesIO` and sheet selection in `parse_agilent_counts`, `parse_agilent_calibration`, `parse_sample_prep`, and all Excel exporters (`export_excel_formula_report`, `export_split_dilution_report`, `export_multidilution_report`); add `src/icptools/parsers/generic.py` for CSV/TSV/Excel tables (Thermo, PerkinElmer, ICP-OES) with header-row/delimiter detection and column mapping; complete the QA/QC table rendering in `export_multidilution_report(include_qc_sheet=True)`.
  - *Acceptance:* File-path and in-memory `bytes` paths produce identical `Batch` and workbook outputs; `make check` passes.

---

## Phase 2: Reproducible Profiles, Recipes & HTML Reporting

- [x] **PR 2.1 — `LabProfile`, `RunRecipe` (TOML), `StandardMix` Catalog & `process_run.py` Generator** (`feat/profiles-and-recipes`)
  - *Depends on:* PR 1.1, PR 1.2, PR 1.3
  - *Scope:* Spec in `docs/specs/`; implement `src/icptools/profiles/` (strict `mypy`) with TOML `LabProfile` (lab name/logo, `StandardMix` presets such as Merck Certipur VI, preferred ISTD mappings, default LoQs, QA/QC limits) and deterministic `RunRecipe` (`to_toml`, `from_toml_text`, `apply_to_batch`, `from_batch`); add a generator emitting co-locatable `process_run.py` scripts matching `AGENTS.md`.
  - *Acceptance:* Round-trip `RunRecipe` replay matches imperative processing to `1e-12`; `make check` passes.

- [x] **PR 2.2 — Standalone Interactive HTML Report (`Plotly` + `Jinja2`)** (`feat/html-reporting`)
  - *Depends on:* PR 1.1, PR 1.2
  - *Scope:* Spec in `docs/specs/`; add `src/icptools/reporting_html.py` and Jinja2 templates using the Cobalt/Navy Light/Dark design system (online & offline Plotly bundle modes); include run KPIs, `< LoQ` client table, calibration curves & `%RE` residuals, ISTD recovery vs. injection order, QA/QC dashboard, and diagnostics alerts.
  - *Acceptance:* Offline/online HTML renders cleanly with valid self-contained markup; `make check` passes.

---

## Phase 3: Interactive Browser Workbench (`icptools-app`, English UI)

- [x] **PR 3.1 — Pure-Python Workbench Helpers & Guidance** (`feat/app-helpers-and-guidance`)
  - *Depends on:* PR 2.1, PR 2.2
  - *Scope:* Spec in `docs/specs/`; implement `src/icptools/app/helpers.py` (zero `streamlit` dependency, strict `mypy`: in-memory loaders, ICP-MS action cues, Plotly diagnostic figures, 3 built-in demo batches — Split-Dilution Environmental Water, Digested Soils with Moisture & MBLK, Mixed-Matrix with StandardMix & QA/QC) and `src/icptools/app/guidance.py` (tooltips, glossary, guardrails, pre-export ISO 17025 checklist).
  - *Acceptance:* Unit tests cover all helpers, cues, demos, and export byte streams; `make check` passes.

- [x] **PR 3.2 — 6-Tab Streamlit Workbench & `AppTest` Smoke Suite** (`feat/streamlit-workbench`)
  - *Depends on:* PR 3.1
  - *Scope:* Add optional `[project.optional-dependencies].app` (`streamlit`, `plotly`, `jinja2`, `pillow`) and `icptools-app` CLI entry point; build `src/icptools/app/streamlit_app.py`, `cli.py`, and `.streamlit/config.toml` (Cobalt/Navy Light/Dark theme) with landing page, persistent context strip, and 6 lazy tabs (0. Method & Import, 1. Samples/Prep & Triage, 2. Calibration & ISTD, 3. QA/QC & Diagnostics, 4. Results/LoQ & Multi-Dilution, 5. Export & Recipe); add `tests/test_app_smoke.py`.
  - *Acceptance:* `AppTest` smoke suite loads landing page, all 3 demos, all 6 tabs, and Excel/HTML/TOML/`process_run.py` downloads with zero exceptions; `make check` passes.

---

## Phase 4: Zero-Install WASM (`stlite`) Deployment

- [x] **PR 4.1 — `stlite` Browser Bundle & GitHub Pages CI** (`feat/wasm-stlite-deploy`)
  - *Depends on:* PR 3.2
  - *Scope:* Add `web/index.html` (`@stlite/browser@1.13.0`, Light/Dark boot banner), `scripts/build_wasm_site.py` (wheel build + `__BUILD_ID__` cache busting), and `.github/workflows/pages.yml`; audit PyArrow/JSON WASM serialization (native Python scalars in DataFrame metadata).
  - *Acceptance:* `build_wasm_site.py` builds a valid `_site/` bundle and all core/app smoke tests pass; `make check` passes.

---

## Phase 5: ICP-MS Native Calibration Setup & Method Profiles

- [x] **PR 5.1 — Dedicated Calibration Setup Matrix, Reusable `LabProfile` Calibration Tables & Full `RunRecipe` Reproducibility** (`feat/calibration-setup-and-lab-profile`)
  - *Depends on:* PR 2.1, PR 3.2
  - *Scope:* Spec in `docs/specs/PR_5_1_calibration_setup_and_lab_profile.md`; extend `LabProfile` with `analyte_weightings`, `high_analytes`/`low_analytes`/`high_units`/`low_units`, reusable `calibration_table`, 4-tier `apply_calibration_table()` inference, `apply_to_batch()`, and `from_batch()`; extend `RunRecipe` with `SampleOverride.level` and `calibration_concentrations` for full calibration reproducibility without `CAL.xlsx`; upgrade workbench to 7 tabs with dedicated `Calibration setup` Analyte × Standard matrix, bulk Analyte Method Table, and first-run `LabProfile.toml` export.
  - *Acceptance:* Round-trip `LabProfile` and `RunRecipe` replay (including `cal_filename=None` generated scripts) match imperative processing; all 3 demos render all 7 tabs cleanly; `make check` and `make build-wasm` pass.

- [x] **PR 5.2 — Generic CSV/Excel Column Mapping & ISTD Role Editor in Tab 0** (`feat/generic-column-mapping`)
  - *Depends on:* PR 1.3, PR 5.1
  - *Scope:* Add `infer_generic_column_mapping()`, bare-element numeric detection, gas-mode-first ISTD pairing, and explicit role overrides (`Analyte`/`ISTD`/`Ignore`) in `parsers/generic.py`; persist `[recipe.columns]` in `RunRecipe` and generated `process_run.py`; expose metadata dropdowns and editable column-role table directly in Tab 0 when `parser_mode == "generic"`.
  - *Acceptance:* Unmarked ISTDs can be promoted (and false-tagged ISTDs demoted) directly in Tab 0; all tests, strict `mypy`, and WASM build pass.

- [x] **PR 5.3 — Hybrid `[calibration_mix]` `LabProfile` Storage & Tab 2 Auto-Assign Best ISTD** (`feat/hybrid-lab-profile-and-auto-istd`)
  - *Depends on:* PR 5.1, PR 5.2
  - *Scope:* Store compact `[calibration_mix]` intent (`standard_mix`, `mode`, `levels`) plus element-keyed `[calibration_table]` overrides/additions in `LabProfile` (expanding across all analytes present in future runs and preserving custom `standard_mixes` on re-export); add `auto_assign_best_istds()` helper (with standard atomic-mass fallback for bare-element/OES headers) and **Auto-assign best ISTD** button beside **Suggest LoQs from blanks** in Tab 2.
  - *Acceptance:* Cross-batch Monday→Thursday mix expansion, dilution mode, overrides, custom mix preservation, and Tab 2 auto-ISTD button all pass `make check` and `make build-wasm`.

---

## Phase 6: Real-World Workflow Refinement & Polish

- [x] **PR 6.1 — P0: Correctness, QA/QC Parity, Multi-Dilution Unit Consistency, ISTD Unassignment, WASM Caching & Test Hygiene**
  - *Depends on:* Phase 5
  - *Scope:* Spec in `docs/specs/PR_6_1_p0_correctness_and_wasm_caching.md`; propagate `QCLimits` to Excel and HTML exports; fix `export_multidilution_report` unit-header mismatch and `DUPLICATE` linking; support explicit `"(None)"` ISTD unassignment; replace hardcoded wash/decimal/dilution strings; add `streamlit_theme=True` for Dark Mode Plotly legibility; add two-tier `@st.cache_data` caching, minimal `SampleOverride` diffing, synced nonces, and unsaved-edit banners in `streamlit_app.py`; consolidate LibreOffice headless helper with isolated `-env:UserInstallation`.
  - *Acceptance:* `make check` (including isolated LibreOffice parity) and `make build-wasm` exit `0`.

- [x] **PR 6.2 — P1: Real-World Lab Workflows (`local_data` Parity)**
  - *Depends on:* PR 6.1
  - *Scope:* `QC`/`SPIKE` target editor in Tab 4; job/`prep_group` and analyte-subset filter in Tab 5; `SampleMatrix.FILM` (total mass `µg`), `% solids`, and `client_name` in `prep.py`; merge-mode `StandardMix` for piecewise calibration (e.g., Hg); *"Set LoQ = lowest std"* and bulk prep toolbar in Tab 1.

- [x] **PR 6.3 — P2: ICP-MS / ICP-OES Analytical Depth**
  - *Depends on:* PR 6.2
  - *Scope:* Long-format ICP-OES CSV/Excel parser; multi-isotope / multi-wavelength interference comparison and preferred-line selector; capture `Acq. Date-Time` and non-destructive `Rjct`; log–log curve toggle and unknown sample overlay in Tab 3.

- [x] **PR 6.4 — P3: Architecture, Helper Deduplication, Strict Typing & Full CLI Parity**
  - *Depends on:* PR 6.3
  - *Scope:* Split `streamlit_app.py` (`app/state.py`, `app/demos.py`, `app/tabs/*.py`), `helpers.py`, and `reporting.py` (`excel_styles.py`); centralize ISTD/DUP/LoQ helpers in `icptools.utils`; expand strict `mypy` across `icptools` and `icptools.*`; upgrade `icptools` CLI (`--profile`, `--recipe`, `--generic`, `--mode`, `--html`, `diagnostics --fail-on-error`). *(Spanish report localization intentionally omitted per user preference.)*
