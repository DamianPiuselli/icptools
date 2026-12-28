import openpyxl
import pytest

from icptools import (
    Analyte,
    Batch,
    Processor,
    Sample,
    SampleType,
    export_multidilution_report,
    select_optimal_dilution,
)


def test_select_optimal_dilution():
    """Verify auto-ranging logic selects the best dilution factor."""
    # Create 3 dilutions for the same sample: 1x, 10x, 100x
    s1 = Sample("WATER_1X", SampleType.UNKNOWN, sample_name="WATER", dilution_factor=1.0)
    s10 = Sample("WATER_10X", SampleType.UNKNOWN, sample_name="WATER", dilution_factor=10.0)
    s100 = Sample("WATER_100X", SampleType.UNKNOWN, sample_name="WATER", dilution_factor=100.0)

    # Analyte Pb: trace element, in 1x conc is 2.5 ug/L, in 100x drops < LoQ (0.02)
    s1.instrument_concentrations["Pb208"] = 2.5
    s10.instrument_concentrations["Pb208"] = 0.25
    s100.instrument_concentrations["Pb208"] = 0.02

    # Analyte Na: major element, in 1x conc is 500 ug/L (saturates std curve max 100), in 100x conc is 5.0 ug/L
    s1.instrument_concentrations["Na23"] = 500.0
    s10.instrument_concentrations["Na23"] = 50.0
    s100.instrument_concentrations["Na23"] = 5.0

    samples = [s1, s10, s100]

    # For Pb (trace): should pick 1x (DF=1.0) because 2.5 is well within range [0.1, 100]
    best_pb = select_optimal_dilution(samples, analyte="Pb208", max_standard_conc=100.0, loq=0.1)
    assert best_pb.dilution_factor == 1.0

    # For Na (major): 10x is 50.0 (in range [0.1, 100]), 100x is 5.0 (in range [0.1, 100]).
    # 10x is preferred as the lowest in-range dilution for highest precision
    best_na = select_optimal_dilution(samples, analyte="Na23", max_standard_conc=100.0, loq=0.1)
    assert best_na.dilution_factor == 10.0


def test_export_multidilution_report(tmp_path):
    """Verify export of N-dilution report with dynamic unified client sheet."""
    batch = Batch(name="MultiDilBatch")
    batch.add_analyte(Analyte("Na23", "Na", 23))
    batch.add_analyte(Analyte("Pb208", "Pb", 208))
    batch.add_analyte(Analyte("Sc45", "Sc", 45, is_internal_standard=True))
    batch.analyte_to_is["Na23"] = "Sc45"
    batch.analyte_to_is["Pb208"] = "Sc45"

    # Calibration standards
    s0 = Sample(
        "S0",
        SampleType.BLANK,
        raw_intensities={"Na23": 100.0, "Pb208": 50.0, "Sc45": 50000.0},
        known_concentrations={"Na23": 0.0, "Pb208": 0.0},
    )
    s1 = Sample(
        "S1",
        SampleType.STANDARD,
        raw_intensities={"Na23": 5000.0, "Pb208": 5000.0, "Sc45": 50000.0},
        known_concentrations={"Na23": 100.0, "Pb208": 100.0},
    )
    batch.add_sample(s0)
    batch.add_sample(s1)

    # 3 dilution levels: 1x, 10x, 100x
    for df in [1.0, 10.0, 100.0]:
        s = Sample(
            f"RIVER_{int(df)}X",
            SampleType.UNKNOWN,
            sample_name="RIVER_A",
            dilution_factor=df,
            raw_intensities={"Na23": 2500.0, "Pb208": 2500.0, "Sc45": 50000.0},
        )
        batch.add_sample(s)

    proc = Processor(batch)
    proc.process()

    out_xlsx = tmp_path / "multidilution_report.xlsx"
    export_multidilution_report(
        batch=batch,
        output_path=out_xlsx,
        instrument_loqs={"Na23": 0.5, "Pb208": 0.1},
    )

    assert out_xlsx.exists()
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    assert "Reporte Unificado" in wb.sheetnames
    assert "DF_1x" in wb.sheetnames
    assert "DF_10x" in wb.sheetnames
    assert "DF_100x" in wb.sheetnames

    ws_unif = wb["Reporte Unificado"]
    assert ws_unif.cell(row=4, column=1).value == "Sample ID"
    # Row 5 is RIVER_A
    assert ws_unif.cell(row=5, column=1).value == "RIVER_A"
    formula_na = str(ws_unif.cell(row=5, column=2).value)
    assert formula_na.startswith("='DF_")


def test_multidilution_unit_consistency_and_libreoffice_parity(tmp_path):
    """Verify uniform default units, solid mg/kg default, and mixed-unit Section 2 normalization."""
    from icptools import SampleMatrix
    from tests.lo_helper import evaluate_workbook_with_libreoffice

    # 1. Liquid 1x + 100x with no explicit units -> both sheets default to ug/L (no 1000x mismatch!)
    b_liq = Batch(name="LiqMD")
    b_liq.add_analyte(Analyte("Na23", "Na", 23))
    b_liq.add_analyte(Analyte("Pb208", "Pb", 208))
    b_liq.add_analyte(Analyte("Sc45", "Sc", 45, is_internal_standard=True))
    b_liq.analyte_to_is = {"Na23": "Sc45", "Pb208": "Sc45"}
    b_liq.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            raw_intensities={"Na23": 0.0, "Pb208": 0.0, "Sc45": 50000.0},
            known_concentrations={"Na23": 0.0, "Pb208": 0.0},
        )
    )
    b_liq.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            raw_intensities={"Na23": 5000.0, "Pb208": 5000.0, "Sc45": 50000.0},
            known_concentrations={"Na23": 100.0, "Pb208": 100.0},
        )
    )
    # Na: 1x saturates (500 ug/L > 100), 100x is 5 ug/L (in range -> final = 500 ug/L)
    # Pb: 1x is 20 ug/L (in range -> final = 20 ug/L), 100x is 0.2 ug/L
    b_liq.add_sample(
        Sample(
            "W_1X",
            SampleType.UNKNOWN,
            sample_name="W1",
            dilution_factor=1.0,
            raw_intensities={"Na23": 25000.0, "Pb208": 1000.0, "Sc45": 50000.0},
        )
    )
    b_liq.add_sample(
        Sample(
            "W_100X",
            SampleType.UNKNOWN,
            sample_name="W1",
            dilution_factor=100.0,
            raw_intensities={"Na23": 250.0, "Pb208": 10.0, "Sc45": 50000.0},
        )
    )
    # Add a second sample where Na picks 1x (50 ug/L) to test mixed-unit explicit override
    b_liq.add_sample(
        Sample(
            "W2_1X",
            SampleType.UNKNOWN,
            sample_name="W2",
            dilution_factor=1.0,
            raw_intensities={"Na23": 2500.0, "Pb208": 500.0, "Sc45": 50000.0},
        )
    )
    b_liq.add_sample(
        Sample(
            "W2_100X",
            SampleType.UNKNOWN,
            sample_name="W2",
            dilution_factor=100.0,
            raw_intensities={"Na23": 25.0, "Pb208": 5.0, "Sc45": 50000.0},
        )
    )
    # Add DUPLICATE sample (must not create blank link row)
    b_liq.add_sample(
        Sample(
            "W1_DUP",
            SampleType.DUPLICATE,
            sample_name="W1_DUP",
            parent_sample_id="W_1X",
            dilution_factor=1.0,
            raw_intensities={"Na23": 25000.0, "Pb208": 1000.0, "Sc45": 50000.0},
        )
    )
    Processor(b_liq).process()

    out_liq = tmp_path / "md_liq_uniform.xlsx"
    export_multidilution_report(b_liq, out_liq, instrument_loqs={"Na23": 1.0, "Pb208": 0.5})
    wb_liq = openpyxl.load_workbook(out_liq, data_only=False)
    ws_u = wb_liq["Reporte Unificado"]
    assert ws_u.cell(4, 2).value == "Na (ug/L)"
    assert ws_u.cell(4, 3).value == "Pb (ug/L)"
    # Only W1 and W2 (no W1_DUP blank row)
    assert [ws_u.cell(r, 1).value for r in range(5, ws_u.max_row + 1)] == ["W1", "W2"]

    wb_eval = evaluate_workbook_with_libreoffice(out_liq)
    ws_ue = wb_eval["Reporte Unificado"]
    assert ws_ue.cell(5, 2).value == pytest.approx(500.0)
    assert ws_ue.cell(5, 3).value == pytest.approx(20.0)
    assert ws_ue.cell(6, 2).value == pytest.approx(50.0)

    # 2. Explicit mixed per-DF units (1x -> ug/L, 100x -> mg/L): Na normalizes safely via Section 2 formula
    out_mix = tmp_path / "md_liq_mixed.xlsx"
    export_multidilution_report(
        b_liq,
        out_mix,
        instrument_loqs={"Na23": 1.0, "Pb208": 0.5},
        units={"1": "ug/L", "100": "mg/L"},
        unit="ug/L",
    )
    wb_mix_eval = evaluate_workbook_with_libreoffice(out_mix)
    ws_me = wb_mix_eval["Reporte Unificado"]
    assert ws_me.cell(4, 2).value == "Na (ug/L)"
    assert ws_me.cell(5, 2).value == pytest.approx(500.0)
    assert ws_me.cell(6, 2).value == pytest.approx(50.0)
    for ws in wb_mix_eval.worksheets:
        for row in ws.iter_rows(values_only=True):
            for cell in row:
                txt = str(cell or "")
                assert not any(tok in txt for tok in ("#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:"))

    # 3. Solid matrix with DF=20x defaults to mg/kg (not mg/L!)
    b_sol = Batch(name="SolMD")
    b_sol.add_analyte(Analyte("Pb208", "Pb", 208))
    b_sol.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    b_sol.analyte_to_is = {"Pb208": "Rh103"}
    b_sol.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            raw_intensities={"Pb208": 0.0, "Rh103": 50000.0},
            known_concentrations={"Pb208": 0.0},
        )
    )
    b_sol.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            raw_intensities={"Pb208": 5000.0, "Rh103": 50000.0},
            known_concentrations={"Pb208": 100.0},
        )
    )
    b_sol.add_sample(
        Sample(
            "SOIL_20X",
            SampleType.UNKNOWN,
            sample_name="SOIL_A",
            matrix=SampleMatrix.SOLID,
            mass=0.5,
            final_volume=50.0,
            dilution_factor=20.0,
            raw_intensities={"Pb208": 2500.0, "Rh103": 50000.0},
        )
    )
    Processor(b_sol).process()
    out_sol = tmp_path / "md_solid.xlsx"
    export_multidilution_report(b_sol, out_sol)
    wb_sol = openpyxl.load_workbook(out_sol, data_only=False)
    assert wb_sol["Reporte Unificado"].cell(4, 2).value == "Pb (mg/kg)"
