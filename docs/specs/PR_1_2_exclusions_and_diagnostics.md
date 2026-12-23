# Technical Specification: Non-Destructive Exclusions, Client Name Mapping & Structured ICP-MS Diagnostics

- **Slice ID:** `PR 1.2`
- **Target Branch:** `master` (slice `feat/exclusions-and-diagnostics`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.5, §7.11):** Non-destructive audit trails for excluded measurements and traceable client sample identification without overwriting raw instrument IDs.
- **US EPA 6020B / 200.8:** Quality diagnostic thresholds for internal standard recovery (70–120%, critical <50% or >150%), CPS RSD, calibration $R^2$ and `%RE`, upper calibration range (`> Max Std`), method blank contamination relative to LoQ, and duplicate pairing.

---

## 2. Mathematical Formulation & Unit Conventions

- No new quantitative estimator is introduced. All diagnostic thresholds are evaluated against existing instrument units ($\mu\text{g/L}$, `%`, `R²`):
  - `ISTD_RECOVERY_OUT_OF_RANGE`: `error` if `< 50.0%` or `> 150.0%`, `warning` if outside `is_limits` (default `(70.0, 120.0)`).
  - `HIGH_CPS_RSD`: `warning` if `raw_rsds[a] > max_rsd_pct` (default `10.0%`) while `raw_intensities[a] > 0`.
  - `CAL_FIT_FAILED`: `error` if `not model.fit_successful`.
  - `CAL_LOW_R2`: `warning` if `model.fit_successful` and `model.r_squared < min_r2` (default `0.995`).
  - `CAL_HIGH_PCT_RE`: `warning` if `abs(pct_re[sid]) > max_low_std_re_pct` (default `20.0%`) at `model.min_std_conc`, or `> max_cal_re_pct` (default `15.0%`) at higher standards.
  - `SAMPLE_OVER_RANGE`: `warning` for `SampleType.UNKNOWN` where `instrument_concentrations[a] > model.max_std_conc > 0`.
  - `HIGH_METHOD_BLANK`: `warning` for `SampleType.METHOD_BLANK` where `instrument_concentrations[a] >= instrument_loqs[a]`.
  - `UNPAIRED_DUPLICATE`: `info` for `SampleType.DUPLICATE` with no resolvable parent sample.

---

## 3. Excel Native Formula Parity Contract

- Excluded samples (`sample.excluded == True`) are omitted from Section 1 (`cal_samples`), Section 2 (`target_samples`), and Section 3 (Client Report) while remaining intact on `Batch`.
- Per-analyte excluded calibration points (`batch.excluded_cal_points[analyte]`) emit blank (`None`) cells for that analyte's `Nominal`, `Ratio`, and optional `Weight` cells in Section 1.
- When a middle calibration standard is blanked (creating a row gap in `[a_start_r, a_end_r]`), `SUMPRODUCT` formulas for `blank_offset` and WLS safely ignore empty cells via `({X}<>"")` guards so Excel/LibreOffice produce `0` errors and match Python.
- Section 3 Client Report and multi-dilution `Reporte Unificado` display `sample.display_name` (`client_name or sample_name or sample_id`).

---

## 4. Public API & Data Model Contract

- `src/icptools/models.py`:
  - `Sample`: `excluded: bool = False`, `exclusion_reason: Optional[str] = None`, `client_name: Optional[str] = None`, `@property def display_name(self) -> str`.
  - `Batch`: `excluded_cal_points: Dict[str, List[str]] = field(default_factory=dict)`, `exclude_sample()`, `include_sample()`, `exclude_calibration_point()`, `include_calibration_point()`, `reset_exclusions()`, `set_client_name()`.
  - `Batch.get_sample()` also matches `client_name`.
- `src/icptools/diagnostics.py` (strict `mypy`):
  - `DiagnosticAlert` dataclass
  - `run_diagnostics(batch, processor=None, *, is_limits=(70.0, 120.0), max_rsd_pct=10.0, min_r2=0.995, max_cal_re_pct=15.0, max_low_std_re_pct=20.0, instrument_loqs=None) -> List[DiagnosticAlert]`
  - `diagnostics_to_dataframe(alerts) -> pd.DataFrame`

---

## 5. Edge Cases, Guards & Diagnostics

- Excluding a non-existent sample raises `KeyError`.
- Diagnostic checks skip `sample.excluded == True` samples.
- Duplicate parent resolution handles explicit `parent_sample_id`, `" ALPHA"`/`" BETA"`, and `"_dup"` naming conventions (matching `QCEvaluator`).
- `diagnostics_to_dataframe([])` returns an empty DataFrame with canonical column headers.

---

## 6. Golden Reference Example

- Excluding a middle standard and a saturated high standard for `Cr52` (while retaining all standards for `Pb208`) leaves `Cr52` blank cells in Section 1 and achieves `rel=1e-5` parity between Python and headless LibreOffice.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive defaults (`excluded=False`, `exclusion_reason=None`, `client_name=None`, `excluded_cal_points={}`).
- Existing `tests/golden/` snapshots remain unchanged within `1e-12`.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] `Sample`/`Batch` exclusion & client name helpers implemented.
- [x] `calibration.py`, `pipeline.py`, `qc.py`, `reporting.py`, and `multidilution.py` honor exclusions and `display_name`.
- [x] `src/icptools/diagnostics.py` passes strict `mypy`.
- [x] `tests/test_exclusions_and_diagnostics.py` (including LibreOffice parity with gapped cal rows) and `make check` pass.
