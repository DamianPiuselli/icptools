"""
Generalized multi-dilution and auto-ranging reporting engine for icptools.
Supports N-dilution levels and automatic selection of the best dilution factor per analyte.
"""

import io
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple, Union

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import Batch, Sample, SampleMatrix, SampleType
from .reporting import _get_loq_format_and_decimals, _write_qc_worksheet, export_excel_formula_report


def select_optimal_dilution(
    samples_for_same_id: List[Sample],
    analyte: str,
    max_standard_conc: Optional[float] = None,
    loq: Optional[float] = None,
) -> Sample:
    """
    Selects the optimal sample dilution for a given analyte.
    Criteria:
    1. Prefer dilution where instrument concentration is within [LoQ, Max_Standard].
    2. If all are above max standard, choose highest dilution (least saturated).
    3. If all are below LoQ, choose lowest dilution (closest to detectable signal).
    4. Reject measurements with extreme ISTD suppression (< 50% recovery) if healthier dilution exists.
    """
    if not samples_for_same_id:
        raise ValueError("Cannot select from empty sample list")
    if len(samples_for_same_id) == 1:
        return samples_for_same_id[0]

    # Sort samples by dilution factor ascending (1x, 5x, 10x, 100x)
    sorted_samples = sorted(samples_for_same_id, key=lambda s: s.dilution_factor)

    loq_val = loq or 0.1
    max_std = max_standard_conc or float("inf")

    # Filter out samples with critical ISTD failure (< 50% recovery) if others are healthy
    healthy_samples = []
    for s in sorted_samples:
        rec_values = list(s.is_recovery.values())
        if not rec_values or min(rec_values) >= 50.0:
            healthy_samples.append(s)
    candidates = healthy_samples if healthy_samples else sorted_samples

    # 1. Look for a candidate within calibration range [LoQ, Max_Std]
    in_range = []
    for s in candidates:
        conc = s.instrument_concentrations.get(analyte, 0.0)
        if loq_val <= conc <= max_std:
            in_range.append(s)

    if in_range:
        # Prefer the lowest dilution within range for best precision
        return in_range[0]

    # 2. Check if all are below LoQ -> choose lowest dilution
    all_below = all(s.instrument_concentrations.get(analyte, 0.0) < loq_val for s in candidates)
    if all_below:
        return candidates[0]

    # 3. Otherwise (above max standard) -> choose highest dilution
    return candidates[-1]


def _unit_scale_expr(from_unit: str, to_unit: str) -> str:
    """Returns a numeric Excel multiplier/divisor suffix converting ``from_unit`` to ``to_unit``."""
    src = from_unit.strip().lower()
    dst = to_unit.strip().lower()
    if src == dst:
        return ""
    if src == "mg/l" and dst == "ug/l":
        return "*1000"
    if src == "ug/l" and dst == "mg/l":
        return "/1000"
    return ""


def export_multidilution_report(
    batch: Batch,
    output_path: Union[str, Path, BinaryIO],
    dilution_groups: Optional[Dict[str, List[str]]] = None,
    instrument_loqs: Optional[Dict[str, float]] = None,
    units: Optional[Dict[str, str]] = None,
    unit: Optional[str] = None,
    analytes: Optional[List[str]] = None,
    samples: Optional[List[str]] = None,
    weighting: Optional[str] = None,
    report_title: Optional[str] = None,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
) -> Union[Path, BinaryIO]:
    """
    Exports an auditable multi-sheet Excel report for batches measured across N dilution levels:
    - Creates one auditable Agilent sheet for each distinct dilution level (e.g. 'DF_1x', 'DF_100x').
    - Creates a 'Reporte Unificado' client sheet linking dynamically to the appropriate tab per analyte.
    """
    del dilution_groups  # retained for signature compatibility
    is_stream = not isinstance(output_path, (str, Path))
    out_file: Optional[Path] = None
    if isinstance(output_path, (str, Path)):
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
    loq_dict = instrument_loqs or {}
    unit_map = units or {}

    allowed_sample_ids = set(samples) if samples is not None else None

    # Identify all distinct dilution factors among non-excluded unknown samples
    unknown_samples = [
        s
        for s in batch.samples
        if not getattr(s, "excluded", False)
        and s.sample_type == SampleType.UNKNOWN
        and (allowed_sample_ids is None or s.sample_id in allowed_sample_ids)
    ]
    distinct_dfs = sorted(list({s.dilution_factor for s in unknown_samples}))
    if not distinct_dfs:
        distinct_dfs = [1.0]

    has_solid = any(s.matrix == SampleMatrix.SOLID for s in unknown_samples)
    has_film = any(s.matrix == SampleMatrix.FILM for s in unknown_samples)
    default_batch_unit = unit or ("mg/kg" if has_solid else ("ug" if has_film else "ug/L"))

    # Resolve uniform unit per DF sheet (explicit per-DF override -> explicit unit -> batch matrix default)
    sheet_units: Dict[float, str] = {}
    for df_factor in distinct_dfs:
        df_key_raw = str(df_factor)
        df_key_int = str(int(df_factor)) if float(df_factor).is_integer() else df_key_raw
        sheet_units[df_factor] = unit_map.get(df_key_raw) or unit_map.get(df_key_int) or default_batch_unit

    quant_analytes = (
        [a for a in analytes if a in batch.analytes and not batch.analytes[a].is_internal_standard]
        if analytes
        else [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    )

    # Determine calibration maximum standard concentration per analyte
    max_standards = {}
    for a in quant_analytes:
        knowns = [s.known_concentrations[a] for s in batch.samples if a in s.known_concentrations]
        max_standards[a] = max(knowns) if knowns else 100.0

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    dil_sheets_meta: Dict[float, dict] = {}
    active_prep_groups = {s.prep_group for s in unknown_samples if s.prep_group is not None}

    for df_factor in distinct_dfs:
        tab_name = f"DF_{int(df_factor)}x" if df_factor.is_integer() else f"DF_{df_factor}x"
        samples_at_df = [
            s.sample_id
            for s in batch.samples
            if not getattr(s, "excluded", False)
            and (
                (
                    s.sample_type == SampleType.UNKNOWN
                    and s.dilution_factor == df_factor
                    and (allowed_sample_ids is None or s.sample_id in allowed_sample_ids)
                )
                or s.sample_type in (SampleType.BLANK, SampleType.STANDARD)
                or (
                    s.sample_type == SampleType.METHOD_BLANK
                    and (
                        allowed_sample_ids is None
                        or s.sample_id in allowed_sample_ids
                        or s.prep_group in active_prep_groups
                    )
                )
            )
        ]

        wb, meta = export_excel_formula_report(
            batch=batch,
            analytes=quant_analytes,
            samples=samples_at_df,
            sheet_title=tab_name,
            report_title=f"{report_title or batch.name} - Dilución {df_factor}x",
            unit=sheet_units[df_factor],
            weighting=weighting,
            instrument_loqs=loq_dict,
            workbook=wb,
            return_metadata=True,
        )
        dil_sheets_meta[df_factor] = meta

    # Create Unified Sheet
    ws_unif = wb.create_sheet(title="Reporte Unificado", index=0)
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

    ws_unif.cell(
        row=1, column=1, value=f"{report_title or batch.name} - Reporte Unificado Consolidado"
    ).font = font_title
    ws_unif.cell(
        row=2,
        column=1,
        value=f"Batch: {batch.name} | Consolidación dinámica de {len(distinct_dfs)} niveles de dilución",
    ).font = font_sub

    # Determine unique client sample names (SampleType.UNKNOWN only, matching client_samples filter)
    client_names: List[str] = []
    samples_by_name: Dict[str, List[Sample]] = {}
    for s in unknown_samples:
        name = s.display_name
        if name not in samples_by_name:
            samples_by_name[name] = []
            client_names.append(name)
        samples_by_name[name].append(s)

    # Pre-select optimal dilution per (client sample name, analyte) so headers & units stay 100% consistent
    selected_samples: Dict[Tuple[str, str], Sample] = {}
    for name in client_names:
        samples_group = samples_by_name[name]
        for a in quant_analytes:
            selected_samples[(name, a)] = select_optimal_dilution(
                samples_group, analyte=a, max_standard_conc=max_standards.get(a), loq=loq_dict.get(a, 0.1)
            )

    # Resolve unified column unit and whether mixed-unit normalization is needed
    analyte_target_unit: Dict[str, str] = {}
    analyte_mixed_units: Dict[str, bool] = {}
    for a in quant_analytes:
        used_units = {sheet_units[selected_samples[(name, a)].dilution_factor] for name in client_names}
        if not used_units:
            analyte_target_unit[a] = default_batch_unit
            analyte_mixed_units[a] = False
        elif len(used_units) == 1:
            analyte_target_unit[a] = next(iter(used_units))
            analyte_mixed_units[a] = False
        else:
            analyte_target_unit[a] = unit or ("mg/kg" if has_solid else "ug/L")
            analyte_mixed_units[a] = True

    # Headers
    headers_unif = ["Sample ID"]
    for a in quant_analytes:
        elem = batch.analytes[a].element
        headers_unif.append(f"{elem} ({analyte_target_unit[a]})")

    head_row_num = 4
    for col_idx, h in enumerate(headers_unif, 1):
        c = ws_unif.cell(row=head_row_num, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_rep_head
        c.border = sample_head_border
        c.alignment = Alignment(horizontal="center", vertical="center")

    client_start_row = 5
    for idx, name in enumerate(client_names):
        r = client_start_row + idx
        c_id = ws_unif.cell(row=r, column=1, value=name)
        c_id.alignment = Alignment(horizontal="left", vertical="center")
        c_id.font = font_bold
        c_id.border = cell_border

        for a_idx, a in enumerate(quant_analytes):
            best_sample = selected_samples[(name, a)]
            df_factor = best_sample.dilution_factor
            meta = dil_sheets_meta.get(df_factor)
            target_col_let = get_column_letter(2 + a_idx)
            fmt_str, dec = _get_loq_format_and_decimals(loq_dict.get(a, 0.1))

            c_val = ws_unif.cell(row=r, column=2 + a_idx)
            if meta and not analyte_mixed_units[a]:
                match_r = next((r_num for s_label, r_num in meta["client_samples"] if s_label == name), None)
                c_val.value = f"='{meta['sheet_title']}'!{target_col_let}{match_r}" if match_r else ""
            elif meta and analyte_mixed_units[a]:
                src_unit = sheet_units[df_factor]
                dst_unit = analyte_target_unit[a]
                scale_expr = _unit_scale_expr(src_unit, dst_unit)
                sample_row = meta.get("sample_rows", {}).get(best_sample.sample_id)
                col_info = meta.get("analyte_col_info", {}).get(a)
                if sample_row and col_info:
                    sh = meta["sheet_title"]
                    f_let = get_column_letter(col_info["final_conc"])
                    l_let = get_column_letter(col_info["sample_loq"])
                    f_ref = f"('{sh}'!{f_let}{sample_row}{scale_expr})" if scale_expr else f"'{sh}'!{f_let}{sample_row}"
                    l_ref = f"('{sh}'!{l_let}{sample_row}{scale_expr})" if scale_expr else f"'{sh}'!{l_let}{sample_row}"
                    c_val.value = f'=IF({f_ref}<{l_ref}, "< " & TEXT({l_ref}, "{fmt_str}"), ROUND({f_ref}, {dec}))'
                else:
                    match_r = next((r_num for s_label, r_num in meta["client_samples"] if s_label == name), None)
                    c_val.value = f"='{meta['sheet_title']}'!{target_col_let}{match_r}" if match_r else ""
            else:
                c_val.value = ""

            c_val.font = font_rep
            c_val.border = cell_border
            c_val.alignment = Alignment(horizontal="right", vertical="center")
            c_val.number_format = fmt_str

    for col in ws_unif.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col)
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


def export_multidilution_bytes(
    batch: Batch,
    dilution_groups: Optional[Dict[str, List[str]]] = None,
    instrument_loqs: Optional[Dict[str, float]] = None,
    units: Optional[Dict[str, str]] = None,
    unit: Optional[str] = None,
    analytes: Optional[List[str]] = None,
    samples: Optional[List[str]] = None,
    weighting: Optional[str] = None,
    report_title: Optional[str] = None,
    include_qc_sheet: bool = False,
    qc_limits: Optional[Any] = None,
) -> bytes:
    """Exports the multi-dilution auto-ranging Excel workbook to an in-memory ``bytes`` payload."""
    buf = io.BytesIO()
    export_multidilution_report(
        batch=batch,
        output_path=buf,
        dilution_groups=dilution_groups,
        instrument_loqs=instrument_loqs,
        units=units,
        unit=unit,
        analytes=analytes,
        samples=samples,
        weighting=weighting,
        report_title=report_title,
        include_qc_sheet=include_qc_sheet,
        qc_limits=qc_limits,
    )
    return buf.getvalue()
