"""Shared OpenPyXL styling, column auto-fitting, and QA/QC worksheet builder for Excel reports."""

from dataclasses import dataclass
from typing import Any, Optional

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import Batch


@dataclass(frozen=True)
class ExcelStyles:
    """Reusable Cobalt/Navy Calibri styling primitives shared by Excel report exporters."""

    font_title: Font
    font_sub: Font
    font_sec: Font
    font_head: Font
    font_bold: Font
    font_reg: Font
    font_rep: Font
    font_pass: Font
    font_fail: Font
    fill_cal_head: PatternFill
    fill_param: PatternFill
    fill_sample_head: PatternFill
    fill_rep_head: PatternFill
    fill_blank_row: PatternFill
    fill_pass: PatternFill
    fill_fail: PatternFill
    cell_border: Border
    cal_head_border: Border
    sample_head_border: Border
    align_center: Alignment
    align_left: Alignment
    align_right: Alignment


def build_excel_styles() -> ExcelStyles:
    """Builds the standard icptools Cobalt/Navy Excel style bundle."""
    thin = Side(border_style="thin", color="D9D9D9")
    med_blue = Side(border_style="medium", color="4F81BD")
    med_dark = Side(border_style="medium", color="243F60")
    return ExcelStyles(
        font_title=Font(name="Calibri", size=13, bold=True, color="1F497D"),
        font_sub=Font(name="Calibri", size=10, italic=True, color="595959"),
        font_sec=Font(name="Calibri", size=11, bold=True, color="1F497D"),
        font_head=Font(name="Calibri", size=10, bold=True, color="FFFFFF"),
        font_bold=Font(name="Calibri", size=10, bold=True),
        font_reg=Font(name="Calibri", size=10),
        font_rep=Font(name="Calibri", size=10, bold=True, color="1F497D"),
        font_pass=Font(name="Calibri", size=10, bold=True, color="375623"),
        font_fail=Font(name="Calibri", size=10, bold=True, color="C65911"),
        fill_cal_head=PatternFill("solid", fgColor="4F81BD"),
        fill_param=PatternFill("solid", fgColor="DCE6F1"),
        fill_sample_head=PatternFill("solid", fgColor="243F60"),
        fill_rep_head=PatternFill("solid", fgColor="366092"),
        fill_blank_row=PatternFill("solid", fgColor="F2F2F2"),
        fill_pass=PatternFill("solid", fgColor="E2EFDA"),
        fill_fail=PatternFill("solid", fgColor="FCE4D6"),
        cell_border=Border(left=thin, right=thin, top=thin, bottom=thin),
        cal_head_border=Border(left=thin, right=thin, top=thin, bottom=med_blue),
        sample_head_border=Border(left=thin, right=thin, top=thin, bottom=med_dark),
        align_center=Alignment(horizontal="center", vertical="center"),
        align_left=Alignment(horizontal="left", vertical="center"),
        align_right=Alignment(horizontal="right", vertical="center"),
    )


def auto_fit_columns(
    ws: Any,
    *,
    formula_placeholder: str = "1234567.89",
    min_width: int = 13,
) -> None:
    """Auto-adjusts worksheet column widths with a sensible placeholder for live Excel formulas."""
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = formula_placeholder
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = max(max_len + 3, min_width)


def write_qc_worksheet(
    wb: Any,
    batch: Batch,
    title: str = "Control de Calidad (QA-QC)",
    qc_limits: Optional[Any] = None,
) -> Any:
    """Appends a formatted ISO 17025 QA/QC evaluation worksheet to ``wb``."""
    from .qc import QCEvaluator

    st = build_excel_styles()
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

    ws_qc.cell(row=1, column=1, value="CONTROL DE CALIDAD ANALÍTICO (ISO 17025 / QA-QC)").font = st.font_title
    ws_qc.cell(
        row=2, column=1, value=f"Batch: {batch.name} | Evaluación de % ISTD, CCV/CRM, Duplicados y Spikes"
    ).font = st.font_sub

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
        c.font = st.font_head
        c.fill = st.fill_rep_head
        c.border = st.sample_head_border
        c.alignment = st.align_center

    for idx, res in enumerate(qc_results):
        r = qc_head_row + 1 + idx
        ws_qc.cell(row=r, column=1, value=res.sample_id).alignment = st.align_left
        ws_qc.cell(row=r, column=2, value=res.sample_name).alignment = st.align_left
        ws_qc.cell(row=r, column=3, value=res.qc_type).alignment = st.align_center
        ws_qc.cell(row=r, column=4, value=res.parameter).alignment = st.align_center

        c_fnd = ws_qc.cell(row=r, column=5, value=res.found_value)
        c_fnd.number_format = "#,##0.00"
        c_fnd.alignment = st.align_right

        c_tgt = ws_qc.cell(row=r, column=6, value=res.target_value if res.target_value is not None else "")
        if res.target_value is not None:
            c_tgt.number_format = "#,##0.00"
        c_tgt.alignment = st.align_right

        c_rec = ws_qc.cell(row=r, column=7, value=res.recovery_or_rpd)
        c_rec.number_format = "0.0"
        c_rec.alignment = st.align_right

        c_low = ws_qc.cell(row=r, column=8, value=res.lower_limit)
        c_low.number_format = "0.0"
        c_low.alignment = st.align_right

        c_upp = ws_qc.cell(row=r, column=9, value=res.upper_limit)
        c_upp.number_format = "0.0"
        c_upp.alignment = st.align_right

        c_stat = ws_qc.cell(row=r, column=10, value=res.status)
        c_stat.alignment = st.align_center
        if res.status == "PASS":
            c_stat.fill = st.fill_pass
            c_stat.font = st.font_pass
        else:
            c_stat.fill = st.fill_fail
            c_stat.font = st.font_fail

        ws_qc.cell(row=r, column=11, value=res.details).alignment = st.align_left

        for col_i in range(1, len(qc_headers) + 1):
            ws_qc.cell(row=r, column=col_i).border = st.cell_border
            if col_i != 10:
                ws_qc.cell(row=r, column=col_i).font = st.font_reg

    auto_fit_columns(ws_qc, min_width=12)
    return ws_qc
