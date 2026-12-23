# Technical Specification: In-Memory (`bytes`) I/O, Generic Multi-Vendor Reader & Complete Multi-Dilution QA/QC Sheet

- **Slice ID:** `PR 1.3`
- **Target Branch:** `master` (slice `feat/inmemory-io-and-generic-reader`)
- **Status:** Implemented
- **Author / Date:** `icptools` / `2026-12-23`

---

## 1. References & Standards

- **ISO/IEC 17025:2017 (§7.7, §7.11):** Vendor-neutral instrument ingestion, full QA/QC sheet completeness in multi-dilution workbooks, and reproducible in-memory processing for browser/WASM execution (`stlite`).

---

## 2. Mathematical Formulation & Unit Conventions

- No new quantitative estimator is introduced.
- Agilent unit normalization to $\mu\text{g/L}$ remains unchanged (`ppm`/`mg/L` $\times 1000$, `ppb`/`ug/L` $\times 1$, `ppt`/`ng/L` $\times 0.001$).
- ICP-OES wavelength headers (e.g., `Fe 238.204`, `Ca 317.933`) preserve element symbol (`Fe`, `Ca`), store integer wavelength/0 as `mass`, and keep unique analyte keys (e.g., `Fe_238.204`).

---

## 3. Excel Native Formula Parity Contract

- All three Excel exporters (`export_excel_formula_report`, `export_split_dilution_report`, `export_multidilution_report`) accept `BinaryIO` (e.g., `io.BytesIO`) in addition to filesystem paths, producing byte-for-byte identical Excel formula workbooks.
- Shared `_write_qc_worksheet(wb, batch, ...)` emits the full QA/QC evaluation table (`Sample ID`, `Sample Name`, `QC Type`, `Parameter`, `Found`, `Target`, `% Rec / RPD`, `Lower Limit`, `Upper Limit`, `Status`, `Details`) with PASS/FAIL formatting across all three exporters (fixing the incomplete header-only QA/QC sheet in `export_multidilution_report`).

---

## 4. Public API & Data Model Contract

- `src/icptools/parsers/agilent.py`:
  - `parse_agilent_counts(file_path: Union[str, Path, bytes, BinaryIO], ...)`
  - `parse_agilent_calibration(file_path: Union[str, Path, bytes, BinaryIO], ...)`
- `src/icptools/parsers/prep.py`:
  - `parse_sample_prep(file_path_or_df: Union[str, Path, bytes, BinaryIO, pd.DataFrame], sheet_name=0, filename=None)`
  - `apply_sample_prep(batch, prep_data, id_column=None, sheet_name=0, filename=None)`
- `src/icptools/parsers/generic.py`:
  - `list_excel_sheets(source, filename=None) -> List[str]`
  - `detect_delimiter(data: bytes) -> str`
  - `detect_header_row(data: bytes, filename: str, sheet_name=0, delimiter=None) -> int`
  - `read_raw_table(source, *, filename=None, sheet_name=0, header_row=0, delimiter=None, decimal=".") -> pd.DataFrame`
  - `parse_generic_counts(source, *, filename=None, sheet_name=0, header_row=0, delimiter=None, decimal=".", batch_name=None, sample_col=None, type_col=None, dilution_col=None, level_col=None, comment_col=None, analyte_cols=None, istd_cols=None, is_mapping=None) -> Batch`
- `src/icptools/reporting.py`:
  - `_write_qc_worksheet(wb, batch, ...)`
  - `export_excel_formula_bytes(...) -> bytes`
  - `export_split_dilution_bytes(...) -> bytes`
  - `export_split_dilution_report(..., include_qc_sheet: bool = False)`
- `src/icptools/multidilution.py`:
  - `export_multidilution_report(...)` accepts `BinaryIO` and emits full QA/QC sheet via `_write_qc_worksheet`.
  - `export_multidilution_bytes(...) -> bytes`

---

## 5. Edge Cases, Guards & Diagnostics

- Nonexistent `str`/`Path` inputs continue raising `FileNotFoundError`.
- Magic-byte sniffing (`b"PK"` for `.xlsx` ZIP, `b"\xd0\xcf\x11\xe0"` for legacy `.xls`) distinguishes Excel vs. CSV/TSV when `bytes` are passed without `filename`.
- Generic parser handles preamble lines, European `;` + `,` decimal CSVs, and duplicate sample identifiers.

---

## 6. Golden Reference Example

- `parse_agilent_counts(path.read_bytes())` and `parse_agilent_calibration(path.read_bytes())` on `examples/environmental_water_study/` match path-based parsing across all analytes, ISTD mappings, calibration levels, and sample intensities.

---

## 7. Backward Compatibility & Deprecation Plan

- Purely additive signatures and helpers; existing path-based calls and `tests/golden/` outputs remain unchanged.

---

## 8. Acceptance Criteria

- [x] Spec authored against `docs/specs/TEMPLATE.md`.
- [x] In-memory parsing implemented for Agilent and sample prep.
- [x] `src/icptools/parsers/generic.py` implemented and exported.
- [x] `_write_qc_worksheet` shared across all three Excel exporters, fixing `multidilution.py`.
- [x] Byte-export helpers implemented for all three Excel exporters.
- [x] `tests/test_inmemory_and_generic_parser.py` and `make check` pass with 0 errors.
