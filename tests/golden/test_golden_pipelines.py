"""Golden numerical and Excel formula regression tests freezing v0.1.0 ICP-MS outputs."""

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
import pandas as pd
import pytest

from icptools import (
    Analyte,
    Batch,
    Processor,
    Sample,
    SampleMatrix,
    SampleType,
    apply_calibration_table,
    export_excel_formula_report,
    export_split_dilution_report,
    get_calibration_summary,
    get_qc_summary,
    parse_agilent_calibration,
    parse_agilent_counts,
)
from icptools.synthetic import generate_synthetic_batch

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_WATER_DIR = REPO_ROOT / "examples" / "environmental_water_study"
ENV_COUNTS_XLSX = ENV_WATER_DIR / "FQ_COUNTS.xlsx"
ENV_CAL_XLSX = ENV_WATER_DIR / "CAL.xlsx"
SNAPSHOTS_PATH = Path(__file__).resolve().parent / "snapshots.json"

EXCEL_ERROR_TOKENS = ("#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:")

HIGH_ANALYTES = ["Na23", "Mg24", "K39", "Ca44"]
LOW_ANALYTES = ["Cr52", "Mn55", "Fe56", "Ni60", "Cu63", "Zn66", "As75", "Cd111", "Pb208"]
ENV_LOQS: Dict[str, float] = {
    "Na23": 0.05,
    "Mg24": 0.05,
    "K39": 0.10,
    "Ca44": 0.10,
    "Cr52": 0.05,
    "Mn55": 0.10,
    "Fe56": 0.50,
    "Ni60": 0.10,
    "Cu63": 0.10,
    "Zn66": 0.50,
    "As75": 0.20,
    "Cd111": 0.01,
    "Pb208": 0.05,
}


def _to_json_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return float(value)
    if isinstance(value, int):
        return int(value)
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        return _to_json_scalar(value.item())
    return value


def _extract_batch_snapshot(batch: Batch, processor: Processor, include_qc: bool = False) -> Dict[str, Any]:
    cal_df = get_calibration_summary(processor)
    calibration: Dict[str, Dict[str, Any]] = {}
    for _, row in cal_df.iterrows():
        calibration[str(row["Analyte"])] = {
            "weighting": str(row["Weighting"]),
            "slope": _to_json_scalar(row["Slope"]),
            "intercept": _to_json_scalar(row["Intercept"]),
            "r_squared": _to_json_scalar(row["R-squared"]),
            "fit_successful": bool(row["Fit Successful"]),
        }

    samples: Dict[str, Dict[str, Any]] = {}
    for s in batch.samples:
        samples[s.sample_id] = {
            "sample_type": s.sample_type.value,
            "matrix": s.matrix.value,
            "is_recovery": {k: _to_json_scalar(v) for k, v in sorted(s.is_recovery.items())},
            "instrument_concentrations": {
                k: _to_json_scalar(v) for k, v in sorted(s.instrument_concentrations.items())
            },
            "final_concentrations": {k: _to_json_scalar(v) for k, v in sorted(s.final_concentrations.items())},
        }

    snapshot: Dict[str, Any] = {
        "calibration": calibration,
        "samples": samples,
    }

    if include_qc:
        qc_df = get_qc_summary(batch)
        qc_rows: List[Dict[str, Any]] = []
        for _, row in qc_df.iterrows():
            qc_rows.append(
                {
                    "sample_id": str(row["Sample ID"]),
                    "qc_type": str(row["QC Type"]),
                    "parameter": str(row["Parameter"]),
                    "found": _to_json_scalar(row["Found"]),
                    "target": _to_json_scalar(row["Target"]),
                    "recovery_or_rpd": _to_json_scalar(row["% Rec / RPD"]),
                    "status": str(row["Status"]),
                }
            )
        snapshot["qc"] = qc_rows

    return snapshot


def _build_environmental_water(weighting: str) -> tuple[Batch, Processor]:
    batch = parse_agilent_counts(ENV_COUNTS_XLSX)
    cal_data = parse_agilent_calibration(ENV_CAL_XLSX)
    apply_calibration_table(batch, cal_data)
    proc = Processor(batch, weighting=weighting)
    proc.process()
    return batch, proc


def _build_synthetic_mixed_matrix() -> tuple[Batch, Processor]:
    batch, _ = generate_synthetic_batch(random_seed=42)
    proc = Processor(batch, weighting="none")
    proc.process()
    return batch, proc


def _build_solid_moisture_and_qc() -> tuple[Batch, Processor]:
    batch = Batch(name="Golden_Solid_QC_Batch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Rh103")
    batch.add_analyte(Analyte("Cu63", "Cu", 63), internal_standard_name="Rh103")

    is_base = 50000.0
    slope_pb, int_pb = 0.05, 0.002
    slope_cu, int_cu = 0.03, 0.004

    for idx, lvl in enumerate([0.0, 5.0, 25.0, 100.0]):
        s = Sample(
            sample_id=f"STD_{int(lvl)}",
            sample_name=f"STD_{int(lvl)}",
            sample_type=SampleType.BLANK if lvl == 0.0 else SampleType.STANDARD,
            level=float(idx + 1),
            known_concentrations={"Pb208": lvl, "Cu63": lvl},
            raw_intensities={
                "Rh103": is_base,
                "Pb208": (slope_pb * lvl + int_pb) * is_base,
                "Cu63": (slope_cu * lvl + int_cu) * is_base,
            },
        )
        batch.add_sample(s)

    # Digestion method blank (0.5 g -> 50 mL, contamination: Pb 0.4 ug/L, Cu 0.8 ug/L)
    mblk = Sample(
        sample_id="MBLK_A",
        sample_name="MBLK_A",
        sample_type=SampleType.METHOD_BLANK,
        prep_group="DIG_A",
        matrix=SampleMatrix.SOLID,
        mass=0.50,
        final_volume=50.0,
        dilution_factor=1.0,
        raw_intensities={
            "Rh103": is_base,
            "Pb208": (slope_pb * 0.4 + int_pb) * is_base,
            "Cu63": (slope_cu * 0.8 + int_cu) * is_base,
        },
    )
    batch.add_sample(mblk)

    # Solid unknown with 20% humidity and 5x dilution (dry mass = 0.40 g)
    # Instrument conc before MBLK: Pb 12.4 ug/L -> blank-corr 12.0 ug/L; Cu 20.8 ug/L -> blank-corr 20.0 ug/L
    soil = Sample(
        sample_id="SOIL_01",
        sample_name="SOIL_01",
        sample_type=SampleType.UNKNOWN,
        prep_group="DIG_A",
        matrix=SampleMatrix.SOLID,
        mass=0.50,
        percent_humidity=20.0,
        final_volume=50.0,
        dilution_factor=5.0,
        raw_intensities={
            "Rh103": is_base * 0.95,
            "Pb208": (slope_pb * 12.4 + int_pb) * (is_base * 0.95),
            "Cu63": (slope_cu * 20.8 + int_cu) * (is_base * 0.95),
        },
    )
    batch.add_sample(soil)

    # Duplicate of SOIL_01 (slight shift for RPD check)
    soil_dup = Sample(
        sample_id="SOIL_01_DUP",
        sample_name="SOIL_01_DUP",
        sample_type=SampleType.DUPLICATE,
        parent_sample_id="SOIL_01",
        prep_group="DIG_A",
        matrix=SampleMatrix.SOLID,
        mass=0.50,
        percent_humidity=20.0,
        final_volume=50.0,
        dilution_factor=5.0,
        raw_intensities={
            "Rh103": is_base * 0.96,
            "Pb208": (slope_pb * 12.8 + int_pb) * (is_base * 0.96),
            "Cu63": (slope_cu * 21.2 + int_cu) * (is_base * 0.96),
        },
    )
    batch.add_sample(soil_dup)

    # Matrix spike on SOIL_01 (+10 ug/L Pb, +15 ug/L Cu)
    spike = Sample(
        sample_id="SOIL_01_MS",
        sample_name="SOIL_01_MS",
        sample_type=SampleType.SPIKE,
        parent_sample_id="SOIL_01",
        prep_group="DIG_A",
        matrix=SampleMatrix.SOLID,
        mass=0.50,
        percent_humidity=20.0,
        final_volume=50.0,
        dilution_factor=5.0,
        spike_concentrations={"Pb208": 10.0, "Cu63": 15.0},
        raw_intensities={
            "Rh103": is_base * 0.94,
            "Pb208": (slope_pb * 22.0 + int_pb) * (is_base * 0.94),
            "Cu63": (slope_cu * 36.1 + int_cu) * (is_base * 0.94),
        },
    )
    batch.add_sample(spike)

    # CCV check standard (expected 25 ug/L)
    ccv = Sample(
        sample_id="CCV_25",
        sample_name="CCV_25",
        sample_type=SampleType.QC,
        matrix=SampleMatrix.LIQUID,
        expected_concentrations={"Pb208": 25.0, "Cu63": 25.0},
        raw_intensities={
            "Rh103": is_base * 1.02,
            "Pb208": (slope_pb * 25.5 + int_pb) * (is_base * 1.02),
            "Cu63": (slope_cu * 24.5 + int_cu) * (is_base * 1.02),
        },
    )
    batch.add_sample(ccv)

    # CRM check standard (expected 50 ug/L)
    crm = Sample(
        sample_id="CRM_NIST_01",
        sample_name="CRM_NIST_01",
        sample_type=SampleType.QC,
        matrix=SampleMatrix.LIQUID,
        expected_concentrations={"Pb208": 50.0, "Cu63": 50.0},
        raw_intensities={
            "Rh103": is_base * 0.98,
            "Pb208": (slope_pb * 48.0 + int_pb) * (is_base * 0.98),
            "Cu63": (slope_cu * 51.0 + int_cu) * (is_base * 0.98),
        },
    )
    batch.add_sample(crm)

    proc = Processor(batch, weighting="none")
    proc.process()
    return batch, proc


def _assert_nested_approx(actual: Any, expected: Any, path: str = "root") -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"Expected dict at {path}"
        assert set(actual.keys()) == set(expected.keys()), f"Key mismatch at {path}"
        for k in expected:
            _assert_nested_approx(actual[k], expected[k], f"{path}.{k}")
    elif isinstance(expected, list):
        assert isinstance(actual, list), f"Expected list at {path}"
        assert len(actual) == len(expected), f"Length mismatch at {path}"
        for idx, (a_item, e_item) in enumerate(zip(actual, expected, strict=True)):
            _assert_nested_approx(a_item, e_item, f"{path}[{idx}]")
    elif isinstance(expected, bool) or expected is None or isinstance(expected, str):
        assert actual == expected, f"Value mismatch at {path}: {actual!r} != {expected!r}"
    elif isinstance(expected, (int, float)):
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), (
            f"Float mismatch at {path}: {actual!r} != {expected!r}"
        )
    else:
        assert actual == expected, f"Mismatch at {path}"


def _assert_no_excel_errors(wb: openpyxl.Workbook, label: str) -> None:
    for ws in wb.worksheets:
        for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            for c_idx, cell_val in enumerate(row, start=1):
                val_str = str(cell_val or "")
                for token in EXCEL_ERROR_TOKENS:
                    assert token not in val_str, f"{label} [{ws.title}!R{r_idx}C{c_idx}] contains {token}: {val_str!r}"


def _evaluate_with_libreoffice(xlsx_path: Path) -> openpyxl.Workbook:
    td = xlsx_path.parent / f"eval_{xlsx_path.stem}"
    td.mkdir(exist_ok=True)
    ods_path = td / f"{xlsx_path.stem}.ods"
    subprocess.run(
        ["libreoffice", "--headless", "--convert-to", "ods", "--outdir", str(td), str(xlsx_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["libreoffice", "--headless", "--convert-to", "xlsx", str(ods_path), "--outdir", str(td)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return openpyxl.load_workbook(td / xlsx_path.name, data_only=True)


def generate_snapshots() -> Dict[str, Any]:
    """Generates golden numerical snapshots from the current v0.1.0 pipeline."""
    b_ols, p_ols = _build_environmental_water("none")
    b_bo, p_bo = _build_environmental_water("blank_offset")
    b_syn, p_syn = _build_synthetic_mixed_matrix()
    b_sol, p_sol = _build_solid_moisture_and_qc()
    return {
        "environmental_water_ols": _extract_batch_snapshot(b_ols, p_ols),
        "environmental_water_blank_offset": _extract_batch_snapshot(b_bo, p_bo),
        "synthetic_mixed_matrix": _extract_batch_snapshot(b_syn, p_syn),
        "solid_moisture_and_qc": _extract_batch_snapshot(b_sol, p_sol, include_qc=True),
    }


@pytest.fixture(scope="module")
def golden_snapshots() -> Dict[str, Any]:
    with open(SNAPSHOTS_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_golden_environmental_water_ols(golden_snapshots: Dict[str, Any]) -> None:
    batch, proc = _build_environmental_water("none")
    actual = _extract_batch_snapshot(batch, proc)
    _assert_nested_approx(actual, golden_snapshots["environmental_water_ols"], "environmental_water_ols")


def test_golden_environmental_water_blank_offset(golden_snapshots: Dict[str, Any]) -> None:
    batch, proc = _build_environmental_water("blank_offset")
    actual = _extract_batch_snapshot(batch, proc)
    _assert_nested_approx(
        actual,
        golden_snapshots["environmental_water_blank_offset"],
        "environmental_water_blank_offset",
    )


def test_golden_synthetic_mixed_matrix(golden_snapshots: Dict[str, Any]) -> None:
    batch, proc = _build_synthetic_mixed_matrix()
    actual = _extract_batch_snapshot(batch, proc)
    _assert_nested_approx(actual, golden_snapshots["synthetic_mixed_matrix"], "synthetic_mixed_matrix")


def test_golden_solid_moisture_and_qc(golden_snapshots: Dict[str, Any]) -> None:
    batch, proc = _build_solid_moisture_and_qc()
    actual = _extract_batch_snapshot(batch, proc, include_qc=True)
    _assert_nested_approx(actual, golden_snapshots["solid_moisture_and_qc"], "solid_moisture_and_qc")


@pytest.mark.slow
def test_golden_excel_formula_parity(tmp_path: Path) -> None:
    """Exports golden Excel workbooks, verifies zero formula errors, and checks LibreOffice numerical parity."""
    b_bo, _ = _build_environmental_water("blank_offset")
    split_xlsx = tmp_path / "env_split_dilution.xlsx"
    export_split_dilution_report(
        batch=b_bo,
        output_path=split_xlsx,
        high_analytes=HIGH_ANALYTES,
        low_analytes=LOW_ANALYTES,
        high_units="mg/L",
        low_units="ug/L",
        weighting="blank_offset",
        instrument_loqs=ENV_LOQS,
        report_title="Golden Environmental Water Study",
        exclude_washes=True,
    )
    wb_split_raw = openpyxl.load_workbook(split_xlsx, data_only=False)
    _assert_no_excel_errors(wb_split_raw, "split_raw")

    b_sol, _ = _build_solid_moisture_and_qc()
    solid_xlsx = tmp_path / "solid_qc.xlsx"
    export_excel_formula_report(
        batch=b_sol,
        output_path=solid_xlsx,
        analytes=["Pb208", "Cu63"],
        instrument_loqs={"Pb208": 0.1, "Cu63": 0.2},
        include_qc_sheet=True,
        report_title="Golden Solid Moisture & QC",
    )
    wb_solid_raw = openpyxl.load_workbook(solid_xlsx, data_only=False)
    _assert_no_excel_errors(wb_solid_raw, "solid_raw")

    if not shutil.which("libreoffice"):
        pytest.skip("libreoffice not available for headless formula evaluation")

    wb_split_eval = _evaluate_with_libreoffice(split_xlsx)
    _assert_no_excel_errors(wb_split_eval, "split_eval")

    # Verify evaluated split-dilution Section 2 Final Conc matches Python (mg/L for high analytes)
    ws_high = wb_split_eval["Analitos Altos"]
    high_headers = {
        ws_high.cell(row=row_i, column=c_i).value: (row_i, c_i)
        for row_i in range(1, 30)
        for c_i in range(1, ws_high.max_column + 1)
    }
    hdr_row = high_headers["Sample ID"][0]
    col_map = {str(ws_high.cell(row=hdr_row, column=c).value): c for c in range(1, ws_high.max_column + 1)}
    matched_high = 0
    for r_i in range(hdr_row + 1, ws_high.max_row + 1):
        sid = ws_high.cell(row=r_i, column=1).value
        if sid is None or str(sid).strip() == "" or "CLIENT" in str(sid).upper():
            break
        sample = b_bo.get_sample(str(sid))
        if sample is None:
            continue
        for analyte in HIGH_ANALYTES:
            col_hdr = f"{analyte} Final Conc (mg/L)"
            if col_hdr in col_map:
                eval_val = float(ws_high.cell(row=r_i, column=col_map[col_hdr]).value)
                py_val = sample.final_concentrations[analyte] / 1000.0
                assert eval_val == pytest.approx(py_val, rel=1e-4, abs=1e-6)
                matched_high += 1
    assert matched_high > 0

    wb_solid_eval = _evaluate_with_libreoffice(solid_xlsx)
    _assert_no_excel_errors(wb_solid_eval, "solid_eval")
    ws_sol = wb_solid_eval.active
    sol_hdr_row = next(
        r_i
        for r_i in range(1, ws_sol.max_row + 1)
        if ws_sol.cell(row=r_i, column=1).value == "Sample ID" and ws_sol.cell(row=r_i, column=2).value == "Type"
    )
    sol_col_map = {str(ws_sol.cell(row=sol_hdr_row, column=c).value): c for c in range(1, ws_sol.max_column + 1)}
    soil_row = next(
        r_i for r_i in range(sol_hdr_row + 1, ws_sol.max_row + 1) if ws_sol.cell(row=r_i, column=1).value == "SOIL_01"
    )
    soil_sample = b_sol.get_sample("SOIL_01")
    assert soil_sample is not None
    for analyte in ("Pb208", "Cu63"):
        eval_val = float(ws_sol.cell(row=soil_row, column=sol_col_map[f"{analyte} Final Conc (mg/kg)"]).value)
        assert eval_val == pytest.approx(soil_sample.final_concentrations[analyte], rel=1e-4)
