---
name: icptools-dev-workflow
description: >-
  Developer workflow for maintaining and extending the icptools library, its live Excel
  formula engine, TOML profiles/recipes, HTML reporting, and browser workbench (Streamlit/stlite).
  Enforces spec-first design, Python-to-Excel formula parity verified with LibreOffice,
  non-destructive exclusions, strict mypy on modular packages, golden regression protection,
  and make check verification gates.
---

# `icptools` Developer Workflow Skill

Use this skill whenever **modifying, refactoring, or extending the `icptools` codebase**.

## Architecture Map

Keep concerns cleanly separated across package boundaries under `src/icptools/`:
- **`models.py`**: Domain entities (`Batch`, `Sample`, `Analyte`, `SampleType`, `SampleMatrix`, `StandardMix`).
- **`calibration.py`**: Weighted/unweighted regression models (`none`, `blank_offset`, `1/x`, `1/x^2`) and curve diagnostics (`%RE`, BEC, LoD/LoQ).
- **`pipeline.py`**: `Processor` pipeline (`IS recovery` → `IS correction` → `Calibration` → `Method blank subtraction` → `Final dilution/dry-weight math`).
- **`qc.py`**: ISO 17025 / EPA QA/QC evaluation (`ISTD`, `CCV`, `CRM`, `DUP` RPD, `SPIKE` recovery).
- **`multidilution.py`**: Auto-ranging optimal dilution selection and multi-dilution workbook generation.
- **`diagnostics.py`** *(Phase 1)*: Structured ICP-MS diagnostic alerts (strict `mypy`).
- **`parsers/`**: Instrument counts, calibration tables, sample prep logs, and generic CSV/Excel readers (`bytes` + path support).
- **`profiles/`** *(Phase 2)*: External TOML `LabProfile` and deterministic `RunRecipe` (strict `mypy`).
- **`reporting.py` / `reporting_html.py`**: Live native Excel formula engine (primary deliverable) and standalone Plotly/Jinja2 HTML reports.
- **`app/`** *(Phase 3)*: Pure-Python `helpers.py`, `guidance.py`, `streamlit_app.py`, and `cli.py` (strict `mypy`, zero `streamlit` import in `helpers.py`/`guidance.py`).

## Vertical-Slice PR Workflow

1. **Select Atomic Slice**
   - Pick a single-concern slice from [`BACKLOG.md`](../../../BACKLOG.md) and keep changes focused.

2. **Spec First (`docs/specs/`)**
   - Before adding new mathematical estimators, weighting models, Excel formula layouts, parsers, or TOML schemas, author a 1-page spec in `docs/specs/` using [`docs/specs/TEMPLATE.md`](../../../docs/specs/TEMPLATE.md).
   - Document exact equations, unit conventions ($\mu\text{g/L}$, $\text{mg/L}$, $\text{mg/kg}$ dry weight), **exact native Excel formulas**, and edge-case guards.

3. **Respect Core Invariants**
   - **Python ↔ Excel formula parity:** Every calculation change MUST preserve exact numerical parity with the live Excel workbook and be verified via headless LibreOffice (`0` `#VALUE!`, `#REF!`, `#DIV/0!`, `#NAME?`, `#N/A`, or `Err:` cells). Never divide formatted `"< LoQ"` strings.
   - **Strict unit boundaries:** Instrument concentrations stay in $\mu\text{g/L}$; unit conversions happen on numeric cells only.
   - **Non-destructive exclusions:** Never delete samples or calibration points from `Batch`; flag them so audit trails, Excel exports, and `RunRecipe` stay traceable.
   - **In-memory / WASM readiness:** Library parsers/exporters and `app/helpers.py` must support `bytes`/`BytesIO` without assuming writable project directories. Store native Python scalars in any DataFrame/session metadata serialized by PyArrow/WASM.
   - **Strict typing on modular packages:** Keep `icptools.diagnostics`, `icptools.profiles.*`, and `icptools.app.*` compliant with `disallow_untyped_defs = true` and `no_implicit_optional = true`.
   - **English UI/code defaults:** New code, specs, tests, and workbench UI text are written in English.

4. **Test & Protect Golden Oracles**
   - Add targeted unit tests in `tests/` covering edge cases (zero CPS, missing ISTD, single-point curve, solid humidity, multiple method blanks).
   - Keep [`tests/golden/test_golden_pipelines.py`](../../../tests/golden/test_golden_pipelines.py) passing within `1e-12` (and LibreOffice parity passing within `1e-4`), and **never overwrite checked-in raw/example files under `examples/environmental_water_study/` or `local_data/`**.

5. **Verify Everything Before Finishing**
   - Run `uv lock --check` (if dependencies changed) and `make check` (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/icptools`, `uv run pytest`).
   - All checks must exit `0` with no unapproved skips.
