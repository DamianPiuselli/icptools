"""Tests for non-destructive exclusions, client display names, and structured ICP-MS diagnostics."""

import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest

from icptools import (
    Analyte,
    Batch,
    Processor,
    Sample,
    SampleMatrix,
    SampleType,
    diagnostics_to_dataframe,
    export_excel_formula_report,
    run_diagnostics,
)

EXCEL_ERROR_TOKENS = ("#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:")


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


def _build_multi_analyte_batch() -> Batch:
    batch = Batch(name="ExclusionsBatch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Cr52", "Cr", 52), internal_standard_name="Rh103")
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Rh103")

    is_cps = 50000.0
    levels = [0.0, 5.0, 20.0, 50.0, 100.0]
    for idx, conc in enumerate(levels):
        # Cr52 has a bad middle standard (20.0) and saturated top standard (100.0)
        cr_ratio = 0.05 * conc + 0.002
        if conc == 20.0:
            cr_ratio = 2.500  # wild flyer
        elif conc == 100.0:
            cr_ratio = 3.200  # saturation roll-off
        pb_ratio = 0.04 * conc + 0.001
        batch.add_sample(
            Sample(
                sample_id=f"S{idx}",
                sample_name=f"S{idx}",
                sample_type=SampleType.BLANK if conc == 0.0 else SampleType.STANDARD,
                level=float(idx + 1),
                known_concentrations={"Cr52": conc, "Pb208": conc},
                raw_intensities={
                    "Rh103": is_cps,
                    "Cr52": cr_ratio * is_cps,
                    "Pb208": pb_ratio * is_cps,
                },
            )
        )

    batch.add_sample(
        Sample(
            sample_id="LAB_001",
            sample_name="LAB_001",
            sample_type=SampleType.UNKNOWN,
            matrix=SampleMatrix.LIQUID,
            raw_intensities={"Rh103": is_cps, "Cr52": 1.002 * is_cps, "Pb208": 0.801 * is_cps},
        )
    )
    batch.add_sample(
        Sample(
            sample_id="WASH_01",
            sample_name="WASH_01",
            sample_type=SampleType.UNKNOWN,
            matrix=SampleMatrix.LIQUID,
            raw_intensities={"Rh103": is_cps * 0.40, "Cr52": 0.01 * is_cps, "Pb208": 0.01 * is_cps},
        )
    )
    return batch


def test_sample_exclusions_and_client_name() -> None:
    batch = _build_multi_analyte_batch()
    batch.set_client_name("LAB_001", "CLIENT_RIVER_A")
    assert batch.get_sample("CLIENT_RIVER_A") is batch.get_sample("LAB_001")
    assert batch.get_sample("LAB_001").display_name == "CLIENT_RIVER_A"

    batch.exclude_sample("WASH_01", reason="Rinse blank")
    assert batch.get_sample("WASH_01").excluded is True
    assert batch.get_sample("WASH_01").exclusion_reason == "Rinse blank"

    with pytest.raises(KeyError):
        batch.exclude_sample("DOES_NOT_EXIST")

    batch.include_sample("WASH_01")
    assert batch.get_sample("WASH_01").excluded is False

    batch.exclude_sample("WASH_01")
    batch.exclude_calibration_point("Cr52", "S2")
    batch.reset_exclusions()
    assert batch.get_sample("WASH_01").excluded is False
    assert batch.excluded_cal_points == {}


@pytest.mark.slow
@pytest.mark.parametrize("weighting", ["none", "blank_offset", "1/x"])
def test_per_analyte_cal_exclusion_excel_parity(tmp_path: Path, weighting: str) -> None:
    batch = _build_multi_analyte_batch()
    batch.set_client_name("LAB_001", "CLIENT_RIVER_A")
    batch.exclude_sample("WASH_01", reason="Carryover wash")
    batch.exclude_calibration_point("Cr52", "S2")  # middle gap
    batch.exclude_calibration_point("Cr52", "S4")  # top saturated

    proc = Processor(batch, weighting=weighting)
    proc.process()

    assert proc.calibration_models["Cr52"].n_points == 3
    assert proc.calibration_models["Pb208"].n_points == 5
    assert proc.calibration_models["Cr52"].r_squared == pytest.approx(1.0, abs=1e-10)

    out_xlsx = tmp_path / f"excl_{weighting.replace('/', '_')}.xlsx"
    export_excel_formula_report(
        batch=batch,
        output_path=out_xlsx,
        weighting=weighting,
        instrument_loqs={"Cr52": 0.1, "Pb208": 0.1},
    )

    wb_raw = openpyxl.load_workbook(out_xlsx, data_only=False)
    ws_raw = wb_raw.active
    # Excluded WASH_01 must not appear in Section 2 or Section 3
    all_ids = [ws_raw.cell(row=r, column=1).value for r in range(1, ws_raw.max_row + 1)]
    assert "WASH_01" not in all_ids
    assert "CLIENT_RIVER_A" in all_ids

    if not shutil.which("libreoffice"):
        pytest.skip("libreoffice not available for headless formula evaluation")

    wb_eval = _evaluate_with_libreoffice(out_xlsx)
    ws = wb_eval.active
    for r_i, row in enumerate(ws.iter_rows(values_only=True), start=1):
        for c_i, val in enumerate(row, start=1):
            txt = str(val or "")
            for tok in EXCEL_ERROR_TOKENS:
                assert tok not in txt, f"[R{r_i}C{c_i}] error {tok}: {txt!r}"

    cal_hdr = {str(ws.cell(row=5, column=c).value): c for c in range(1, ws.max_column + 1)}
    r_slope = next(r for r in range(6, 25) if ws.cell(row=r, column=1).value == "Slope (m)")
    r_int = r_slope + 1
    r_rsq = r_slope + 2
    for a in ("Cr52", "Pb208"):
        m = proc.calibration_models[a]
        rc = cal_hdr[f"{a} Ratio ({a}/Rh103)"]
        assert float(ws.cell(row=r_slope, column=rc).value) == pytest.approx(m.slope, rel=1e-5, abs=1e-8)
        assert float(ws.cell(row=r_int, column=rc).value) == pytest.approx(m.intercept, rel=1e-5, abs=1e-8)
        assert float(ws.cell(row=r_rsq, column=rc).value) == pytest.approx(m.r_squared, rel=1e-4, abs=1e-6)


def test_diagnostics_all_alert_codes() -> None:
    batch = Batch(name="DiagBatch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Cr52", "Cr", 52), internal_standard_name="Rh103")
    batch.add_analyte(Analyte("Ag107", "Ag", 107), internal_standard_name="Rh103")  # single std -> fit fail

    is_cps = 50000.0
    batch.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            known_concentrations={"Cr52": 0.0, "Ag107": 0.0},
            raw_intensities={"Rh103": is_cps, "Cr52": 100.0, "Ag107": 100.0},
        )
    )
    batch.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            known_concentrations={"Cr52": 10.0},
            raw_intensities={"Rh103": is_cps, "Cr52": 50000.0},
        )
    )
    batch.add_sample(
        Sample(
            "S2",
            SampleType.STANDARD,
            known_concentrations={"Cr52": 100.0},
            raw_intensities={"Rh103": is_cps, "Cr52": 120000.0},  # poor linearity + high %RE
        )
    )
    batch.add_sample(
        Sample(
            "MBLK_1",
            SampleType.METHOD_BLANK,
            prep_group="B1",
            raw_intensities={"Rh103": is_cps, "Cr52": 20000.0},  # contaminated blank
        )
    )
    batch.add_sample(
        Sample(
            "UNK_BAD",
            SampleType.UNKNOWN,
            prep_group="B1",
            raw_intensities={"Rh103": is_cps * 0.40, "Cr52": 500000.0},  # critical ISTD + over-range
            raw_rsds={"Cr52": 18.5},  # high RSD
        )
    )
    batch.add_sample(
        Sample(
            "ORPHAN_DUP",
            SampleType.DUPLICATE,
            raw_intensities={"Rh103": is_cps * 0.80, "Cr52": 10000.0},
        )
    )
    batch.add_sample(
        Sample(
            "EXCL_SAMPLE",
            SampleType.UNKNOWN,
            excluded=True,
            raw_intensities={"Rh103": is_cps * 0.10, "Cr52": 999999.0},
            raw_rsds={"Cr52": 99.0},
        )
    )

    proc = Processor(batch)
    proc.process()

    alerts = run_diagnostics(batch, proc, instrument_loqs={"Cr52": 1.0})
    codes = {a.code for a in alerts}
    assert "ISTD_RECOVERY_OUT_OF_RANGE" in codes
    assert "HIGH_CPS_RSD" in codes
    assert "CAL_FIT_FAILED" in codes
    assert "CAL_LOW_R2" in codes
    assert "CAL_HIGH_PCT_RE" in codes
    assert "SAMPLE_OVER_RANGE" in codes
    assert "HIGH_METHOD_BLANK" in codes
    assert "UNPAIRED_DUPLICATE" in codes
    assert all(a.sample_id != "EXCL_SAMPLE" for a in alerts)

    df = diagnostics_to_dataframe(alerts)
    assert list(df.columns) == ["Severity", "Category", "Code", "Sample ID", "Analyte", "Value", "Threshold", "Message"]
    assert len(df) == len(alerts)

    empty_df = diagnostics_to_dataframe([])
    assert empty_df.empty
    assert list(empty_df.columns) == list(df.columns)
