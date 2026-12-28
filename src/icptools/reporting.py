import io
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Union

import pandas as pd

from .models import Batch, Sample, SampleMatrix, SampleType
from .pipeline import Processor


def generate_reports(batch: Batch, include_raw: bool = False) -> Dict[str, pd.DataFrame]:
    """
    Generates multiple DataFrames, grouping samples by their SampleMatrix and Prep Group.
    Returns a dictionary mapping a report name (e.g., 'Liquid_None', 'Solid_Digestion_A') to its DataFrame.
    """
    reports = {}

    # Group samples by (Matrix, Prep Group)
    groups: Dict[tuple, list] = {}
    for sample in batch.samples:
        key = (sample.matrix, sample.prep_group)
        if key not in groups:
            groups[key] = []
        groups[key].append(sample)

    for (matrix, prep_group), samples in groups.items():
        data = []
        # Determine the appropriate unit string based on matrix
        if matrix == SampleMatrix.LIQUID:
            final_unit = "ug/L"
        elif matrix == SampleMatrix.FILM:
            final_unit = "ug"
        else:
            final_unit = "mg/kg"

        for sample in samples:
            row: Dict[str, Any] = {
                "Sample ID": sample.sample_id,
                "Type": sample.sample_type.value,
                "Prep Group": sample.prep_group if sample.prep_group else "N/A",
            }

            if matrix == SampleMatrix.SOLID:
                row["Mass (g)"] = sample.mass
                row["% Humidity"] = sample.percent_humidity
                row["Dry Mass (g)"] = sample.dry_mass
                row["Final Volume (mL)"] = sample.final_volume
            elif matrix == SampleMatrix.FILM:
                row["Final Volume (mL)"] = sample.final_volume

            row["Dilution Factor"] = sample.dilution_factor

            # Use requested_analytes if available, otherwise all non-ISTD analytes
            if sample.requested_analytes:
                analytes_to_report = sample.requested_analytes
            else:
                analytes_to_report = [name for name, a in batch.analytes.items() if not a.is_internal_standard]

            for analyte_name in analytes_to_report:
                if include_raw:
                    row[f"{analyte_name} [Raw CPS]"] = sample.raw_intensities.get(analyte_name, None)
                    row[f"{analyte_name} [IS Ratio]"] = sample.is_corrected_intensities.get(analyte_name, None)

                row[f"{analyte_name} [Instr Conc (ug/L)]"] = sample.instrument_concentrations.get(analyte_name, None)
                if sample.blank_corrected_concentrations:
                    row[f"{analyte_name} [Blank-Corr (ug/L)]"] = sample.blank_corrected_concentrations.get(
                        analyte_name, None
                    )

                # Check if we successfully calculated a final concentration for this analyte
                if analyte_name in sample.final_concentrations:
                    row[f"{analyte_name} [Final Conc ({final_unit})]"] = sample.final_concentrations[analyte_name]
                else:
                    row[f"{analyte_name} [Final Conc ({final_unit})]"] = None

            data.append(row)

        group_name = f"{matrix.value}_{prep_group if prep_group else 'Direct'}"
        reports[group_name] = pd.DataFrame(data)

    return reports


def get_results_dataframe(batch: Batch, include_raw: bool = False) -> pd.DataFrame:
    """
    Convenience method to return a single combined DataFrame for the entire batch.
    Will lack specific unit annotations in the headers because matrix can vary.
    """
    data = []

    for sample in batch.samples:
        row: Dict[str, Any] = {
            "Sample ID": sample.sample_id,
            "Type": sample.sample_type.value,
            "Matrix": sample.matrix.value,
            "Prep Group": sample.prep_group,
            "Mass (g)": sample.mass,
            "% Humidity": sample.percent_humidity,
            "Dry Mass (g)": sample.dry_mass,
            "Final Volume (mL)": sample.final_volume,
            "Dilution Factor": sample.dilution_factor,
        }

        for analyte_name, analyte in batch.analytes.items():
            if analyte.is_internal_standard and not include_raw:
                continue
            if include_raw:
                row[f"{analyte_name} [Raw CPS]"] = sample.raw_intensities.get(analyte_name, None)
                row[f"{analyte_name} [IS Ratio]"] = sample.is_corrected_intensities.get(analyte_name, None)

            row[f"{analyte_name} [Instr Conc]"] = sample.instrument_concentrations.get(analyte_name, None)
            if sample.blank_corrected_concentrations:
                row[f"{analyte_name} [Blank-Corr]"] = sample.blank_corrected_concentrations.get(analyte_name, None)
            row[f"{analyte_name} [Final Conc]"] = sample.final_concentrations.get(analyte_name, None)

        data.append(row)

    return pd.DataFrame(data)


def get_calibration_summary(processor: Processor) -> pd.DataFrame:
    """
    Returns a DataFrame summarizing the calibration curves for the batch.
    """
    data = []
    for analyte_name, model in processor.calibration_models.items():
        abs_res = [abs(v) for v in getattr(model, "pct_re", {}).values() if v is not None]
        max_abs_re = float(max(abs_res)) if abs_res else None
        data.append(
            {
                "Analyte": analyte_name,
                "Weighting": model.weighting,
                "Slope": model.slope,
                "Intercept": model.intercept,
                "R-squared": model.r_squared,
                "Fit Successful": model.fit_successful,
                "N Points": getattr(model, "n_points", 0),
                "Max Std (ug/L)": getattr(model, "max_std_conc", 0.0),
                "BEC (ug/L)": getattr(model, "bec", None),
                "Max |%RE|": max_abs_re,
            }
        )

    return pd.DataFrame(data)


def _get_loq_format_and_decimals(loq_val: Optional[float]) -> tuple:
    """Returns number format string (e.g. '0.00' or '0.000') and integer decimals based on LoQ."""
    if loq_val is None or loq_val <= 0:
        return "0.00", 2
    import math

    try:
        mag = -int(math.floor(math.log10(loq_val)))
        decimals = max(2, mag)
    except (ValueError, OverflowError):
        decimals = 2
    fmt = "0." + "0" * decimals
    return fmt, decimals


_WASH_TOKENS = ("lavado", "wash", "rinse", "enjuague", "acid blank")


def is_wash_sample(sample: Sample) -> bool:
    """Returns True if sample name or ID matches common ICP wash/rinse blank labels."""
    name_low = (sample.sample_name or "").lower()
    id_low = sample.sample_id.lower()
    return any(tok in name_low or tok in id_low for tok in _WASH_TOKENS)


def _write_qc_worksheet(
    wb: Any,
    batch: Batch,
    title: str = "Control de Calidad (QA-QC)",
    qc_limits: Optional[Any] = None,
) -> Any:
    """Appends a formatted ISO 17025 QA/QC evaluation worksheet to ``wb``."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from .qc import QCEvaluator

    font_title = Font(name="Calibri", size=13, bold=True, color="1F497D")
    font_sub = Font(name="Calibri", size=10, italic=True, color="595959")
    font_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_reg = Font(name="Calibri", size=10)
    fill_rep_head = PatternFill("solid", fgColor="366092")
    fill_pass = PatternFill("solid", fgColor="E2EFDA")
    fill_fail = PatternFill("solid", fgColor="FCE4D6")
    font_pass = Font(name="Calibri", size=10, bold=True, color="375623")
    font_fail = Font(name="Calibri", size=10, bold=True, color="C65911")
    thin_border = Side(border_style="thin", color="D9D9D9")
    cell_border = Border(left=thin_border, right=thin_border, top=thin_border, bottom=thin_border)
    sample_head_border = Border(
        left=thin_border, right=thin_border, top=thin_border, bottom=Side(border_style="medium", color="243F60")
    )
    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    if qc_limits is not None:
        evaluator = QCEvaluator(
            batch,
            is_recovery_limits=qc_limits.is_recovery,
            ccv_limits=qc_limits.ccv,
            crm_limits=qc_limits.crm,
            spike_limits=qc_limits.spike,
            dup_rpd_max=qc_limits.dup_rpd_max,
        )
    else:
        evaluator = QCEvaluator(batch)
    qc_results = evaluator.evaluate_all()

    ws_qc = wb.create_sheet(title=title[:31])
    ws_qc.views.sheetView[0].showGridLines = True

    ws_qc.cell(row=1, column=1, value="CONTROL DE CALIDAD ANALÍTICO (ISO 17025 / QA-QC)").font = font_title
    ws_qc.cell(
        row=2, column=1, value=f"Batch: {batch.name} | Evaluación de % ISTD, CCV/CRM, Duplicados y Spikes"
    ).font = font_sub

    qc_headers = [
        "Sample ID",
        "Sample Name",
        "QC Type",
        "Parameter",
        "Found",
        "Target",
        "% Rec / RPD",
        "Lower Limit",
        "Upper Limit",
        "Status",
        "Details",
    ]
    qc_head_row = 4
    for col_idx, h in enumerate(qc_headers, 1):
        c = ws_qc.cell(row=qc_head_row, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_rep_head
        c.border = sample_head_border
        c.alignment = align_center

    for idx, res in enumerate(qc_results):
        r = qc_head_row + 1 + idx
        ws_qc.cell(row=r, column=1, value=res.sample_id).alignment = align_left
        ws_qc.cell(row=r, column=2, value=res.sample_name).alignment = align_left
        ws_qc.cell(row=r, column=3, value=res.qc_type).alignment = align_center
        ws_qc.cell(row=r, column=4, value=res.parameter).alignment = align_center

        c_fnd = ws_qc.cell(row=r, column=5, value=res.found_value)
        c_fnd.number_format = "#,##0.00"
        c_fnd.alignment = align_right

        c_tgt = ws_qc.cell(row=r, column=6, value=res.target_value if res.target_value is not None else "")
        if res.target_value is not None:
            c_tgt.number_format = "#,##0.00"
        c_tgt.alignment = align_right

        c_rec = ws_qc.cell(row=r, column=7, value=res.recovery_or_rpd)
        c_rec.number_format = "0.0"
        c_rec.alignment = align_right

        c_low = ws_qc.cell(row=r, column=8, value=res.lower_limit)
        c_low.number_format = "0.0"
        c_low.alignment = align_right

        c_upp = ws_qc.cell(row=r, column=9, value=res.upper_limit)
        c_upp.number_format = "0.0"
        c_upp.alignment = align_right

        c_stat = ws_qc.cell(row=r, column=10, value=res.status)
        c_stat.alignment = align_center
        if res.status == "PASS":
            c_stat.fill = fill_pass
            c_stat.font = font_pass
        else:
            c_stat.fill = fill_fail
            c_stat.font = font_fail

        ws_qc.cell(row=r, column=11, value=res.details).alignment = align_left

        for col_i in range(1, len(qc_headers) + 1):
            ws_qc.cell(row=r, column=col_i).border = cell_border
            if col_i != 10:
                ws_qc.cell(row=r, column=col_i).font = font_reg

    for col in ws_qc.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws_qc.column_dimensions[col_letter].width = max(max_len + 3, 12)

    return ws_qc


def export_excel_formula_report(
    batch: Batch,
    output_path: Optional[Union[str, Path, BinaryIO]] = None,
    instrument_loqs: Optional[Dict[str, float]] = None,
    analytes: Optional[List[str]] = None,
    samples: Optional[List[str]] = None,
    sheet_title: str = "Analytical_Report",
    report_title: Optional[str] = None,
    unit: Optional[str] = None,
    weighting: Optional[str] = None,
    decimals: Optional[Union[int, Dict[str, int]]] = None,
    include_raw_cps: bool = False,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
    workbook: Optional[Any] = None,
    return_metadata: bool = False,
) -> Any:
    """
    Exports a single-sheet, multi-element Excel workbook populated with live
    Excel formulas (SLOPE, INTERCEPT, RSQ, inverse prediction, dilution,
    blank subtraction, prep math, and dynamic Sample LoQ evaluation).
    """
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    is_stream = output_path is not None and hasattr(output_path, "write")
    out_file: Optional[Path] = None
    if output_path is not None and not is_stream:
        out_file = Path(output_path)  # type: ignore[arg-type]
        out_file.parent.mkdir(parents=True, exist_ok=True)

    loq_dict = instrument_loqs or {}

    # Ensure internal standard ratios are calculated if not already processed
    has_is = any(bool(s.is_corrected_intensities) for s in batch.samples)
    if not has_is:
        Processor(batch).perform_is_correction()

    # 1. Determine target analytes
    if analytes:
        target_analytes = [a for a in analytes if a in batch.analytes]
    else:
        # Check if samples specify requested_analytes
        req_set = []
        for s in batch.samples:
            if s.requested_analytes:
                for a in s.requested_analytes:
                    if a in batch.analytes and a not in req_set:
                        req_set.append(a)
        if req_set:
            target_analytes = req_set
        else:
            target_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]

    # 2. Determine calibration standards
    # Collect all standards relevant to target analytes
    cal_samples = []
    cal_sample_ids = set()
    for s in batch.samples:
        if getattr(s, "excluded", False):
            continue
        has_known = any(a in s.known_concentrations for a in target_analytes)
        is_std_type = s.sample_type in (SampleType.STANDARD, SampleType.BLANK)
        # Check if specified in batch.analyte_calibration_standards
        is_in_custom_stds = False
        for a in target_analytes:
            std_ids = batch.analyte_calibration_standards.get(a)
            if std_ids and (s.sample_id in std_ids or s.sample_name in std_ids or s.data_file in std_ids):
                is_in_custom_stds = True
                break
        if (has_known and is_std_type) or is_in_custom_stds:
            cal_samples.append(s)
            cal_sample_ids.add(s.sample_id)

    # 3. Determine analytical unknown / client samples
    target_samples: List[Sample]
    if samples:
        target_samples = []
        for sid in samples:
            found_sample = batch.get_sample(sid)
            if found_sample is not None and not getattr(found_sample, "excluded", False):
                target_samples.append(found_sample)
    else:
        target_samples = [
            s for s in batch.samples if s.sample_id not in cal_sample_ids and not getattr(s, "excluded", False)
        ]

    # Check if solid or film matrix is present among target samples
    has_solid = any(s.matrix == SampleMatrix.SOLID for s in target_samples)
    has_film = any(s.matrix == SampleMatrix.FILM for s in target_samples)

    # Initialize Workbook
    if workbook is None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title[:31]  # Excel tab title max 31 chars
    else:
        wb = workbook
        ws = wb.create_sheet(title=sheet_title[:31])
    ws.views.sheetView[0].showGridLines = True

    # Styling definitions
    font_title = Font(name="Calibri", size=13, bold=True, color="1F497D")
    font_sub = Font(name="Calibri", size=10, italic=True, color="595959")
    font_sec = Font(name="Calibri", size=11, bold=True, color="1F497D")
    font_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True)
    font_reg = Font(name="Calibri", size=10)
    font_rep = Font(name="Calibri", size=10, bold=True, color="1F497D")

    fill_cal_head = PatternFill("solid", fgColor="4F81BD")
    fill_param = PatternFill("solid", fgColor="DCE6F1")
    fill_sample_head = PatternFill("solid", fgColor="243F60")
    fill_rep_head = PatternFill("solid", fgColor="366092")
    fill_blank_row = PatternFill("solid", fgColor="F2F2F2")

    thin_border = Side(border_style="thin", color="D9D9D9")
    med_border = Side(border_style="medium", color="4F81BD")
    med_dark = Side(border_style="medium", color="243F60")
    cell_border = Border(left=thin_border, right=thin_border, top=thin_border, bottom=thin_border)
    cal_head_border = Border(left=thin_border, right=thin_border, top=thin_border, bottom=med_border)
    sample_head_border = Border(left=thin_border, right=thin_border, top=thin_border, bottom=med_dark)

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    # -------------------------------------------------------------------------
    # SECTION 1: HEADER
    # -------------------------------------------------------------------------
    title_text = report_title or f"ICP-MS Analytical Report - {batch.name}"
    ws.cell(row=1, column=1, value=title_text).font = font_title
    ws.cell(row=2, column=1, value=f"Batch: {batch.name} | Processed with icptools").font = font_sub

    # -------------------------------------------------------------------------
    # SECTION 2: CALIBRATION STANDARDS & REGRESSION TABLE
    # -------------------------------------------------------------------------
    ws.cell(row=4, column=1, value="1. CALIBRATION STANDARDS & REGRESSION PARAMETERS").font = font_sec

    cal_headers = ["Standard ID", "Level"]
    cal_col_info: Dict[str, Dict[str, int]] = {}
    analyte_weight_modes: Dict[str, str] = {}
    curr_cal_col = 3
    for a in target_analytes:
        is_name = batch.analyte_to_is.get(a, "None")
        a_wt = getattr(batch, "analyte_weightings", {}).get(a, weighting or "none")
        analyte_weight_modes[a] = a_wt
        info_c: Dict[str, int] = {"nom": curr_cal_col, "ratio": curr_cal_col + 1}
        cal_headers.append(f"{a} Nominal (ug/L)")
        cal_headers.append(f"{a} Ratio ({a}/{is_name})")
        curr_cal_col += 2
        if a_wt in ("1/x", "1/x^2"):
            info_c["weight"] = curr_cal_col
            cal_headers.append(f"{a} Weight ({a_wt})")
            curr_cal_col += 1
        cal_col_info[a] = info_c

    # Pre-compute per-analyte positive nominal floor for WLS weight formulas
    analyte_x_floor: Dict[str, float] = {}
    for a in target_analytes:
        pos_concs: List[float] = []
        std_ids_a = batch.analyte_calibration_standards.get(a)
        excl_pts_a = getattr(batch, "excluded_cal_points", {}).get(a, [])
        for s in cal_samples:
            is_excl_a = excl_pts_a and (
                s.sample_id in excl_pts_a
                or (s.sample_name is not None and s.sample_name in excl_pts_a)
                or (s.data_file is not None and s.data_file in excl_pts_a)
            )
            if is_excl_a:
                continue
            is_std_a = True
            if std_ids_a is not None:
                is_std_a = (
                    s.sample_id in std_ids_a
                    or (s.sample_name is not None and s.sample_name in std_ids_a)
                    or (s.data_file is not None and s.data_file in std_ids_a)
                )
            if is_std_a and a in s.known_concentrations and s.known_concentrations[a] > 0.0:
                pos_concs.append(float(s.known_concentrations[a]))
        analyte_x_floor[a] = min(pos_concs) if pos_concs else 1.0

    # Write calibration headers
    cal_head_row = 5
    for col_idx, h in enumerate(cal_headers, 1):
        c = ws.cell(row=cal_head_row, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_cal_head
        c.border = cal_head_border
        c.alignment = align_center

    # Write calibration rows
    cal_start_row = 6
    analyte_std_rows: Dict[str, List[int]] = {a: [] for a in target_analytes}

    for idx, s in enumerate(cal_samples):
        r = cal_start_row + idx
        ws.cell(row=r, column=1, value=s.sample_id).alignment = align_left
        ws.cell(row=r, column=2, value=s.level if s.level is not None else "").alignment = align_center

        for a in target_analytes:
            c_info = cal_col_info[a]
            nom_col = c_info["nom"]
            ratio_col = c_info["ratio"]
            a_wt = analyte_weight_modes[a]

            std_ids = batch.analyte_calibration_standards.get(a)
            excl_pts = getattr(batch, "excluded_cal_points", {}).get(a, [])
            is_excl_for_a = bool(
                excl_pts
                and (
                    s.sample_id in excl_pts
                    or (s.sample_name is not None and s.sample_name in excl_pts)
                    or (s.data_file is not None and s.data_file in excl_pts)
                )
            )
            is_std_for_a = not is_excl_for_a
            if is_std_for_a and std_ids is not None:
                is_std_for_a = (
                    s.sample_id in std_ids
                    or (s.sample_name is not None and s.sample_name in std_ids)
                    or (s.data_file is not None and s.data_file in std_ids)
                )

            if a in s.known_concentrations and is_std_for_a:
                analyte_std_rows[a].append(r)
                nom_conc = s.known_concentrations[a]
                ratio_val = s.is_corrected_intensities.get(a, 0.0)

                c_nom = ws.cell(row=r, column=nom_col, value=nom_conc)
                c_nom.number_format = "#,##0.00"
                c_nom.alignment = align_right

                c_rat = ws.cell(row=r, column=ratio_col, value=ratio_val)
                c_rat.number_format = "0.000000"
                c_rat.alignment = align_right

                if "weight" in c_info:
                    nom_let = get_column_letter(nom_col)
                    x_flr = analyte_x_floor[a]
                    if a_wt == "1/x":
                        w_formula = f"=1/MAX({nom_let}{r},{x_flr!r})"
                    else:
                        w_formula = f"=1/(MAX({nom_let}{r},{x_flr!r})^2)"
                    c_wt = ws.cell(row=r, column=c_info["weight"], value=w_formula)
                    c_wt.number_format = "0.000000"
                    c_wt.alignment = align_right
            else:
                # Blank if this standard does not calibrate analyte 'a'
                ws.cell(row=r, column=nom_col, value=None)
                ws.cell(row=r, column=ratio_col, value=None)
                if "weight" in c_info:
                    ws.cell(row=r, column=c_info["weight"], value=None)

        for col_i in range(1, len(cal_headers) + 1):
            ws.cell(row=r, column=col_i).font = font_reg
            ws.cell(row=r, column=col_i).border = cell_border

    cal_end_row = cal_start_row + len(cal_samples) - 1

    # Calibration Parameter Rows (Slope, Intercept, R2, LoQ)
    param_labels = [
        ("Slope (m)", "0.000000"),
        ("Intercept (b)", "0.000000"),
        ("R-squared (R²)", "0.00000"),
        ("Instrument LoQ (ug/L)", "#,##0.00"),
    ]

    slope_cells: Dict[str, str] = {}
    intercept_cells: Dict[str, str] = {}
    rsq_cells: Dict[str, str] = {}
    loq_cells: Dict[str, str] = {}

    r_slope = cal_end_row + 1
    r_intercept = cal_end_row + 2
    r_rsq = cal_end_row + 3
    r_loq = cal_end_row + 4

    for a in target_analytes:
        rat_col_letter = get_column_letter(cal_col_info[a]["ratio"])
        slope_cells[a] = f"${rat_col_letter}${r_slope}"
        intercept_cells[a] = f"${rat_col_letter}${r_intercept}"
        rsq_cells[a] = f"${rat_col_letter}${r_rsq}"
        loq_cells[a] = f"${rat_col_letter}${r_loq}"

    for p_idx, (lbl, num_fmt) in enumerate(param_labels):
        r = cal_end_row + 1 + p_idx
        c_lbl = ws.cell(row=r, column=1, value=lbl)
        c_lbl.font = font_bold
        c_lbl.fill = fill_param
        c_lbl.border = cell_border
        c_lbl.alignment = align_left

        ws.cell(row=r, column=2, value="").fill = fill_param
        ws.cell(row=r, column=2).border = cell_border

        for a in target_analytes:
            c_info = cal_col_info[a]
            nom_col_idx = c_info["nom"]
            rat_col_idx = c_info["ratio"]
            nom_col_letter = get_column_letter(nom_col_idx)
            rat_col_letter = get_column_letter(rat_col_idx)

            # Determine row range for analyte 'a'
            rows_for_a = analyte_std_rows[a]
            if rows_for_a:
                a_start_r = min(rows_for_a)
                a_end_r = max(rows_for_a)
            else:
                a_start_r = cal_start_row
                a_end_r = cal_end_row

            has_gaps = len(rows_for_a) > 0 and len(rows_for_a) < (a_end_r - a_start_r + 1)
            x_rng = f"{nom_col_letter}{a_start_r}:{nom_col_letter}{a_end_r}"
            y_rng = f"{rat_col_letter}{a_start_r}:{rat_col_letter}{a_end_r}"

            c_val = ws.cell(row=r, column=rat_col_idx)
            c_blank = ws.cell(row=r, column=nom_col_idx)
            c_blank.fill = fill_param
            c_blank.border = cell_border
            if "weight" in c_info:
                c_w_blank = ws.cell(row=r, column=c_info["weight"])
                c_w_blank.fill = fill_param
                c_w_blank.border = cell_border

            a_wt = analyte_weight_modes[a]

            if p_idx == 0:  # Slope
                if a_wt in ("1/x", "1/x^2"):
                    wt_let = get_column_letter(c_info["weight"])
                    w_rng = f"{wt_let}{a_start_r}:{wt_let}{a_end_r}"
                    c_val.value = (
                        f"=(SUM({w_rng})*SUMPRODUCT({w_rng},{x_rng},{y_rng})"
                        f"-SUMPRODUCT({w_rng},{x_rng})*SUMPRODUCT({w_rng},{y_rng}))"
                        f"/(SUM({w_rng})*SUMPRODUCT({w_rng},{x_rng},{x_rng})"
                        f"-(SUMPRODUCT({w_rng},{x_rng}))^2)"
                    )
                elif a_wt == "blank_offset":
                    c_val.value = f"=SUMPRODUCT({x_rng}, {y_rng} - {intercept_cells[a]}) / SUMSQ({x_rng})"
                else:
                    c_val.value = f"=SLOPE({y_rng}, {x_rng})"
            elif p_idx == 1:  # Intercept
                if a_wt in ("1/x", "1/x^2"):
                    wt_let = get_column_letter(c_info["weight"])
                    w_rng = f"{wt_let}{a_start_r}:{wt_let}{a_end_r}"
                    c_val.value = (
                        f"=(SUMPRODUCT({w_rng},{y_rng})-{slope_cells[a]}*SUMPRODUCT({w_rng},{x_rng}))/SUM({w_rng})"
                    )
                elif a_wt == "blank_offset":
                    zero_rows = [zr for zr in rows_for_a if ws.cell(row=zr, column=nom_col_idx).value == 0.0]
                    if zero_rows:
                        if len(zero_rows) == 1:
                            c_val.value = f"={rat_col_letter}{zero_rows[0]}"
                        else:
                            zero_refs = ",".join(f"{rat_col_letter}{zr}" for zr in zero_rows)
                            c_val.value = f"=AVERAGE({zero_refs})"
                    else:
                        c_val.value = f"=INTERCEPT({y_rng}, {x_rng})"
                else:
                    c_val.value = f"=INTERCEPT({y_rng}, {x_rng})"
            elif p_idx == 2:  # R2
                if a_wt in ("1/x", "1/x^2"):
                    c_val.value = (
                        f'=1-SUMPRODUCT(({x_rng}<>"")*({y_rng}-({slope_cells[a]}*{x_rng}+{intercept_cells[a]}))^2)'
                        f"/DEVSQ({y_rng})"
                    )
                elif a_wt == "blank_offset":
                    if has_gaps:
                        c_val.value = (
                            f'=1 - SUMPRODUCT(({x_rng}<>"")*({y_rng} - ({slope_cells[a]}*{x_rng} + {intercept_cells[a]}))^2)'
                            f" / DEVSQ({y_rng})"
                        )
                    else:
                        c_val.value = (
                            f"=1 - SUMPRODUCT(({y_rng} - ({slope_cells[a]}*{x_rng} + {intercept_cells[a]}))^2)"
                            f" / DEVSQ({y_rng})"
                        )
                else:
                    c_val.value = f"=RSQ({y_rng}, {x_rng})"
            elif p_idx == 3:  # LoQ
                c_val.value = float(loq_dict.get(a, 0.1))

            c_val.font = font_bold
            c_val.fill = fill_param
            c_val.border = cell_border
            c_val.number_format = num_fmt
            c_val.alignment = align_right

    # -------------------------------------------------------------------------
    # SECTION 3: SAMPLES PROCESSING TABLE
    # -------------------------------------------------------------------------
    sample_start_row = cal_end_row + 7
    ws.cell(row=sample_start_row - 2, column=1, value="2. SAMPLE MEASUREMENTS & DATA PROCESSING").font = font_sec

    # Build Sample Headers (Metadata)
    s_headers = ["Sample ID", "Type", "Matrix", "Dilution"]
    if has_solid:
        s_headers.extend(["Mass (g)", "% Humidity", "Vol (mL)"])
    elif has_film:
        s_headers.append("Vol (mL)")

    meta_len = len(s_headers)
    dil_col_letter = get_column_letter(4)
    mass_col_letter = get_column_letter(5) if has_solid else None
    hum_col_letter = get_column_letter(6) if has_solid else None
    vol_col_letter = get_column_letter(7) if has_solid else (get_column_letter(5) if has_film else None)

    # Determine which analytes have method blanks in this sample set
    # Pre-calculate column offsets for each analyte
    # Columns per analyte: [Ratio, Instr Conc, (optional Blank-Corr), Sample LoQ, Final Conc, Reported]
    analyte_col_info: Dict[str, Dict[str, int]] = {}
    curr_col = meta_len + 1

    if unit is not None:
        unit_str = unit
    elif has_solid:
        unit_str = "mg/kg"
    elif has_film:
        unit_str = "ug"
    else:
        unit_str = "ug/L"
    has_method_blank = any(s.sample_type == SampleType.METHOD_BLANK for s in target_samples)

    for a in target_analytes:
        info = {}
        is_name = batch.analyte_to_is.get(a, "IS")

        s_headers.append(f"{a} Ratio ({a}/{is_name})")
        info["ratio"] = curr_col
        curr_col += 1

        s_headers.append(f"{a} Instr Conc (ug/L)")
        info["instr_conc"] = curr_col
        curr_col += 1

        if has_method_blank:
            s_headers.append(f"{a} Blank-Corr (ug/L)")
            info["blank_corr"] = curr_col
            curr_col += 1

        s_headers.append(f"{a} Sample LoQ ({unit_str})")
        info["sample_loq"] = curr_col
        curr_col += 1

        s_headers.append(f"{a} Final Conc ({unit_str})")
        info["final_conc"] = curr_col
        curr_col += 1

        analyte_col_info[a] = info

    # Write Sample Headers
    head_row_num = sample_start_row - 1
    for col_idx, h in enumerate(s_headers, 1):
        c = ws.cell(row=head_row_num, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_sample_head
        c.border = sample_head_border
        c.alignment = align_center

    # First pass: map method blank rows
    mblk_rows: Dict[Optional[str], List[int]] = {}
    for s_idx, s in enumerate(target_samples):
        r = sample_start_row + s_idx
        if s.sample_type == SampleType.METHOD_BLANK:
            if s.prep_group not in mblk_rows:
                mblk_rows[s.prep_group] = []
            mblk_rows[s.prep_group].append(r)

    # Second pass: write sample rows and formulas
    for s_idx, s in enumerate(target_samples):
        r = sample_start_row + s_idx
        is_blank_sample = s.sample_type == SampleType.METHOD_BLANK

        # Metadata
        ws.cell(row=r, column=1, value=s.sample_id).alignment = align_left
        ws.cell(row=r, column=2, value=s.sample_type.value).alignment = align_center
        ws.cell(row=r, column=3, value=s.matrix.value).alignment = align_center
        c_dil = ws.cell(row=r, column=4, value=s.dilution_factor)
        c_dil.number_format = "#,##0.0"
        c_dil.alignment = align_right

        if has_solid:
            c_mass = ws.cell(row=r, column=5, value=s.mass)
            c_mass.number_format = "#,##0.0000"
            c_mass.alignment = align_right

            c_hum = ws.cell(row=r, column=6, value=s.percent_humidity)
            c_hum.number_format = "0.0"
            c_hum.alignment = align_right

            c_vol = ws.cell(row=r, column=7, value=s.final_volume)
            c_vol.number_format = "#,##0.0"
            c_vol.alignment = align_right
        elif has_film:
            c_vol = ws.cell(row=r, column=5, value=s.final_volume)
            c_vol.number_format = "#,##0.0"
            c_vol.alignment = align_right

        for a in target_analytes:
            cols = analyte_col_info[a]

            ratio_col_let = get_column_letter(cols["ratio"])
            instr_col_let = get_column_letter(cols["instr_conc"])
            final_col_let = get_column_letter(cols["final_conc"])
            loq_col_let = get_column_letter(cols["sample_loq"])

            # 1. Ratio (directly written value as requested)
            ratio_val = s.is_corrected_intensities.get(a, 0.0)
            c_rat = ws.cell(row=r, column=cols["ratio"], value=ratio_val)
            c_rat.number_format = "0.000000"
            c_rat.alignment = align_right

            # 2. Instr Conc formula: =(Ratio - Intercept) / Slope
            int_ref = intercept_cells[a]
            slp_ref = slope_cells[a]
            c_instr = ws.cell(row=r, column=cols["instr_conc"], value=f"=({ratio_col_let}{r}-{int_ref})/{slp_ref}")
            c_instr.number_format = "#,##0.00"
            c_instr.alignment = align_right

            # 3. Blank-Correction (if applicable)
            active_conc_let = instr_col_let
            if "blank_corr" in cols:
                blank_row_list = mblk_rows.get(s.prep_group, [])
                bcorr_col_let = get_column_letter(cols["blank_corr"])
                if blank_row_list and not is_blank_sample:
                    if len(blank_row_list) == 1:
                        ws.cell(
                            row=r,
                            column=cols["blank_corr"],
                            value=f"={instr_col_let}{r}-${instr_col_let}${blank_row_list[0]}",
                        )
                    else:
                        mblk_cell_refs = ",".join(f"${instr_col_let}${br}" for br in blank_row_list)
                        ws.cell(
                            row=r, column=cols["blank_corr"], value=f"={instr_col_let}{r}-AVERAGE({mblk_cell_refs})"
                        )
                else:
                    ws.cell(row=r, column=cols["blank_corr"], value=f"={instr_col_let}{r}")
                c_bcorr = ws.cell(row=r, column=cols["blank_corr"])
                c_bcorr.number_format = "#,##0.00"
                c_bcorr.alignment = align_right
                active_conc_let = bcorr_col_let

            # 4. Sample LoQ formula (dry weight / total mass / liquid basis)
            inst_loq_ref = loq_cells[a]
            if s.matrix == SampleMatrix.SOLID and has_solid:
                # Solid Method LoQ: =(Instr_LoQ * (Vol_mL / 1000) * Dilution) / (Mass_g * (1 - Hum/100))
                base_loq = f"({inst_loq_ref}*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})/({mass_col_letter}{r}*(1-{hum_col_letter}{r}/100))"
                if unit_str == "g/kg":
                    ws.cell(row=r, column=cols["sample_loq"], value=f"=({base_loq})/1000")
                elif unit_str == "% w/w":
                    ws.cell(row=r, column=cols["sample_loq"], value=f"=({base_loq})/10000")
                else:
                    ws.cell(row=r, column=cols["sample_loq"], value=f"={base_loq}")
            elif s.matrix == SampleMatrix.FILM and vol_col_letter is not None:
                # Film/Filter Total Mass Method LoQ (ug or mg)
                base_loq = f"({inst_loq_ref}*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})"
                if unit_str == "mg":
                    ws.cell(row=r, column=cols["sample_loq"], value=f"=({base_loq})/1000")
                else:
                    ws.cell(row=r, column=cols["sample_loq"], value=f"={base_loq}")
            else:
                # Liquid Method LoQ
                if unit_str == "mg/L":
                    ws.cell(row=r, column=cols["sample_loq"], value=f"={inst_loq_ref}*{dil_col_letter}{r}/1000")
                else:
                    ws.cell(row=r, column=cols["sample_loq"], value=f"={inst_loq_ref}*{dil_col_letter}{r}")
            c_sloq = ws.cell(row=r, column=cols["sample_loq"])
            c_sloq.number_format = "#,##0.00"
            c_sloq.alignment = align_right

            # 5. Final Conc formula (dry weight / total mass / liquid basis)
            if s.matrix == SampleMatrix.SOLID and has_solid:
                # Solid Final Conc: =((Conc) * (Vol_mL / 1000) * Dilution) / (Mass_g * (1 - Hum/100))
                base_final = f"(({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})/({mass_col_letter}{r}*(1-{hum_col_letter}{r}/100))"
                if unit_str == "g/kg":
                    ws.cell(row=r, column=cols["final_conc"], value=f"=({base_final})/1000")
                elif unit_str == "% w/w":
                    ws.cell(row=r, column=cols["final_conc"], value=f"=({base_final})/10000")
                else:
                    ws.cell(row=r, column=cols["final_conc"], value=f"={base_final}")
            elif s.matrix == SampleMatrix.FILM and vol_col_letter is not None:
                # Film/Filter Total Mass (ug or mg)
                base_final = f"(({active_conc_let}{r})*({vol_col_letter}{r}/1000)*{dil_col_letter}{r})"
                if unit_str == "mg":
                    ws.cell(row=r, column=cols["final_conc"], value=f"=({base_final})/1000")
                else:
                    ws.cell(row=r, column=cols["final_conc"], value=f"={base_final}")
            else:
                # Liquid Final Conc
                if unit_str == "mg/L":
                    ws.cell(row=r, column=cols["final_conc"], value=f"={active_conc_let}{r}*{dil_col_letter}{r}/1000")
                else:
                    ws.cell(row=r, column=cols["final_conc"], value=f"={active_conc_let}{r}*{dil_col_letter}{r}")
            c_fconc = ws.cell(row=r, column=cols["final_conc"])
            c_fconc.number_format = "#,##0.00"
            c_fconc.alignment = align_right

        # Apply row borders and styling
        for col_i in range(1, len(s_headers) + 1):
            cell_i = ws.cell(row=r, column=col_i)
            cell_i.border = cell_border
            cell_i.font = font_reg
            if is_blank_sample:
                cell_i.fill = fill_blank_row

    sample_end_row = sample_start_row + len(target_samples) - 1

    # -------------------------------------------------------------------------
    # SECTION 4: CLIENT REPORT SUMMARY TABLE (CLEAN, COMPACT, COPY-PASTE READY)
    # -------------------------------------------------------------------------
    client_start_row = sample_end_row + 4
    ws.cell(row=client_start_row - 2, column=1, value="3. FINAL CLIENT REPORT (REPORTED RESULTS)").font = font_sec

    # Client report headers: Sample ID followed by element names without mass number
    client_headers = ["Sample ID"]
    for a in target_analytes:
        elem_name = batch.analytes[a].element if (a in batch.analytes and batch.analytes[a].element) else a
        client_headers.append(f"{elem_name} ({unit_str})")

    # Write Client Report Headers
    cl_head_row_num = client_start_row - 1
    for col_idx, h in enumerate(client_headers, 1):
        c = ws.cell(row=cl_head_row_num, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_rep_head
        c.border = sample_head_border
        c.alignment = align_center

    # Filter for client samples only (exclude laboratory method blanks and QCs)
    client_samples = [
        (s_idx, s)
        for s_idx, s in enumerate(target_samples)
        if s.sample_type not in (SampleType.METHOD_BLANK, SampleType.QC, SampleType.DUPLICATE, SampleType.SPIKE)
    ]

    # Write Client Report Rows (referencing Section 2 calculation cells)
    for cl_idx, (s_idx, s) in enumerate(client_samples):
        r_client = client_start_row + cl_idx
        r_proc = sample_start_row + s_idx

        sample_label = s.display_name
        c_id = ws.cell(row=r_client, column=1, value=sample_label)
        c_id.alignment = align_left
        c_id.font = font_bold
        c_id.border = cell_border

        for a_idx, a in enumerate(target_analytes):
            cols = analyte_col_info[a]
            final_col_let = get_column_letter(cols["final_conc"])
            loq_col_let = get_column_letter(cols["sample_loq"])

            a_loq = float(loq_dict.get(a, 0.1))
            if isinstance(decimals, dict):
                a_dec = decimals.get(a, _get_loq_format_and_decimals(a_loq)[1])
                fmt_str = "0." + "0" * a_dec
            elif isinstance(decimals, int):
                a_dec = decimals
                fmt_str = "0." + "0" * a_dec
            else:
                fmt_str, a_dec = _get_loq_format_and_decimals(a_loq)

            # Formula referencing Section 2's Final Conc and Sample LoQ
            c_val = ws.cell(
                row=r_client,
                column=2 + a_idx,
                value=f'=IF({final_col_let}{r_proc}<{loq_col_let}{r_proc}, "< " & TEXT({loq_col_let}{r_proc}, "{fmt_str}"), ROUND({final_col_let}{r_proc}, {a_dec}))',
            )
            c_val.font = font_rep
            c_val.alignment = align_right
            c_val.border = cell_border

    # -------------------------------------------------------------------------
    # OPTIONAL: QA/QC CONTROL SHEET (ISO 17025)
    # -------------------------------------------------------------------------
    has_qc_samples = any(
        s.sample_type in (SampleType.QC, SampleType.DUPLICATE, SampleType.SPIKE)
        or bool(s.expected_concentrations)
        or bool(s.spike_concentrations)
        for s in batch.samples
    )
    if include_qc_sheet or (has_qc_samples and workbook is None and not return_metadata):
        _write_qc_worksheet(wb, batch, qc_limits=qc_limits)

    # -------------------------------------------------------------------------
    # Auto-adjust column widths
    # -------------------------------------------------------------------------
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = "1234567.89"  # approximate formula output length
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = max(max_len + 3, 13)

    if is_stream:
        wb.save(output_path)
    elif out_file:
        wb.save(out_file)

    meta = {
        "sheet_title": ws.title,
        "client_start_row": client_start_row,
        "client_samples": [
            (s.display_name, client_start_row + cl_idx) for cl_idx, (s_idx, s) in enumerate(client_samples)
        ],
        "sample_rows": {s.sample_id: sample_start_row + s_idx for s_idx, s in enumerate(target_samples)},
        "analyte_col_info": analyte_col_info,
        "unit": unit_str,
        "target_analytes": target_analytes,
        "sample_start_row": sample_start_row,
    }

    if return_metadata:
        return wb, meta
    if is_stream:
        return output_path
    if out_file:
        return out_file
    return wb


def export_excel_formula_bytes(
    batch: Batch,
    instrument_loqs: Optional[Dict[str, float]] = None,
    analytes: Optional[List[str]] = None,
    samples: Optional[List[str]] = None,
    sheet_title: str = "Analytical_Report",
    report_title: Optional[str] = None,
    unit: Optional[str] = None,
    weighting: Optional[str] = None,
    decimals: Optional[Union[int, Dict[str, int]]] = None,
    include_raw_cps: bool = False,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
) -> bytes:
    """Exports the native Excel formula report to an in-memory ``bytes`` payload."""
    buf = io.BytesIO()
    export_excel_formula_report(
        batch=batch,
        output_path=buf,
        instrument_loqs=instrument_loqs,
        analytes=analytes,
        samples=samples,
        sheet_title=sheet_title,
        report_title=report_title,
        unit=unit,
        weighting=weighting,
        decimals=decimals,
        include_raw_cps=include_raw_cps,
        include_qc_sheet=include_qc_sheet,
        qc_limits=qc_limits,
    )
    return buf.getvalue()


def generate_split_dilution_report(
    batch: Batch,
    high_analytes: List[str],
    low_analytes: List[str],
    high_units: str = "mg/L",
    low_units: str = "ug/L",
    exclude_washes: bool = True,
) -> Dict[str, pd.DataFrame]:
    """
    Generates 3 DataFrames for a batch processed with separate dilutions for
    high-concentration and low-concentration (trace) elements:
    1. 'Analitos Altos': High concentration elements from diluted samples (dilution_factor > 1).
    2. 'Analitos Bajos': Low concentration elements from undiluted samples (dilution_factor == 1).
    3. 'Reporte Unificado': Unified table matching sample names, combining high analytes and low analytes.
    """
    high_scale = 0.001 if high_units == "mg/L" else 1.0
    low_scale = 0.001 if low_units == "mg/L" else 1.0

    # 1. Filter samples
    high_samples = [
        s
        for s in batch.samples
        if not getattr(s, "excluded", False)
        and s.sample_type == SampleType.UNKNOWN
        and s.dilution_factor > 1.0
        and (not exclude_washes or not is_wash_sample(s))
    ]
    low_samples = [
        s
        for s in batch.samples
        if not getattr(s, "excluded", False)
        and s.sample_type == SampleType.UNKNOWN
        and s.dilution_factor <= 1.0
        and (not exclude_washes or not is_wash_sample(s))
    ]

    # Sheet 1 DataFrame: Analitos Altos
    rows_high = []
    for s in high_samples:
        row = {
            "Muestra": s.display_name,
            "Archivo": s.data_file,
            "Factor Dilución": s.dilution_factor,
        }
        for a in high_analytes:
            row[f"{a} [CPS]"] = s.raw_intensities.get(a, 0.0)
            row[f"{a} [Instr Conc (ug/L)]"] = s.instrument_concentrations.get(a, 0.0)
            row[f"{a} [Final ({high_units})]"] = s.final_concentrations.get(a, 0.0) * high_scale
        rows_high.append(row)
    df_high = pd.DataFrame(rows_high)

    # Sheet 2 DataFrame: Analitos Bajos
    rows_low = []
    for s in low_samples:
        row = {
            "Muestra": s.display_name,
            "Archivo": s.data_file,
            "Factor Dilución": s.dilution_factor,
        }
        for a in low_analytes:
            row[f"{a} [CPS]"] = s.raw_intensities.get(a, 0.0)
            row[f"{a} [Instr Conc (ug/L)]"] = s.instrument_concentrations.get(a, 0.0)
            row[f"{a} [Final ({low_units})]"] = s.final_concentrations.get(a, 0.0) * low_scale
        rows_low.append(row)
    df_low = pd.DataFrame(rows_low)

    # Sheet 3 DataFrame: Reporte Unificado
    high_map = {s.display_name: s for s in high_samples}
    low_map = {s.display_name: s for s in low_samples}

    # Distinct sample names preserving appearance order
    all_names = []
    for s in high_samples + low_samples:
        name = s.display_name
        if name not in all_names:
            all_names.append(name)

    rows_unified = []
    for name in all_names:
        row = {"Muestra": name}
        s_h = high_map.get(name)
        s_l = low_map.get(name)

        for a in high_analytes:
            elem = batch.analytes[a].element if a in batch.analytes else a
            val = (s_h.final_concentrations.get(a, 0.0) * high_scale) if s_h else None
            row[f"{elem} [{high_units}]"] = val

        for a in low_analytes:
            elem = batch.analytes[a].element if a in batch.analytes else a
            val = (s_l.final_concentrations.get(a, 0.0) * low_scale) if s_l else None
            row[f"{elem} [{low_units}]"] = val

        rows_unified.append(row)
    df_unified = pd.DataFrame(rows_unified)

    return {
        "Analitos Altos": df_high,
        "Analitos Bajos": df_low,
        "Reporte Unificado": df_unified,
    }


def export_split_dilution_report(
    batch: Batch,
    output_path: Union[str, Path, BinaryIO],
    high_analytes: List[str],
    low_analytes: List[str],
    instrument_loqs: Optional[Dict[str, float]] = None,
    high_samples: Optional[List[str]] = None,
    low_samples: Optional[List[str]] = None,
    high_units: str = "mg/L",
    low_units: str = "ug/L",
    weighting: Optional[str] = None,
    decimals: Optional[Union[int, Dict[str, int]]] = None,
    report_title: Optional[str] = None,
    exclude_washes: bool = True,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
) -> Union[Path, BinaryIO]:
    """
    Exports a 3-sheet Excel workbook using the native Excel formula report engine (export_excel_formula_report):
    - Sheet 1: 'Analitos Altos' (Native Agilent report for diluted samples and high analytes)
    - Sheet 2: 'Analitos Bajos' (Native Agilent report for undiluted samples and low analytes)
    - Sheet 3: 'Reporte Unificado' (Consolidated client table linking directly to the client reports of sheets 1 and 2)
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    is_stream = not isinstance(output_path, (str, Path))
    out_file: Optional[Path] = None
    if isinstance(output_path, (str, Path)):
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)

    # Filter samples if not provided
    if high_samples is None:
        high_samples = [
            s.sample_id
            for s in batch.samples
            if not getattr(s, "excluded", False)
            and s.sample_type == SampleType.UNKNOWN
            and s.dilution_factor > 1.0
            and (not exclude_washes or not is_wash_sample(s))
        ]
    if low_samples is None:
        low_samples = [
            s.sample_id
            for s in batch.samples
            if not getattr(s, "excluded", False)
            and s.sample_type == SampleType.UNKNOWN
            and s.dilution_factor <= 1.0
            and (not exclude_washes or not is_wash_sample(s))
        ]

    # 1. Sheet 1: Analitos Altos using native export_excel_formula_report
    title_high = f"{report_title or batch.name} - Analitos Altos (Muestras Diluidas)"
    wb, meta_high = export_excel_formula_report(
        batch=batch,
        analytes=high_analytes,
        samples=high_samples,
        sheet_title="Analitos Altos",
        report_title=title_high,
        unit=high_units,
        weighting=weighting,
        decimals=decimals,
        instrument_loqs=instrument_loqs,
        return_metadata=True,
    )

    # 2. Sheet 2: Analitos Bajos using native export_excel_formula_report
    title_low = f"{report_title or batch.name} - Analitos Bajos (Muestras Sin Diluir)"
    wb, meta_low = export_excel_formula_report(
        batch=batch,
        analytes=low_analytes,
        samples=low_samples,
        sheet_title="Analitos Bajos",
        report_title=title_low,
        unit=low_units,
        weighting=weighting,
        decimals=decimals,
        instrument_loqs=instrument_loqs,
        workbook=wb,
        return_metadata=True,
    )

    # 3. Sheet 3: Reporte Unificado linking to Section 3 (Final Client Report) of both sheets
    ws_unif = wb.create_sheet(title="Reporte Unificado")
    ws_unif.views.sheetView[0].showGridLines = True

    font_title = Font(name="Calibri", size=13, bold=True, color="1F497D")
    font_sub = Font(name="Calibri", size=10, italic=True, color="595959")
    font_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True)
    font_rep = Font(name="Calibri", size=10, bold=True, color="1F497D")

    fill_rep_head = PatternFill("solid", fgColor="366092")
    thin_border = Side(border_style="thin", color="D9D9D9")
    cell_border = Border(left=thin_border, right=thin_border, top=thin_border, bottom=thin_border)
    sample_head_border = Border(
        left=thin_border, right=thin_border, top=thin_border, bottom=Side(border_style="medium", color="243F60")
    )

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    high_dfs = sorted(
        {
            s.dilution_factor
            for sid in high_samples
            if (s := batch.get_sample(sid)) is not None and not getattr(s, "excluded", False)
        }
    )
    if len(high_dfs) == 1:
        df_val = high_dfs[0]
        df_txt = f"1:{int(df_val)}" if float(df_val).is_integer() else f"1:{df_val:g}"
        dil_subtitle = f"Dilución {df_txt}"
    else:
        dil_subtitle = "Diluidas"

    ws_unif.cell(
        row=1, column=1, value=f"{report_title or batch.name} - Reporte Unificado Consolidado"
    ).font = font_title
    ws_unif.cell(
        row=2,
        column=1,
        value=f"Batch: {batch.name} | Pestaña 3: Fusión de Analitos Altos ({dil_subtitle}) y Analitos Bajos (Sin Diluir)",
    ).font = font_sub

    headers_unif = ["Sample ID"]
    for a in high_analytes:
        elem = batch.analytes[a].element if a in batch.analytes else a
        headers_unif.append(f"{elem} ({high_units})")
    for a in low_analytes:
        elem = batch.analytes[a].element if a in batch.analytes else a
        headers_unif.append(f"{elem} ({low_units})")

    head_row_num = 4
    for col_idx, h in enumerate(headers_unif, 1):
        c = ws_unif.cell(row=head_row_num, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_rep_head
        c.border = sample_head_border
        c.alignment = align_center

    high_row_map = {name: r for name, r in meta_high["client_samples"]}
    low_row_map = {name: r for name, r in meta_low["client_samples"]}

    all_names = list(
        dict.fromkeys(
            [name for name, _ in meta_high["client_samples"]] + [name for name, _ in meta_low["client_samples"]]
        )
    )

    client_start_row = 5
    for idx, name in enumerate(all_names):
        r = client_start_row + idx

        c_id = ws_unif.cell(row=r, column=1, value=name)
        c_id.alignment = align_left
        c_id.font = font_bold
        c_id.border = cell_border

        # High analytes link to Section 3 of 'Analitos Altos' (already in high_units)
        col_cursor = 2
        r_high = high_row_map.get(name)
        for a_idx, _a in enumerate(high_analytes):
            target_col_let = get_column_letter(2 + a_idx)
            if r_high is not None:
                formula = f"='Analitos Altos'!{target_col_let}{r_high}"
                c_val = ws_unif.cell(row=r, column=col_cursor, value=formula)
            else:
                c_val = ws_unif.cell(row=r, column=col_cursor, value="")
            c_val.font = font_rep
            c_val.number_format = "#,##0.00" if high_units == "mg/L" else "#,##0"
            c_val.alignment = align_right
            c_val.border = cell_border
            col_cursor += 1

        # Low analytes link to Section 3 of 'Analitos Bajos'
        r_low = low_row_map.get(name)
        for b_idx, a in enumerate(low_analytes):
            target_col_let = get_column_letter(2 + b_idx)
            if r_low is not None:
                formula = f"='Analitos Bajos'!{target_col_let}{r_low}"
                c_val = ws_unif.cell(row=r, column=col_cursor, value=formula)
            else:
                c_val = ws_unif.cell(row=r, column=col_cursor, value="")
            c_val.font = font_rep
            a_loq = float((instrument_loqs or {}).get(a, 0.1))
            if isinstance(decimals, dict):
                a_dec = decimals.get(a, _get_loq_format_and_decimals(a_loq)[1])
                fmt_str = "0." + "0" * a_dec
            elif isinstance(decimals, int):
                fmt_str = "0." + "0" * decimals
            else:
                fmt_str, _ = _get_loq_format_and_decimals(a_loq)
            c_val.number_format = f"#,##{fmt_str}"
            c_val.alignment = align_right
            c_val.border = cell_border
            col_cursor += 1

    for col in ws_unif.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = "12345.678"
            max_len = max(max_len, len(val_str))
        ws_unif.column_dimensions[col_letter].width = max(max_len + 3, 13)

    if include_qc_sheet:
        _write_qc_worksheet(wb, batch, qc_limits=qc_limits)

    if is_stream:
        assert not isinstance(output_path, (str, Path))
        wb.save(output_path)
        return output_path
    assert out_file is not None
    wb.save(out_file)
    return out_file


def export_split_dilution_bytes(
    batch: Batch,
    high_analytes: List[str],
    low_analytes: List[str],
    instrument_loqs: Optional[Dict[str, float]] = None,
    high_samples: Optional[List[str]] = None,
    low_samples: Optional[List[str]] = None,
    high_units: str = "mg/L",
    low_units: str = "ug/L",
    weighting: Optional[str] = None,
    decimals: Optional[Union[int, Dict[str, int]]] = None,
    report_title: Optional[str] = None,
    exclude_washes: bool = True,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
) -> bytes:
    """Exports the 3-sheet split-dilution Excel workbook to an in-memory ``bytes`` payload."""
    buf = io.BytesIO()
    export_split_dilution_report(
        batch=batch,
        output_path=buf,
        high_analytes=high_analytes,
        low_analytes=low_analytes,
        instrument_loqs=instrument_loqs,
        high_samples=high_samples,
        low_samples=low_samples,
        high_units=high_units,
        low_units=low_units,
        weighting=weighting,
        decimals=decimals,
        report_title=report_title,
        exclude_washes=exclude_washes,
        include_qc_sheet=include_qc_sheet,
        qc_limits=qc_limits,
    )
    return buf.getvalue()
