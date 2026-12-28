"""Self-contained in-memory ICP-MS / ICP-OES demo datasets (zero filesystem dependency for WASM)."""

import io
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional

import pandas as pd

from ..profiles.recipe import RunRecipe, SampleOverride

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
