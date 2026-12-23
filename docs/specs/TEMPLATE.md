# Technical Specification: [Title]

- **Slice ID:** `PR X.Y`
- **Target Branch:** `feat/<slice-name>` (or `refactor/<slice-name>`)
- **Status:** Draft | Approved | Implemented
- **Author / Date:** `<name>` / `YYYY-MM-DD`

---

## 1. References & Standards

- **ISO/IEC 17025:2017:** Control of data, traceability, QC acceptance criteria, and validation of calculations (§7.5, §7.6, §7.7, §7.11).
- **US EPA / Analytical Methods:** EPA 200.8 / EPA 6020B (ICP-MS ISTD recovery, CCV, CRM, DUP RPD, MS recovery, MBLK) as applicable.
- **Instrument / Vendor Format:** Exact export assumptions (e.g., Agilent MassHunter CPS/CAL, generic CSV/Excel).

---

## 2. Mathematical Formulation & Unit Conventions

- **Unit Invariants:**
  - Instrument concentration in vial: $\mu\text{g/L}$.
  - Liquid final concentration: $\mu\text{g/L}$ or $\text{mg/L}$ ($\text{Conc}_{\text{final}} = \text{Conc}_{\text{inst}} \times \text{DF}$, divided by $1000$ for $\text{mg/L}$).
  - Solid dry-weight final concentration: $\text{mg/kg}$ ($\text{Conc}_{\text{final}} = \frac{\text{Conc}_{\text{inst}} \times (\text{Vol [mL]} / 1000) \times \text{DF}}{\text{Mass}_{\text{wet}} \text{[g]} \times (1 - \%\text{Humidity} / 100)}$).
- **Equations:**

$$
y = f(x_1, x_2, \dots, x_n)
$$

---

## 3. Excel Native Formula Parity Contract

Live native Excel formulas are the **primary analytical deliverable** for `icptools`.

- **Exact Excel Formula(s):** Document every formula template emitted (using standard Excel 2007+ functions compatible with both Microsoft Excel and LibreOffice Calc — avoid Excel 365-only functions unless explicitly guarded).
- **No Text-Division Errors (`#VALUE!`):** Any unit conversion (e.g., $\mu\text{g/L} \rightarrow \text{mg/L}$) MUST operate on numeric cells, never on formatted `"< LoQ"` strings.
- **LibreOffice Verification:** Specify how headless LibreOffice (`--convert-to ods` $\rightarrow$ `--convert-to xlsx`) validates zero formula errors (`#VALUE!`, `#REF!`, `#DIV/0!`, `#NAME?`, `#N/A`, `Err:`) and exact Python ↔ Excel numerical parity.

---

## 4. Public API & Data Model Contract

- **Modules / Classes / Functions:** Exact signatures with Python 3.10+ type annotations.
- **Model / Schema Changes:** New fields on `Batch`, `Sample`, `Analyte`, or `RunRecipe` (and defaults preserving backward compatibility).
- **In-Memory / WASM Compatibility:** Confirm `bytes` / `BytesIO` support where applicable (no hard-coded local filesystem writes in library core or app helpers).

---

## 5. Edge Cases, Guards & Diagnostics

- Minimum point counts, zero/negative intensities, zero denominators, `NaN` handling, missing ISTD or missing method blank.
- Validation exceptions (`ValueError`, `FileNotFoundError`) with descriptive messages.
- Structured diagnostic alerts emitted (never silently masking failures or overwriting raw counts).

---

## 6. Golden Reference Example

Provide at least one deterministic, hand-verified worked example (exact numeric inputs $\rightarrow$ expected Python outputs and expected Excel formula/value) to be encoded directly as a unit test.

| Input | Value |
|---|---|
| `...` | `...` |

Expected output: `...`

---

## 7. Backward Compatibility & Deprecation Plan

- Impact on existing `v0.1.0` public APIs, CLI flags, `tests/golden/`, and existing Excel templates.
- Any intentional behavior change (e.g., fixing `1/x` weighting) must be explicitly noted with rationale and migration note.

---

## 8. Acceptance Criteria

- [ ] Spec reviewed against ISO/IEC 17025 and unit/formula parity invariants.
- [ ] Implementation added in target module(s) with clean type annotations (strict `mypy` on `diagnostics`, `profiles`, `app`).
- [ ] Unit tests + worked reference test pass.
- [ ] Headless LibreOffice Excel formula parity test passes with 0 errors (when formulas are touched).
- [ ] Existing `tests/golden/` suite passes unchanged (within `1e-12`).
- [ ] `make check` (`ruff check`, `ruff format --check`, `mypy src/icptools`, `pytest`) passes with 0 errors.
