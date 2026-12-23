"""
Pure-Python workbench helpers for the interactive ICP-MS / ICP-OES app (zero Streamlit dependency).
Provides in-memory loaders, self-contained demo datasets, contextual action cues,
table bridges, and export dispatchers.
"""

import io
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
import pandas as pd

from ..calibration import estimate_instrumental_lod_loq
from ..models import Batch, SampleMatrix, SampleType
from ..multidilution import export_multidilution_bytes, select_optimal_dilution
from ..parsers.agilent import apply_calibration_table, parse_agilent_calibration, parse_agilent_counts
from ..parsers.generic import list_excel_sheets, parse_generic_counts
from ..parsers.prep import apply_sample_prep
from ..pipeline import Processor
from ..profiles.recipe import RunRecipe, SampleOverride
from ..reporting import (
    _get_loq_format_and_decimals,
    export_excel_formula_bytes,
    export_split_dilution_bytes,
)
from ..reporting_html import export_html_report_bytes

DemoKey = Literal["water_split_dilution", "soil_digestion", "mixed_standard_mix"]


@dataclass
class DemoBundle:
    """Self-contained in-memory demo dataset and suggested RunRecipe."""

    key: DemoKey
    title: str
    counts_name: str
    counts_bytes: bytes
    cal_name: Optional[str]
    cal_bytes: Optional[bytes]
    prep_name: Optional[str]
    prep_bytes: Optional[bytes]
    recipe: RunRecipe


def _resolve_sheet_name(data: bytes, filename: str, requested: Union[int, str]) -> Union[int, str]:
    sheets = list_excel_sheets(data, filename=filename)
    if not sheets:
        return 0
    if isinstance(requested, str) and requested in sheets:
        return requested
    if isinstance(requested, int) and 0 <= requested < len(sheets):
        return requested
    return 0


def load_batch_from_bytes(
    counts_bytes: bytes,
    counts_name: str,
    *,
    parser_mode: Literal["agilent", "generic"] = "agilent",
    counts_sheet: Union[int, str] = 0,
    header_row: int = 0,
    delimiter: Optional[str] = None,
    decimal: str = ".",
    cal_bytes: Optional[bytes] = None,
    cal_sheet: Union[int, str] = 0,
    prep_bytes: Optional[bytes] = None,
    prep_name: Optional[str] = None,
    prep_sheet: Union[int, str] = 0,
    analyte_cols: Optional[List[str]] = None,
    istd_cols: Optional[List[str]] = None,
) -> Batch:
    """Loads a Batch purely from in-memory bytes with optional CAL.xlsx and sample prep sheet."""
    resolved_counts_sheet = _resolve_sheet_name(counts_bytes, counts_name, counts_sheet)
    if parser_mode == "generic":
        batch = parse_generic_counts(
            counts_bytes,
            filename=counts_name,
            sheet_name=resolved_counts_sheet,
            header_row=header_row,
            delimiter=delimiter,
            decimal=decimal,
            analyte_cols=analyte_cols,
            istd_cols=istd_cols,
        )
    else:
        batch = parse_agilent_counts(
            counts_bytes,
            sheet_name=resolved_counts_sheet,
            batch_name=counts_name.rsplit(".", 1)[0] or "Agilent_Batch",
        )
        if cal_bytes is not None:
            resolved_cal_sheet = _resolve_sheet_name(cal_bytes, "CAL.xlsx", cal_sheet)
            cal_data = parse_agilent_calibration(cal_bytes, sheet_name=resolved_cal_sheet)
            apply_calibration_table(batch, cal_data)

    if prep_bytes is not None:
        p_name = prep_name or "prep.csv"
        resolved_prep_sheet = _resolve_sheet_name(prep_bytes, p_name, prep_sheet)
        apply_sample_prep(batch, prep_bytes, sheet_name=resolved_prep_sheet, filename=p_name)

    return batch


def _agilent_xlsx_bytes(headers: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=headers).to_excel(buf, sheet_name="Sheet1", index=False)
    return buf.getvalue()


def build_demo_dataset(demo_key: DemoKey) -> DemoBundle:
    """Builds a 100% in-memory ICP-MS demo bundle (zero filesystem dependency for WASM)."""
    if demo_key == "water_split_dilution":
        cal_headers = ["Analyte", "ISTD", "Units", "Level 1", "Level 2", "Level 3", "Level 4", "Level 5"]
        cal_rows: List[List[Any]] = [
            ["Name", "ISTD", "Units", "Level 1", "Level 2", "Level 3", "Level 4", "Level 5"],
            ["Na", "Sc", "ug/L", 0.0, 50.0, 200.0, 500.0, 1000.0],
            ["Mg", "Sc", "ug/L", 0.0, 50.0, 200.0, 500.0, 1000.0],
            ["K", "Sc", "ug/L", 0.0, 50.0, 200.0, 500.0, 1000.0],
            ["Ca", "Sc", "ug/L", 0.0, 50.0, 200.0, 500.0, 1000.0],
            ["Cr", "Sc", "ug/L", 0.0, 1.0, 10.0, 50.0, 100.0],
            ["Cu", "Rh", "ug/L", 0.0, 1.0, 10.0, 50.0, 100.0],
            ["As", "Rh", "ug/L", 0.0, 1.0, 10.0, 50.0, 100.0],
            ["Pb", "Rh", "ug/L", 0.0, 1.0, 10.0, 50.0, 100.0],
        ]
        cal_bytes = _agilent_xlsx_bytes(cal_headers, cal_rows)

        meta_hdrs = ["Sample", "Unnamed: 1", "Unnamed: 2", "Unnamed: 3", "Unnamed: 4", "Unnamed: 5", "Unnamed: 6"]
        meta_row0: List[Any] = [None, "Rjct", "Data File", "Type", "Level", "Sample Name", "Comment"]
        analytes_spec = [
            ("23  Na  [ He ] ", "Na", 0.040, 0.008, "Sc"),
            ("24  Mg  [ He ] ", "Mg", 0.035, 0.006, "Sc"),
            ("39  K  [ He ] ", "K", 0.028, 0.010, "Sc"),
            ("44  Ca  [ He ] ", "Ca", 0.015, 0.005, "Sc"),
            ("52  Cr  [ He ] ", "Cr", 0.055, 0.002, "Sc"),
            ("63  Cu  [ He ] ", "Cu", 0.062, 0.003, "Rh"),
            ("75  As  [ He ] ", "As", 0.022, 0.001, "Rh"),
            ("208  Pb  [ He ] ", "Pb", 0.080, 0.002, "Rh"),
        ]
        col_hdrs = list(meta_hdrs)
        row0 = list(meta_row0)
        for idx_a, (hdr, _, _, _, _) in enumerate(analytes_spec):
            col_hdrs.extend([hdr, f"Unnamed_rsd_{idx_a}"])
            row0.extend(["CPS", "CPS RSD"])
        col_hdrs.extend(["45  Sc ( ISTD )  [ He ] ", "Unnamed_rsd_sc", "103  Rh ( ISTD )  [ He ] ", "Unnamed_rsd_rh"])
        row0.extend(["CPS", "CPS RSD", "CPS", "CPS RSD"])

        std_levels: List[Dict[str, float]] = [
            {str(r[0]): float(r[3 + lvl_i]) for r in cal_rows[1:]} for lvl_i in range(5)
        ]

        def _make_row(
            data_file: str,
            stype: str,
            level: Any,
            sname: str,
            comment: Any,
            concs: Dict[str, float],
            sc_cps: float = 50000.0,
            rh_cps: float = 48000.0,
            rsd: float = 1.4,
        ) -> List[Any]:
            r: List[Any] = [None, False, data_file, stype, level, sname, comment]
            for _, sym, m, b, istd in analytes_spec:
                base_is = sc_cps if istd == "Sc" else rh_cps
                cps = max(1.0, (m * concs.get(sym, 0.0) + b) * base_is)
                r.extend([round(cps, 1), rsd])
            r.extend([round(sc_cps, 1), 1.1, round(rh_cps, 1), 1.0])
            return r

        rows: List[List[Any]] = [row0]
        for lvl_i in range(5):
            rows.append(
                _make_row(
                    f"00{lvl_i + 1}CAL.d",
                    "CalBlk" if lvl_i == 0 else "CalStd",
                    float(lvl_i + 1),
                    f"S{lvl_i}",
                    None,
                    std_levels[lvl_i],
                )
            )

        river_data = [
            ("RIVER_01 ALPHA", 420.0, 140.0, 95.0, 310.0, 2.4, 5.8, 1.8, 0.9),
            ("RIVER_01 BETA", 428.0, 143.0, 96.5, 315.0, 2.5, 6.0, 1.9, 0.95),
            ("ESTUARY_02", 890.0, 280.0, 180.0, 520.0, 4.1, 12.2, 6.4, 2.3),
            ("SPRING_03", 120.0, 65.0, 30.0, 145.0, 0.15, 0.8, 0.25, 0.04),
        ]
        seq = 6
        for name, na, mg, k, ca, cr, cu, arsen, pb in river_data:
            rows.append(
                _make_row(
                    f"{seq:03d}SMPL.d",
                    "Sample",
                    None,
                    name,
                    "DIL 1:100",
                    {
                        "Na": na,
                        "Mg": mg,
                        "K": k,
                        "Ca": ca,
                        "Cr": cr / 100,
                        "Cu": cu / 100,
                        "As": arsen / 100,
                        "Pb": pb / 100,
                    },
                    sc_cps=49200.0,
                    rh_cps=47500.0,
                )
            )
            seq += 1
            rows.append(
                _make_row(
                    f"{seq:03d}SMPL.d",
                    "Sample",
                    None,
                    name,
                    None,
                    {
                        "Na": na * 100,
                        "Mg": mg * 100,
                        "K": k * 100,
                        "Ca": ca * 100,
                        "Cr": cr,
                        "Cu": cu,
                        "As": arsen,
                        "Pb": pb,
                    },
                    sc_cps=44500.0,
                    rh_cps=43800.0,
                    rsd=2.1,
                )
            )
            seq += 1

        rows.append(
            _make_row(
                f"{seq:03d}WASH.d",
                "Sample",
                None,
                "Lavado HNO3",
                None,
                {"Na": 0.5, "Mg": 0.2, "K": 0.2, "Ca": 0.4, "Cr": 0.02, "Cu": 0.02, "As": 0.01, "Pb": 0.01},
                sc_cps=50100.0,
                rh_cps=48200.0,
            )
        )
        counts_bytes = _agilent_xlsx_bytes(col_hdrs, rows)

        recipe = RunRecipe(
            batch_name="Demo_Environmental_Water",
            parser_mode="agilent",
            counts_sheet="Sheet1",
            cal_sheet="Sheet1",
            report_title="Environmental Water Monitoring — Split Dilution",
            default_weighting="blank_offset",
            report_mode="split_dilution",
            high_analytes=["Na23", "Mg24", "K39", "Ca44"],
            low_analytes=["Cr52", "Cu63", "As75", "Pb208"],
            high_units="mg/L",
            low_units="ug/L",
            instrument_loqs={
                "Na23": 1.0,
                "Mg24": 1.0,
                "K39": 1.0,
                "Ca44": 1.0,
                "Cr52": 0.2,
                "Cu63": 0.2,
                "As75": 0.3,
                "Pb208": 0.1,
            },
            exclude_washes=True,
            include_qc_sheet=True,
            notes="Demo split-dilution run: major cations at 1:100 (mg/L), trace metals undiluted (ug/L).",
        )
        return DemoBundle(
            key="water_split_dilution",
            title="Environmental Water (Split Dilution)",
            counts_name="demo_water_FQ_COUNTS.xlsx",
            counts_bytes=counts_bytes,
            cal_name="demo_water_CAL.xlsx",
            cal_bytes=cal_bytes,
            prep_name=None,
            prep_bytes=None,
            recipe=recipe,
        )

    if demo_key == "soil_digestion":
        cal_headers = ["Analyte", "ISTD", "Units", "Level 1", "Level 2", "Level 3", "Level 4", "Level 5"]
        cal_rows = [
            ["Name", "ISTD", "Units", "Level 1", "Level 2", "Level 3", "Level 4", "Level 5"],
            ["Cr", "Rh", "ug/L", 0.0, 0.5, 5.0, 25.0, 100.0],
            ["Cu", "Rh", "ug/L", 0.0, 0.5, 5.0, 25.0, 100.0],
            ["Zn", "Rh", "ug/L", 0.0, 1.0, 10.0, 50.0, 200.0],
            ["Pb", "Rh", "ug/L", 0.0, 0.5, 5.0, 25.0, 100.0],
        ]
        cal_bytes = _agilent_xlsx_bytes(cal_headers, cal_rows)

        soil_spec = [
            ("52  Cr  [ He ] ", "Cr", 0.050, 0.002),
            ("63  Cu  [ He ] ", "Cu", 0.060, 0.003),
            ("66  Zn  [ He ] ", "Zn", 0.032, 0.005),
            ("208  Pb  [ He ] ", "Pb", 0.075, 0.002),
        ]
        col_hdrs = [
            "Sample",
            "Unnamed: 1",
            "Unnamed: 2",
            "Unnamed: 3",
            "Unnamed: 4",
            "Unnamed: 5",
            "52  Cr  [ He ] ",
            "Unnamed_r1",
            "63  Cu  [ He ] ",
            "Unnamed_r2",
            "66  Zn  [ He ] ",
            "Unnamed_r3",
            "208  Pb  [ He ] ",
            "Unnamed_r4",
            "103  Rh ( ISTD )  [ He ] ",
            "Unnamed_rr",
        ]
        row0 = [
            None,
            "Rjct",
            "Data File",
            "Type",
            "Level",
            "Sample Name",
            "CPS",
            "CPS RSD",
            "CPS",
            "CPS RSD",
            "CPS",
            "CPS RSD",
            "CPS",
            "CPS RSD",
            "CPS",
            "CPS RSD",
        ]
        rows = [row0]

        def _soil_row(
            df_name: str, stype: str, lvl: Any, sname: str, concs: Dict[str, float], rh: float = 50000.0
        ) -> List[Any]:
            r: List[Any] = [None, False, df_name, stype, lvl, sname]
            for _, sym, m, b in soil_spec:
                r.extend([round((m * concs.get(sym, 0.0) + b) * rh, 1), 1.5])
            r.extend([round(rh, 1), 1.2])
            return r

        for lvl_i in range(5):
            concs = {str(cr[0]): float(cr[3 + lvl_i]) for cr in cal_rows[1:]}
            rows.append(
                _soil_row(
                    f"00{lvl_i + 1}CAL.d",
                    "CalBlk" if lvl_i == 0 else "CalStd",
                    float(lvl_i + 1),
                    f"S{lvl_i}",
                    concs,
                )
            )

        rows.append(_soil_row("006MBLK.d", "Sample", None, "MBLK_DIG_1", {"Cr": 0.4, "Cu": 0.6, "Zn": 1.5, "Pb": 0.25}))
        rows.append(
            _soil_row("007CRM.d", "QC", None, "CRM_SOIL", {"Cr": 24.1, "Cu": 26.2, "Zn": 48.0, "Pb": 24.5}, rh=47000.0)
        )
        rows.append(
            _soil_row(
                "008SMPL.d", "Sample", None, "26-001", {"Cr": 18.2, "Cu": 24.5, "Zn": 62.0, "Pb": 15.8}, rh=46500.0
            )
        )
        rows.append(
            _soil_row(
                "009SMPL.d", "Sample", None, "26-002", {"Cr": 22.0, "Cu": 31.0, "Zn": 85.0, "Pb": 21.4}, rh=45200.0
            )
        )
        rows.append(
            _soil_row("010SMPL.d", "Sample", None, "26-003", {"Cr": 9.5, "Cu": 14.0, "Zn": 41.0, "Pb": 8.2}, rh=48100.0)
        )
        rows.append(
            _soil_row(
                "011SMPL.d", "Sample", None, "26-004", {"Cr": 44.0, "Cu": 52.0, "Zn": 120.0, "Pb": 38.6}, rh=44000.0
            )
        )
        counts_bytes = _agilent_xlsx_bytes(col_hdrs, rows)

        prep_df = pd.DataFrame(
            [
                {
                    "Sample ID": "MBLK_DIG_1",
                    "Matrix": "Solid",
                    "Mass (g)": 0.5000,
                    "% Humidity": 0.0,
                    "Volume (mL)": 50.0,
                    "DF": 5.0,
                    "Prep Group": "DIG_A",
                    "Sample Type": "MBLK",
                },
                {
                    "Sample ID": "26-001",
                    "Matrix": "Solid",
                    "Mass (g)": 0.5021,
                    "% Humidity": 18.0,
                    "Volume (mL)": 50.0,
                    "DF": 5.0,
                    "Prep Group": "DIG_A",
                    "Sample Type": "Sample",
                },
                {
                    "Sample ID": "26-002",
                    "Matrix": "Solid",
                    "Mass (g)": 0.4955,
                    "% Humidity": 22.5,
                    "Volume (mL)": 50.0,
                    "DF": 5.0,
                    "Prep Group": "DIG_A",
                    "Sample Type": "Sample",
                },
                {
                    "Sample ID": "26-003",
                    "Matrix": "Solid",
                    "Mass (g)": 0.5110,
                    "% Humidity": 12.0,
                    "Volume (mL)": 50.0,
                    "DF": 5.0,
                    "Prep Group": "DIG_A",
                    "Sample Type": "Sample",
                },
                {
                    "Sample ID": "26-004",
                    "Matrix": "Solid",
                    "Mass (g)": 0.4882,
                    "% Humidity": 24.0,
                    "Volume (mL)": 50.0,
                    "DF": 5.0,
                    "Prep Group": "DIG_A",
                    "Sample Type": "Sample",
                },
            ]
        )
        prep_bytes = prep_df.to_csv(index=False).encode("utf-8")

        recipe = RunRecipe(
            batch_name="Demo_Soil_Digestion",
            parser_mode="agilent",
            report_title="Microwave-Digested Soils — Dry Weight (mg/kg)",
            default_weighting="1/x",
            report_mode="standard",
            unit="mg/kg",
            instrument_loqs={"Cr52": 0.5, "Cu63": 0.5, "Zn66": 1.0, "Pb208": 0.5},
            include_qc_sheet=True,
            sample_overrides=[
                SampleOverride(sample_id="26-001", client_name="SOIL_NORTH_01"),
                SampleOverride(sample_id="26-002", client_name="SOIL_NORTH_02"),
                SampleOverride(sample_id="26-003", client_name="SOIL_SOUTH_03"),
                SampleOverride(sample_id="26-004", client_name="SOIL_SOUTH_04"),
            ],
            notes="Demo solid digestion batch with MBLK subtraction, moisture correction, and client names.",
        )
        return DemoBundle(
            key="soil_digestion",
            title="Digested Soils (Dry Weight + MBLK)",
            counts_name="demo_soil_FQ_COUNTS.xlsx",
            counts_bytes=counts_bytes,
            cal_name="demo_soil_CAL.xlsx",
            cal_bytes=cal_bytes,
            prep_name="demo_soil_prep.csv",
            prep_bytes=prep_bytes,
            recipe=recipe,
        )

    levels = [0.0, 0.5, 2.0, 10.0, 50.0, 100.0, 250.0]
    csv_rows: List[Dict[str, Any]] = []
    rh_base = 50000.0
    for idx, lvl in enumerate(levels):
        cr_c, fe_c, cu_c, pb_c = lvl, lvl * 10.0, lvl, lvl
        fe_ratio = 0.015 * fe_c + 0.02
        if idx == 6:
            fe_ratio *= 0.72
        csv_rows.append(
            {
                "Sample": f"S{idx}",
                "Type": "Blank" if lvl == 0.0 else "Standard",
                "Level": idx + 1,
                "Dilution": 1.0,
                "Cr52": round((0.05 * cr_c + 0.002) * rh_base, 1),
                "Fe56": round(fe_ratio * rh_base, 1),
                "Cu63": round((0.06 * cu_c + 0.003) * rh_base, 1),
                "Pb208": round((0.08 * pb_c + 0.001) * rh_base, 1),
                "Sc45 (ISTD)": rh_base,
            }
        )

    csv_rows.append(
        {
            "Sample": "CCV_10",
            "Type": "CCV",
            "Level": "",
            "Dilution": 1.0,
            "Cr52": round((0.05 * 10.2 + 0.002) * rh_base, 1),
            "Fe56": round((0.015 * 102.0 + 0.02) * rh_base, 1),
            "Cu63": round((0.06 * 9.8 + 0.003) * rh_base, 1),
            "Pb208": round((0.08 * 10.1 + 0.001) * rh_base, 1),
            "Sc45 (ISTD)": 48500.0,
        }
    )
    csv_rows.append(
        {
            "Sample": "EFFLUENT_01",
            "Type": "Sample",
            "Level": "",
            "Dilution": 1.0,
            "Cr52": round((0.05 * 22.0 + 0.002) * 46000.0, 1),
            "Fe56": round((0.015 * 450.0 + 0.02) * 46000.0, 1),
            "Cu63": round((0.06 * 48.0 + 0.003) * 46000.0, 1),
            "Pb208": round((0.08 * 6.5 + 0.001) * 46000.0, 1),
            "Sc45 (ISTD)": 46000.0,
        }
    )
    csv_rows.append(
        {
            "Sample": "EFFLUENT_HIGH",
            "Type": "Sample",
            "Level": "",
            "Dilution": 1.0,
            "Cr52": round((0.05 * 310.0 + 0.002) * 41000.0, 1),
            "Fe56": round((0.015 * 1400.0 + 0.02) * 41000.0, 1),
            "Cu63": round((0.06 * 125.0 + 0.003) * 41000.0, 1),
            "Pb208": round((0.08 * 88.0 + 0.001) * 41000.0, 1),
            "Sc45 (ISTD)": 41000.0,
        }
    )
    csv_bytes = pd.DataFrame(csv_rows).to_csv(index=False).encode("utf-8")

    recipe = RunRecipe(
        batch_name="Demo_Certipur_VI_Generic",
        parser_mode="generic",
        report_title="Generic CSV + Merck Certipur VI Mix",
        default_weighting="1/x^2",
        standard_mix_name="Merck_Certipur_VI",
        standard_mix_levels={f"S{i}": lvl for i, lvl in enumerate(levels)},
        excluded_cal_points={"Fe56": ["S6"]},
        instrument_loqs={"Cr52": 0.2, "Fe56": 2.0, "Cu63": 0.2, "Pb208": 0.1},
        report_mode="standard",
        unit="ug/L",
        include_qc_sheet=True,
        notes="Demo generic CSV with Merck Certipur VI (Fe is 10x Cr); saturated Fe56 point S6 excluded.",
    )
    return DemoBundle(
        key="mixed_standard_mix",
        title="Generic CSV + Merck Certipur VI",
        counts_name="mixed_certipur_run.csv",
        counts_bytes=csv_bytes,
        cal_name=None,
        cal_bytes=None,
        prep_name=None,
        prep_bytes=None,
        recipe=recipe,
    )


def evaluate_istd_cue(batch: Batch, is_limits: Tuple[float, float] = (70.0, 120.0)) -> Dict[str, Any]:
    """Evaluates whether internal standard recoveries remain within acceptable limits."""
    active = [s for s in batch.samples if not s.excluded and s.is_recovery]
    if not active:
        return {
            "status": "unavailable",
            "headline": "No internal standard recovery data available.",
            "details": "Map at least one internal standard (ISTD) column to monitor matrix drift/suppression.",
        }
    lo, hi = is_limits
    out_of_range = [
        (s.display_name, is_name, rec) for s in active for is_name, rec in s.is_recovery.items() if rec < lo or rec > hi
    ]
    if out_of_range:
        sample_names = ", ".join(dict.fromkeys(f"{n} ({k}: {v:.1f}%)" for n, k, v in out_of_range[:4]))
        return {
            "status": "recommended",
            "headline": f"{len(out_of_range)} ISTD reading(s) outside {lo:.0f}–{hi:.0f}% limits.",
            "details": f"Review matrix suppression or exclude washes: {sample_names}.",
        }
    all_recs = [v for s in active for v in s.is_recovery.values()]
    return {
        "status": "optional",
        "headline": f"All ISTD recoveries within {lo:.0f}–{hi:.0f}% ({min(all_recs):.1f}–{max(all_recs):.1f}%).",
        "details": f"Checked {len(active)} active sample(s).",
    }


def evaluate_calibration_cue(
    processor: Processor,
    min_r2: float = 0.995,
    max_re_pct: float = 15.0,
) -> Dict[str, Any]:
    """Summarizes calibration curve linearity (R²) and %RE across all fitted analytes."""
    models = processor.calibration_models
    if not models:
        return {
            "status": "unavailable",
            "headline": "No calibration curves fitted yet.",
            "details": "Provide a CAL.xlsx table or apply a StandardMix preset.",
        }
    issues: List[str] = []
    for name, m in models.items():
        if not m.fit_successful:
            issues.append(f"{name} (fit failed)")
        elif m.r_squared < min_r2:
            issues.append(f"{name} (R²={m.r_squared:.4f})")
        else:
            high_re = [abs(v) for v in m.pct_re.values() if v is not None and abs(v) > max_re_pct]
            if high_re:
                issues.append(f"{name} (max |%RE|={max(high_re):.1f}%)")
    if issues:
        return {
            "status": "recommended",
            "headline": f"{len(issues)} analyte curve(s) need attention.",
            "details": "Consider excluding saturated/flyer standards or switching to 1/x or 1/x^2 weighting: "
            + ", ".join(issues[:6]),
        }
    return {
        "status": "optional",
        "headline": f"All {len(models)} analyte curves pass R² ≥ {min_r2:.3f} and |%RE| ≤ {max_re_pct:.0f}%.",
        "details": "Ready for QA/QC verification and reporting.",
    }


def evaluate_overrange_cue(batch: Batch, processor: Processor) -> Dict[str, Any]:
    """Flags unknown samples exceeding the highest calibration standard."""
    unknowns = [s for s in batch.samples if not s.excluded and s.sample_type == SampleType.UNKNOWN]
    if not unknowns or not processor.calibration_models:
        return {
            "status": "unavailable",
            "headline": "No calibrated unknown samples to check.",
            "details": "",
        }
    hits: List[str] = []
    for s in unknowns:
        for a, m in processor.calibration_models.items():
            if not m.fit_successful or m.max_std_conc <= 0.0:
                continue
            c = s.instrument_concentrations.get(a)
            if c is not None and c > m.max_std_conc:
                hits.append(f"{s.display_name} ({a}: {c:.1f} > {m.max_std_conc:.1f})")
    if hits:
        return {
            "status": "recommended",
            "headline": f"{len(hits)} measurement(s) exceed calibration range.",
            "details": "Use Split/Multi-Dilution reporting or dilute and re-run: " + ", ".join(hits[:4]),
        }
    return {
        "status": "optional",
        "headline": "All unknown measurements are at or below the maximum calibration standard.",
        "details": f"Checked {len(unknowns)} active unknown sample(s).",
    }


def build_samples_editor_df(batch: Batch) -> pd.DataFrame:
    """Returns a PyArrow/WASM-safe DataFrame for interactive sample metadata editing."""
    rows: List[Dict[str, Any]] = []
    for s in batch.samples:
        rows.append(
            {
                "Excluded": bool(s.excluded),
                "Sample ID": str(s.sample_id),
                "Client Name": str(s.client_name or ""),
                "Type": str(s.sample_type.value),
                "Matrix": str(s.matrix.value),
                "Prep Group": str(s.prep_group or ""),
                "Mass (g)": float(s.mass),
                "% Humidity": float(s.percent_humidity),
                "Vol (mL)": float(s.final_volume),
                "DF": float(s.dilution_factor),
                "Parent ID": str(s.parent_sample_id or ""),
            }
        )
    return pd.DataFrame(rows)


def extract_sample_overrides_from_df(
    batch: Batch,
    edited_df: pd.DataFrame,
) -> Tuple[List[str], List[SampleOverride]]:
    """Diffs an edited samples table back into ``(excluded_ids, sample_overrides)``."""
    excluded_ids: List[str] = []
    overrides: List[SampleOverride] = []
    if edited_df is None or edited_df.empty:
        return excluded_ids, overrides

    for _, row in edited_df.iterrows():
        sid = str(row.get("Sample ID", "")).strip()
        if not sid or batch.get_sample(sid) is None:
            continue
        is_excl = bool(row.get("Excluded", False))
        if is_excl:
            excluded_ids.append(sid)
        client_raw = str(row.get("Client Name", "") or "").strip()
        prep_raw = str(row.get("Prep Group", "") or "").strip()
        parent_raw = str(row.get("Parent ID", "") or "").strip()
        stype_raw = str(row.get("Type", "") or "").strip()
        matrix_raw = str(row.get("Matrix", "") or "").strip()

        mass_val = float(row["Mass (g)"]) if pd.notna(row.get("Mass (g)")) and float(row["Mass (g)"]) > 0 else None
        hum_val = (
            float(row["% Humidity"])
            if pd.notna(row.get("% Humidity")) and 0.0 <= float(row["% Humidity"]) < 100.0
            else None
        )
        vol_val = float(row["Vol (mL)"]) if pd.notna(row.get("Vol (mL)")) and float(row["Vol (mL)"]) > 0 else None
        df_val = float(row["DF"]) if pd.notna(row.get("DF")) and float(row["DF"]) > 0 else None

        overrides.append(
            SampleOverride(
                sample_id=sid,
                excluded=is_excl if is_excl else None,
                client_name=client_raw or None,
                sample_type=stype_raw or None,
                matrix=matrix_raw or None,
                prep_group=prep_raw or None,
                mass=mass_val,
                percent_humidity=hum_val,
                final_volume=vol_val,
                dilution_factor=df_val,
                parent_sample_id=parent_raw or None,
            )
        )
    return excluded_ids, overrides


def build_calibration_points_df(batch: Batch, processor: Processor, analyte: str) -> pd.DataFrame:
    """Returns a table of all calibration standards for ``analyte`` including excluded points."""
    model = processor.calibration_models.get(analyte)
    excluded_pts = set(batch.excluded_cal_points.get(analyte, []))
    std_ids = batch.analyte_calibration_standards.get(analyte)

    rows: List[Dict[str, Any]] = []
    for s in batch.samples:
        if s.excluded or analyte not in s.known_concentrations:
            continue
        if std_ids is not None:
            is_match = (
                s.sample_id in std_ids
                or (s.sample_name is not None and s.sample_name in std_ids)
                or (s.data_file is not None and s.data_file in std_ids)
            )
            if not is_match:
                continue
        elif s.sample_type not in (SampleType.STANDARD, SampleType.BLANK):
            continue

        nom = float(s.known_concentrations[analyte])
        ratio = float(s.is_corrected_intensities.get(analyte, 0.0))
        included = s.sample_id not in excluded_pts
        back_calc = (
            float(model.calculate_concentration(ratio))
            if (model is not None and model.fit_successful and included)
            else None
        )
        pct_re = float(((back_calc - nom) / nom) * 100.0) if (back_calc is not None and nom > 0.0) else None
        rows.append(
            {
                "Include": bool(included),
                "Standard ID": str(s.sample_id),
                "Nominal (ug/L)": nom,
                "IS Ratio": ratio,
                "Back-Calc (ug/L)": back_calc,
                "%RE": pct_re,
            }
        )
    return pd.DataFrame(rows)


def build_client_preview_df(
    batch: Batch,
    processor: Processor,
    *,
    instrument_loqs: Optional[Dict[str, float]] = None,
    unit: Optional[str] = None,
    analytes: Optional[List[str]] = None,
    report_mode: Literal["standard", "split_dilution", "multidilution"] = "standard",
    high_analytes: Optional[List[str]] = None,
    low_analytes: Optional[List[str]] = None,
    high_units: str = "mg/L",
    low_units: str = "ug/L",
    exclude_washes: bool = True,
) -> pd.DataFrame:
    """Builds a formatted client preview DataFrame with dynamic `< LoQ` qualification."""
    loq_dict = instrument_loqs or {}
    unknowns = [
        s
        for s in batch.samples
        if not s.excluded
        and s.sample_type == SampleType.UNKNOWN
        and (not exclude_washes or "lavado" not in (s.sample_name or "").lower())
    ]
    if not unknowns:
        return pd.DataFrame()

    def _fmt_cell(s: Any, a: str, target_unit: str) -> str:
        inst_loq = float(loq_dict.get(a, 0.1))
        _, dec = _get_loq_format_and_decimals(inst_loq)
        if s.matrix == SampleMatrix.SOLID:
            s_loq = (inst_loq * (s.final_volume / 1000.0) * s.dilution_factor) / s.dry_mass
            val = s.final_concentrations.get(a, float("nan"))
        else:
            scale = 0.001 if target_unit == "mg/L" else 1.0
            s_loq = inst_loq * s.dilution_factor * scale
            val = s.final_concentrations.get(a, float("nan")) * scale
        if np.isnan(val) or val < s_loq:
            return f"< {s_loq:.{dec}f}"
        return f"{val:.{dec}f}"

    if report_mode == "split_dilution":
        h_list = list(high_analytes or [])
        l_list = list(low_analytes or [])
        high_map = {s.display_name: s for s in unknowns if s.dilution_factor > 1.0}
        low_map = {s.display_name: s for s in unknowns if s.dilution_factor <= 1.0}
        names = list(dict.fromkeys([s.display_name for s in unknowns]))
        out_rows: List[Dict[str, str]] = []
        for name in names:
            row: Dict[str, str] = {"Sample": name}
            sh = high_map.get(name)
            sl = low_map.get(name)
            for a in h_list:
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({high_units})"] = _fmt_cell(sh, a, high_units) if sh is not None else "—"
            for a in l_list:
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({low_units})"] = _fmt_cell(sl, a, low_units) if sl is not None else "—"
            out_rows.append(row)
        return pd.DataFrame(out_rows)

    target_analytes = (
        [a for a in analytes if a in batch.analytes]
        if analytes
        else [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    )
    if report_mode == "multidilution":
        by_name: Dict[str, List[Any]] = {}
        for s in unknowns:
            by_name.setdefault(s.display_name, []).append(s)
        out_rows = []
        for name, group in by_name.items():
            row = {"Sample": name}
            for a in target_analytes:
                m = processor.calibration_models.get(a)
                max_std = m.max_std_conc if (m is not None and m.fit_successful) else None
                best = select_optimal_dilution(group, analyte=a, max_standard_conc=max_std, loq=loq_dict.get(a, 0.1))
                u_str = unit or (
                    "mg/kg"
                    if best.matrix == SampleMatrix.SOLID
                    else ("mg/L" if best.dilution_factor > 10.0 else "ug/L")
                )
                elem = batch.analytes[a].element if a in batch.analytes else a
                row[f"{elem} ({u_str})"] = f"{_fmt_cell(best, a, u_str)} [{best.dilution_factor:g}x]"
            out_rows.append(row)
        return pd.DataFrame(out_rows)

    has_solid = any(s.matrix == SampleMatrix.SOLID for s in unknowns)
    u_str = unit or ("mg/kg" if has_solid else "ug/L")
    out_rows = []
    for s in unknowns:
        row = {"Sample": s.display_name, "Matrix": s.matrix.value, "DF": f"{s.dilution_factor:g}"}
        for a in target_analytes:
            elem = batch.analytes[a].element if a in batch.analytes else a
            row[f"{elem} ({u_str})"] = _fmt_cell(s, a, u_str)
        out_rows.append(row)
    return pd.DataFrame(out_rows)


def suggest_loqs_from_blanks(batch: Batch, processor: Processor) -> Dict[str, float]:
    """Suggests blank-based instrumental LoQs (10 * s_blk / slope) rounded to 3 significant figures."""
    suggested: Dict[str, float] = {}
    for analyte_name in processor.calibration_models:
        _, loq = estimate_instrumental_lod_loq(batch, processor, analyte_name)
        if loq is not None and loq > 0.0:
            suggested[analyte_name] = float(f"{loq:.3g}")
    return suggested


def export_workbook_bytes(batch: Batch, recipe: RunRecipe) -> Tuple[str, bytes]:
    """Dispatches Excel formula report generation according to ``recipe.report_mode``."""
    base = (recipe.batch_name or batch.name or "icptools_report").replace(" ", "_")
    loqs = recipe.instrument_loqs or None
    if recipe.report_mode == "split_dilution":
        payload = export_split_dilution_bytes(
            batch=batch,
            high_analytes=recipe.high_analytes,
            low_analytes=recipe.low_analytes,
            instrument_loqs=loqs,
            high_units=recipe.high_units,
            low_units=recipe.low_units,
            weighting=recipe.default_weighting,
            report_title=recipe.report_title or None,
            exclude_washes=recipe.exclude_washes,
            include_qc_sheet=recipe.include_qc_sheet,
        )
        return f"{base}_split_dilution.xlsx", payload
    if recipe.report_mode == "multidilution":
        payload = export_multidilution_bytes(
            batch=batch,
            instrument_loqs=loqs,
            weighting=recipe.default_weighting,
            report_title=recipe.report_title or None,
            include_qc_sheet=recipe.include_qc_sheet,
        )
        return f"{base}_multidilution.xlsx", payload
    payload = export_excel_formula_bytes(
        batch=batch,
        instrument_loqs=loqs,
        analytes=recipe.analytes or None,
        unit=recipe.unit,
        weighting=recipe.default_weighting,
        report_title=recipe.report_title or None,
        include_qc_sheet=recipe.include_qc_sheet,
    )
    return f"{base}_formula_report.xlsx", payload


def export_html_bytes(
    batch: Batch,
    processor: Processor,
    recipe: RunRecipe,
    *,
    lab_name: str = "ICP-MS / ICP-OES Laboratory",
    offline: bool = False,
) -> Tuple[str, bytes]:
    """Exports the companion interactive HTML report to ``(filename, bytes)``."""
    base = (recipe.batch_name or batch.name or "icptools_report").replace(" ", "_")
    payload = export_html_report_bytes(
        batch=batch,
        processor=processor,
        report_title=recipe.report_title or None,
        lab_name=lab_name,
        instrument_loqs=recipe.instrument_loqs or None,
        unit=recipe.unit,
        analytes=recipe.analytes or None,
        is_limits=recipe.qc_limits.is_recovery,
        notes=recipe.notes or None,
        offline=offline,
    )
    return f"{base}_report.html", payload


def export_script_text(
    recipe: RunRecipe,
    *,
    counts_name: str,
    cal_name: Optional[str],
    prep_name: Optional[str],
    output_name: str,
) -> str:
    """Generates a standalone co-locatable ``process_run.py`` script."""
    return recipe.generate_python_script(
        counts_filename=counts_name,
        cal_filename=cal_name,
        prep_filename=prep_name,
        output_filename=output_name,
    )
