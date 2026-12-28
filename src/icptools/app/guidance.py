"""
Pure-Python guidance, tooltips, glossaries, starter CSV templates, and audit checklists
for the interactive ICP-MS / ICP-OES workbench (zero Streamlit dependency).
"""

from typing import Any, Dict, List, Optional

import pandas as pd

from ..diagnostics import DiagnosticAlert
from ..models import Batch
from ..pipeline import Processor
from ..profiles.profile import LabProfile
from ..profiles.recipe import RunRecipe

AUTHOR_NAME: str = "Damian Piuselli"
AUTHOR_EMAIL: str = "damianpiuselli@gmail.com"
GITHUB_PROFILE_URL: str = "https://github.com/DamianPiuselli"
GITHUB_REPO_URL: str = "https://github.com/DamianPiuselli/icptools"
GITHUB_ISSUES_URL: str = "https://github.com/DamianPiuselli/icptools/issues"

FIELD_HELP: Dict[str, str] = {
    "counts_upload": (
        "Upload raw CPS counts (.xlsx, .xls, .csv, or .tsv). All parsing, calibration, and Excel generation "
        "run 100% locally in Python; laboratory data never leaves your browser."
    ),
    "cal_upload": "Optional Agilent MassHunter CAL.xlsx table defining standard concentrations and ISTD assignments.",
    "prep_upload": "Optional sample preparation sheet (.xlsx/.csv) with wet mass, % humidity, final volume, DF, and prep batch.",
    "lab_profile_upload": "Optional LabProfile.toml defining preferred ISTDs, default LoQs, QC limits, and custom StandardMix presets.",
    "recipe_upload": "Restore a saved RunRecipe.toml to replay identical exclusions, overrides, weightings, and LoQs.",
    "demo_water": "Load a synthetic river-water run with 1:100 major cations (mg/L) and undiluted trace metals (ug/L).",
    "demo_soil": "Load a microwave-digested soil batch with MBLK subtraction, moisture correction (mg/kg dry weight), and CRM.",
    "demo_mixed": "Load a generic CSV using Merck Certipur VI with a saturated Fe56 top standard excluded.",
    "reset_home": "Close the current batch and return to the landing page.",
    "parser_mode": "Choose 'Agilent MassHunter' for native CPS Excel exports or 'Generic CSV/Excel' for Thermo/PerkinElmer/ICP-OES tables.",
    "header_row": "0-based header line index (0 = row 1). Increase to skip preamble metadata lines.",
    "generic_column_mapping": (
        "Auto-detected column assignments for generic CSV/Excel tables. Override any metadata column or assign each "
        "signal column as Analyte, ISTD, or Ignore (e.g., promote unmarked Rh103/In115 columns to ISTD)."
    ),
    "default_weighting": "Regression weighting applied to analytes without a per-analyte override.",
    "standard_mix": "Apply a multi-element certified stock solution preset (e.g., Merck Certipur VI) across standard levels.",
    "standard_mix_mode": "Nominal mode scales elements relative to the mix reference element (ug/L); Dilution mode divides stock (mg/L) by DF.",
    "cal_matrix": "Editable analyte × standard concentration grid in ug/L. Leave a cell blank if that analyte is not calibrated in that vial.",
    "cal_file_upload_tab": "Upload an Agilent CAL.xlsx or a wide CSV/Excel calibration table (Analyte column + standard level/ID columns) to fill the matrix.",
    "analyte_method_table": "Bulk-edit assigned internal standards, per-analyte weighting overrides, and instrumental LoQs (ug/L) for all analytes at once.",
    "auto_assign_istd": (
        "Automatically pairs each analyte with the best available ISTD: prefers matching gas mode first, "
        "then nearest atomic/isotope mass."
    ),
    "lab_profile_export": "Save your current method setup (ISTDs, weightings, LoQs, calibration table, and split groups) as a reusable LabProfile.toml.",
    "report_mode": "Choose single-sheet Standard, 3-sheet Split Dilution (high/low), or auto-ranging Multi-Dilution.",
    "cal_write_mode": (
        "Merge keeps existing standards/analytes (ideal for adding piecewise Hg vials alongside a multi-element mix); "
        "Replace overwrites the entire calibration matrix."
    ),
    "loq_lowest_std": "Sets each analyte's instrumental LoQ to the lowest positive active calibration standard (ug/L).",
    "bulk_prep": "Apply matrix, prep group, mass, moisture (% Humidity or % Solids), volume, or DF to many rows at once.",
    "qc_targets": "Enter certified/expected concentrations (ug/L) for CCV/CRM rows or added concentrations for SPIKE rows.",
    "report_analytes": "Restrict client preview, Excel, and HTML exports to a subset of analytes (leave blank to export all).",
    "report_prep_groups": (
        "Filter client exports to one or more digestion/client prep groups (leave blank to include all active groups)."
    ),
    "log_scale": "Plot positive calibration standards and fitted line on log–log axes to inspect multi-decade low ends.",
    "show_unknowns": "Overlay calibrated unknown samples (diamonds; amber if over-range) on the calibration curve.",
    "multiline_comparison": (
        "Compare multiple isotopes/gas modes (ICP-MS) or emission wavelengths/views (ICP-OES) for the same element "
        "to spot spectral or polyatomic interferences, then lock in the preferred reporting line."
    ),
    "long_format": (
        "Long-format ICP-OES/MS exports (one row per Sample × Element/Wavelength) are automatically pivoted into a Batch."
    ),
    "offline_html": "Embed Plotly JS directly inside the HTML file (~4 MB larger, works completely offline).",
    "audit_notes": "Free-text justification for exclusions, overrides, or QC notes saved inside recipe.toml and HTML reports.",
}

WEIGHTING_DESCRIPTIONS: Dict[str, str] = {
    "none": "Ordinary least squares (W = 1). Best for narrow ranges (< 2 orders of magnitude).",
    "blank_offset": "Anchors intercept at the mean calibration blank (x = 0). Recommended for trace ICP-MS near LoQ.",
    "1/x": "True variance weighting W = 1 / max(x, x_floor). Improves low-concentration accuracy across 2–4 decades.",
    "1/x^2": "True variance weighting W = 1 / max(x, x_floor)². Best for wide dynamic ranges with proportional RSD error.",
}

REPORT_MODE_DESCRIPTIONS: Dict[str, str] = {
    "standard": "Single live-formula Excel sheet with calibration table, processing math, and client summary.",
    "split_dilution": "3-sheet live-formula workbook: High Analytes (diluted), Low Analytes (undiluted), and Unified link sheet.",
    "multidilution": "Auto-ranging N-dilution workbook picking the best in-range dilution per analyte and sample.",
}

WORKFLOW_STEPS: List[Dict[str, str]] = [
    {
        "icon": ":material/tune:",
        "title": "0. Import",
        "summary": "Upload counts (Agilent or generic CSV/Excel), optional CAL.xlsx, sample prep log, and LabProfile.toml.",
    },
    {
        "icon": ":material/checklist:",
        "title": "1. Samples & prep",
        "summary": "Classify standards/levels, exclude washes non-destructively, map client names, and edit mass/% humidity/DF.",
    },
    {
        "icon": ":material/grid_on:",
        "title": "2. Calibration setup",
        "summary": "Upload CAL.xlsx/CSV, fill from StandardMix or LabProfile, edit the Analyte × Standard matrix, and bulk-set ISTDs/weightings/LoQs.",
    },
    {
        "icon": ":material/straighten:",
        "title": "3. Curves & fit",
        "summary": "Inspect regression curves, R², %RE residuals, and toggle individual calibration points non-destructively.",
    },
    {
        "icon": ":material/verified:",
        "title": "4. QA/QC & diagnostics",
        "summary": "Verify ISO 17025 ISTD, CCV/CRM, DUP RPD, and Matrix Spike limits plus structured diagnostic alerts.",
    },
    {
        "icon": ":material/table_view:",
        "title": "5. Results & dilutions",
        "summary": "Fine-tune instrumental LoQs, pick units/report mode (standard, split, multi-dilution), and preview < LoQ client output.",
    },
    {
        "icon": ":material/download:",
        "title": "6. Export & profile",
        "summary": "Download live-formula Excel, HTML dashboard, RunRecipe.toml, process_run.py, and reusable LabProfile.toml.",
    },
]

DEMO_CARDS_META: Dict[str, Dict[str, Any]] = {
    "water_split_dilution": {
        "title": "Environmental Water (Split Dilution)",
        "icon": ":material/water_drop:",
        "badges": [("Agilent · 3-Sheet", "blue"), ("1:100 Majors · 1x Traces", "gray")],
        "summary": "River & estuary water with Na/Mg/K/Ca at 1:100 (mg/L), Cr/Cu/As/Pb undiluted (ug/L), duplicate pair, and wash.",
        "button_label": "Load water demo",
        "button_key": "hero_demo_water",
        "help_key": "demo_water",
    },
    "soil_digestion": {
        "title": "Digested Soils (Dry Weight)",
        "icon": ":material/landscape:",
        "badges": [("Solid · mg/kg", "blue"), ("MBLK · % Humidity · CRM", "gray")],
        "summary": "Microwave-digested soils with method blank subtraction, moisture correction, client name mapping, and CRM QC.",
        "button_label": "Load soil demo",
        "button_key": "hero_demo_soil",
        "help_key": "demo_soil",
    },
    "mixed_standard_mix": {
        "title": "Generic CSV + Certipur VI",
        "icon": ":material/science:",
        "badges": [("Generic CSV · 1/x²", "blue"), ("StandardMix · Saturation", "gray")],
        "summary": "Multi-element CSV using Merck Certipur VI with Fe56 S6 saturation excluded, CCV, and an over-range sample.",
        "button_label": "Load Certipur demo",
        "button_key": "hero_demo_mixed",
        "help_key": "demo_mixed",
    },
}

EXPECTED_FILES_GUIDE: List[Dict[str, str]] = [
    {
        "File": "Counts export (.xlsx / .csv / .tsv)",
        "Requirement": "Required",
        "Examples": "FQ_COUNTS.xlsx (Agilent MassHunter) or generic ICP-MS / ICP-OES table",
        "Enables": "Raw CPS ingestion, ISTD correction, RSD & recovery monitoring.",
    },
    {
        "File": "CAL.xlsx",
        "Requirement": "Optional (Agilent)",
        "Examples": "MassHunter calibration levels table (ppm/ppb/ug/L normalized to ug/L)",
        "Enables": "Automatic standard concentration & ISTD assignment.",
    },
    {
        "File": "Sample prep sheet (.xlsx / .csv)",
        "Requirement": "Optional",
        "Examples": "Sample ID, Matrix, Mass (g), % Humidity, Volume (mL), DF, Prep Group",
        "Enables": "Dry-weight mg/kg reporting and prep-group method blank subtraction.",
    },
    {
        "File": "LabProfile.toml / RunRecipe.toml",
        "Requirement": "Optional",
        "Examples": "Reusable lab defaults or deterministic single-run audit record",
        "Enables": "One-click reproducible replay and custom StandardMix presets.",
    },
]

GLOSSARY_ENTRIES: List[Dict[str, str]] = [
    {
        "term": "1/x vs. 1/x² Variance Weighting",
        "definition": (
            "Weights minimize sum(W_i * (y_i - (m*x_i + b))²). W=1/x assumes variance grows proportionally with "
            "concentration; W=1/x² assumes constant relative error (%RSD). Both export live Excel WLS formulas."
        ),
    },
    {
        "term": "blank_offset Weighting",
        "definition": "Fixes the intercept at the mean response of the x=0 calibration blank and fits the optimal slope through it.",
    },
    {
        "term": "Back-Calculated %RE",
        "definition": "((C_back_calc - C_nominal) / C_nominal) × 100. EPA 6020B checks ±15% (±20% at the lowest standard).",
    },
    {
        "term": "BEC (Background Equivalent Concentration)",
        "definition": "Intercept / Slope in ug/L; quantifies baseline background signal in concentration units.",
    },
    {
        "term": "Live Excel Formula Parity",
        "definition": (
            "All Excel exports embed standard SLOPE/INTERCEPT/RSQ/SUMPRODUCT formulas with unit conversion done on "
            "numeric cells (never dividing '< LoQ' strings) and are verified in headless LibreOffice."
        ),
    },
    {
        "term": "LabProfile.toml vs. RunRecipe.toml",
        "definition": (
            "LabProfile holds reusable lab defaults (ISTDs, LoQs, QC limits, StandardMixes). RunRecipe records "
            "every decision for one run so Excel reports and process_run.py are 100% reproducible."
        ),
    },
]


def build_starter_prep_csv_bytes() -> bytes:
    """Returns a starter sample-preparation CSV template."""
    df = pd.DataFrame(
        [
            {
                "Sample ID": "MBLK_01",
                "Matrix": "Solid",
                "Mass (g)": 0.5000,
                "% Humidity": 0.0,
                "Volume (mL)": 50.0,
                "DF": 1.0,
                "Prep Group": "DIG_A",
                "Sample Type": "MBLK",
            },
            {
                "Sample ID": "SOIL_01",
                "Matrix": "Solid",
                "Mass (g)": 0.5024,
                "% Humidity": 18.5,
                "Volume (mL)": 50.0,
                "DF": 5.0,
                "Prep Group": "DIG_A",
                "Sample Type": "Sample",
            },
            {
                "Sample ID": "WATER_01",
                "Matrix": "Liquid",
                "Mass (g)": 1.0000,
                "% Humidity": 0.0,
                "Volume (mL)": 50.0,
                "DF": 1.0,
                "Prep Group": "",
                "Sample Type": "Sample",
            },
        ]
    )
    return df.to_csv(index=False).encode("utf-8")


def build_starter_generic_csv_bytes() -> bytes:
    """Returns a starter generic ICP-MS CSV template."""
    df = pd.DataFrame(
        [
            {
                "Sample": "S0",
                "Type": "Blank",
                "Level": 1,
                "Dilution": 1.0,
                "Cr52": 120.0,
                "Cu63": 150.0,
                "Pb208": 80.0,
                "Rh103 (ISTD)": 50000.0,
            },
            {
                "Sample": "S1",
                "Type": "Standard",
                "Level": 2,
                "Dilution": 1.0,
                "Cr52": 2620.0,
                "Cu63": 3150.0,
                "Pb208": 4080.0,
                "Rh103 (ISTD)": 49800.0,
            },
            {
                "Sample": "S2",
                "Type": "Standard",
                "Level": 3,
                "Dilution": 1.0,
                "Cr52": 25120.0,
                "Cu63": 30150.0,
                "Pb208": 40080.0,
                "Rh103 (ISTD)": 50100.0,
            },
            {
                "Sample": "Sample_01",
                "Type": "Sample",
                "Level": "",
                "Dilution": 1.0,
                "Cr52": 8450.0,
                "Cu63": 12400.0,
                "Pb208": 5200.0,
                "Rh103 (ISTD)": 49200.0,
            },
        ]
    )
    return df.to_csv(index=False).encode("utf-8")


def build_export_readiness_summary(
    batch: Batch,
    processor: Optional[Processor],
    recipe: RunRecipe,
    alerts: List[DiagnosticAlert],
    qc_df: pd.DataFrame,
    active_profile: Optional[LabProfile],
) -> List[Dict[str, str]]:
    """Builds a pre-export ISO/IEC 17025 audit checklist for the Export tab."""
    total_n = len(batch.samples)
    excl_n = sum(1 for s in batch.samples if s.excluded)
    active_n = total_n - excl_n

    if processor is not None and processor.calibration_models:
        ok_cal = sum(
            1
            for m in processor.calibration_models.values()
            if m.fit_successful and m.r_squared >= recipe.qc_limits.min_r2
        )
        tot_cal = len(processor.calibration_models)
        cal_status = "Ready" if ok_cal == tot_cal else "Review"
        cal_detail = (
            f"{ok_cal}/{tot_cal} analyte(s) ≥ R² {recipe.qc_limits.min_r2:.3f} "
            f"(default weighting: {recipe.default_weighting})"
        )
    else:
        cal_status = "Pending"
        cal_detail = "No calibration curves fitted yet."

    if not qc_df.empty and "Status" in qc_df.columns:
        n_pass = int((qc_df["Status"] == "PASS").sum())
        n_tot = len(qc_df)
        qc_status = "Pass" if n_pass == n_tot else "Check failures"
        qc_detail = f"{n_pass}/{n_tot} QA/QC evaluation(s) passed."
    else:
        qc_status = "Not run"
        qc_detail = "No QA/QC checks evaluated."

    n_err = sum(1 for a in alerts if a.severity == "error")
    n_warn = sum(1 for a in alerts if a.severity == "warning")
    notes_txt = recipe.notes.strip()

    return [
        {
            "Audit Item": "Samples & Exclusions",
            "Status": "Ready" if active_n > 0 else "Empty",
            "Details": f"{active_n}/{total_n} active ({excl_n} excluded)",
        },
        {"Audit Item": "Calibration Curves", "Status": cal_status, "Details": cal_detail},
        {"Audit Item": "QA/QC Evaluations", "Status": qc_status, "Details": qc_detail},
        {
            "Audit Item": "Diagnostic Alerts",
            "Status": "Clear" if not alerts else f"{len(alerts)} alert(s)",
            "Details": f"{n_err} error(s), {n_warn} warning(s)",
        },
        {
            "Audit Item": "Report Mode",
            "Status": recipe.report_mode,
            "Details": f"QA/QC worksheet: {'Yes' if recipe.include_qc_sheet else 'No'}",
        },
        {
            "Audit Item": "Lab Profile",
            "Status": "Loaded" if active_profile is not None else "Session default",
            "Details": active_profile.name if active_profile is not None else "Built-in defaults",
        },
        {
            "Audit Item": "Audit Notes",
            "Status": "Recorded" if notes_txt else "Optional / Blank",
            "Details": (notes_txt[:90] + "…" if len(notes_txt) > 90 else notes_txt)
            if notes_txt
            else "Add justification above if samples/points were excluded.",
        },
    ]
