"""Tests for weighted calibration (1/x, 1/x^2, blank_offset), diagnostics, and LibreOffice Excel parity."""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import openpyxl
import pytest

from icptools import (
    Analyte,
    Batch,
    CalibrationModel,
    Processor,
    Sample,
    SampleMatrix,
    SampleType,
    estimate_instrumental_lod_loq,
    export_excel_formula_report,
    get_calibration_summary,
)

EXCEL_ERROR_TOKENS = ("#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:")


def _build_heteroscedastic_batch() -> Batch:
    batch = Batch(name="WeightedCalBatch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Cr52", "Cr", 52), internal_standard_name="Rh103")
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Rh103")
    batch.add_analyte(Analyte("Cu63", "Cu", 63), internal_standard_name="Rh103")

    is_cps = 50000.0
    # True response: y = 0.02 * x + 0.005, with heteroscedastic error increasing strongly at high x
    levels = [
        (0.0, 0.0050),
        (0.5, 0.0151),
        (5.0, 0.1055),
        (50.0, 1.0150),
        (500.0, 10.6500),  # +6.4% high-end leverage point
    ]
    for idx, (conc, ratio) in enumerate(levels):
        s = Sample(
            sample_id=f"S{idx}",
            sample_name=f"S{idx}",
            sample_type=SampleType.BLANK if conc == 0.0 else SampleType.STANDARD,
            level=float(idx + 1),
            known_concentrations={"Cr52": conc, "Pb208": conc, "Cu63": conc},
            raw_intensities={
                "Rh103": is_cps,
                "Cr52": ratio * is_cps,
                "Pb208": ratio * is_cps,
                "Cu63": ratio * is_cps,
            },
        )
        batch.add_sample(s)

    unk = Sample(
        sample_id="UNK_LOW",
        sample_name="UNK_LOW",
        sample_type=SampleType.UNKNOWN,
        matrix=SampleMatrix.LIQUID,
        dilution_factor=2.0,
        raw_intensities={
            "Rh103": is_cps,
            "Cr52": 0.025 * is_cps,
            "Pb208": 0.025 * is_cps,
            "Cu63": 0.025 * is_cps,
        },
    )
    batch.add_sample(unk)
    return batch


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


def _assert_no_excel_errors(wb: openpyxl.Workbook) -> None:
    for ws in wb.worksheets:
        for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            for c_idx, val in enumerate(row, start=1):
                txt = str(val or "")
                for tok in EXCEL_ERROR_TOKENS:
                    assert tok not in txt, f"[{ws.title}!R{r_idx}C{c_idx}] error token {tok}: {txt!r}"


def test_invalid_weighting_raises() -> None:
    batch = Batch(name="InvalidWt")
    with pytest.raises(ValueError, match="Invalid weighting"):
        CalibrationModel("Cr52", batch, weighting="1/x^3")


@pytest.mark.parametrize("weighting", ["none", "blank_offset", "1/x", "1/x^2"])
def test_weighted_calibration_exact_wls_and_diagnostics(weighting: str) -> None:
    batch = _build_heteroscedastic_batch()
    proc = Processor(batch, weighting=weighting)
    proc.process()

    model = proc.calibration_models["Cr52"]
    assert model.fit_successful is True
    assert model.n_points == 5
    assert model.min_std_conc == pytest.approx(0.5)
    assert model.max_std_conc == pytest.approx(500.0)
    assert model.bec == pytest.approx(model.intercept / model.slope, rel=1e-12)
    assert model.pct_re["S0"] is None
    assert model.pct_re["S1"] is not None

    # Verify independent closed-form WLS for 1/x and 1/x^2
    if weighting in ("1/x", "1/x^2"):
        x = np.array([0.0, 0.5, 5.0, 50.0, 500.0])
        y = np.array([0.0050, 0.0151, 0.1055, 1.0150, 10.6500])
        x_eff = np.maximum(x, 0.5)
        w = 1.0 / x_eff if weighting == "1/x" else 1.0 / (x_eff**2)
        sw, swx, swy = np.sum(w), np.sum(w * x), np.sum(w * y)
        swxx, swxy = np.sum(w * x * x), np.sum(w * x * y)
        exp_m = (sw * swxy - swx * swy) / (sw * swxx - swx * swx)
        exp_b = (swy - exp_m * swx) / sw
        assert model.slope == pytest.approx(exp_m, rel=1e-12, abs=1e-12)
        assert model.intercept == pytest.approx(exp_b, rel=1e-12, abs=1e-12)
        assert model.weights == pytest.approx(list(w), rel=1e-12, abs=1e-12)

    # Check expanded summary columns
    cal_df = get_calibration_summary(proc)
    assert {"N Points", "Max Std (ug/L)", "BEC (ug/L)", "Max |%RE|"} <= set(cal_df.columns)


def test_weighting_improves_low_end_accuracy() -> None:
    b_ols = _build_heteroscedastic_batch()
    b_1x = _build_heteroscedastic_batch()
    b_1x2 = _build_heteroscedastic_batch()

    p_ols = Processor(b_ols, weighting="none")
    p_1x = Processor(b_1x, weighting="1/x")
    p_1x2 = Processor(b_1x2, weighting="1/x^2")
    p_ols.process()
    p_1x.process()
    p_1x2.process()

    re_ols = abs(p_ols.calibration_models["Cr52"].pct_re["S1"] or 0.0)
    re_1x = abs(p_1x.calibration_models["Cr52"].pct_re["S1"] or 0.0)
    re_1x2 = abs(p_1x2.calibration_models["Cr52"].pct_re["S1"] or 0.0)
    assert re_1x < re_ols
    assert re_1x2 < re_1x


def test_estimate_instrumental_lod_loq() -> None:
    batch = Batch(name="BlankLodBatch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Rh103")

    is_cps = 50000.0
    blank_ratios = [0.0020, 0.0022, 0.0018]
    for i, r in enumerate(blank_ratios):
        batch.add_sample(
            Sample(
                f"BLK_{i}",
                SampleType.BLANK,
                known_concentrations={"Pb208": 0.0},
                raw_intensities={"Rh103": is_cps, "Pb208": r * is_cps},
            )
        )
    batch.add_sample(
        Sample(
            "STD_10",
            SampleType.STANDARD,
            known_concentrations={"Pb208": 10.0},
            raw_intensities={"Rh103": is_cps, "Pb208": 0.502 * is_cps},
        )
    )

    proc = Processor(batch, weighting="none")
    proc.process()

    lod, loq = estimate_instrumental_lod_loq(batch, proc, "Pb208")
    assert lod is not None and loq is not None
    sigma = float(np.std(blank_ratios, ddof=1))
    slope = proc.calibration_models["Pb208"].slope
    assert lod == pytest.approx(3.0 * sigma / slope, rel=1e-12)
    assert loq == pytest.approx(10.0 * sigma / slope, rel=1e-12)

    # Single blank returns (None, None)
    batch_one = _build_heteroscedastic_batch()
    proc_one = Processor(batch_one)
    proc_one.process()
    assert estimate_instrumental_lod_loq(batch_one, proc_one, "Cr52") == (None, None)


@pytest.mark.slow
@pytest.mark.parametrize(
    "mode,per_analyte",
    [
        ("1/x", None),
        ("1/x^2", None),
        ("none", {"Cr52": "1/x", "Pb208": "1/x^2", "Cu63": "none"}),
    ],
)
def test_excel_wls_formula_libreoffice_parity(tmp_path: Path, mode: str, per_analyte: dict | None) -> None:
    if not shutil.which("libreoffice"):
        pytest.skip("libreoffice not available for headless formula evaluation")

    batch = _build_heteroscedastic_batch()
    if per_analyte:
        batch.analyte_weightings = dict(per_analyte)

    proc = Processor(batch, weighting=mode)
    proc.process()

    out_xlsx = tmp_path / f"wls_{mode.replace('/', '_').replace('^', '')}_{'mixed' if per_analyte else 'all'}.xlsx"
    export_excel_formula_report(
        batch=batch,
        output_path=out_xlsx,
        weighting=mode,
        instrument_loqs={"Cr52": 0.1, "Pb208": 0.1, "Cu63": 0.1},
    )

    wb_eval = _evaluate_with_libreoffice(out_xlsx)
    _assert_no_excel_errors(wb_eval)
    ws = wb_eval.active

    # Locate Section 1 header row (row 5) and parameter rows
    cal_hdr = {str(ws.cell(row=5, column=c).value): c for c in range(1, ws.max_column + 1)}
    r_slope = next(r for r in range(6, 25) if ws.cell(row=r, column=1).value == "Slope (m)")
    r_int = r_slope + 1
    r_rsq = r_slope + 2

    # Locate Section 2 header row and UNK_LOW row
    s2_hdr_row = next(
        r
        for r in range(1, ws.max_row + 1)
        if ws.cell(row=r, column=1).value == "Sample ID" and ws.cell(row=r, column=2).value == "Type"
    )
    s2_hdr = {str(ws.cell(row=s2_hdr_row, column=c).value): c for c in range(1, ws.max_column + 1)}
    unk_row = next(r for r in range(s2_hdr_row + 1, ws.max_row + 1) if ws.cell(row=r, column=1).value == "UNK_LOW")
    unk = batch.get_sample("UNK_LOW")
    assert unk is not None

    for a in ("Cr52", "Pb208", "Cu63"):
        model = proc.calibration_models[a]
        ratio_col = cal_hdr[f"{a} Ratio ({a}/Rh103)"]
        assert float(ws.cell(row=r_slope, column=ratio_col).value) == pytest.approx(model.slope, rel=1e-5, abs=1e-8)
        assert float(ws.cell(row=r_int, column=ratio_col).value) == pytest.approx(model.intercept, rel=1e-5, abs=1e-8)
        assert float(ws.cell(row=r_rsq, column=ratio_col).value) == pytest.approx(model.r_squared, rel=1e-4, abs=1e-6)

        eval_instr = float(ws.cell(row=unk_row, column=s2_hdr[f"{a} Instr Conc (ug/L)"]).value)
        eval_final = float(ws.cell(row=unk_row, column=s2_hdr[f"{a} Final Conc (ug/L)"]).value)
        assert eval_instr == pytest.approx(unk.instrument_concentrations[a], rel=1e-4, abs=1e-6)
        assert eval_final == pytest.approx(unk.final_concentrations[a], rel=1e-4, abs=1e-6)
