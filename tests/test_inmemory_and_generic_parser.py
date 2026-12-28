"""Tests for in-memory bytes I/O, generic multi-vendor parsing, and multi-dilution QA/QC sheet completeness."""

import io
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from icptools import (
    Analyte,
    Batch,
    Processor,
    Sample,
    SampleType,
    apply_calibration_table,
    apply_sample_prep,
    detect_delimiter,
    detect_header_row,
    export_excel_formula_bytes,
    export_multidilution_bytes,
    export_multidilution_report,
    export_split_dilution_bytes,
    infer_generic_column_mapping,
    list_excel_sheets,
    parse_agilent_calibration,
    parse_agilent_counts,
    parse_generic_counts,
    parse_sample_prep,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_COUNTS = REPO_ROOT / "examples" / "environmental_water_study" / "FQ_COUNTS.xlsx"
ENV_CAL = REPO_ROOT / "examples" / "environmental_water_study" / "CAL.xlsx"


def test_agilent_bytes_matches_path_parsing() -> None:
    b_path = parse_agilent_counts(ENV_COUNTS)
    b_bytes = parse_agilent_counts(ENV_COUNTS.read_bytes())

    assert list(b_bytes.analytes.keys()) == list(b_path.analytes.keys())
    assert b_bytes.analyte_to_is == b_path.analyte_to_is
    assert len(b_bytes.samples) == len(b_path.samples)
    for sp, sb in zip(b_path.samples, b_bytes.samples, strict=True):
        assert sb.sample_id == sp.sample_id
        assert sb.sample_type == sp.sample_type
        assert sb.dilution_factor == sp.dilution_factor
        assert sb.raw_intensities == sp.raw_intensities

    c_path = parse_agilent_calibration(ENV_CAL)
    c_bytes = parse_agilent_calibration(ENV_CAL.read_bytes())
    assert c_bytes == c_path

    # Ensure nonexistent path still raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        parse_agilent_counts(REPO_ROOT / "does_not_exist.xlsx")


def test_sample_prep_bytes_csv_and_excel() -> None:
    csv_bytes = ("Muestra,Masa (g),Volumen (mL),% Humedad,Lote\nS1,0.5123,50,15.0,L1\nMBLK,0.5000,50,0.0,L1\n").encode(
        "utf-8"
    )
    df_csv = parse_sample_prep(csv_bytes, filename="prep.csv")
    assert len(df_csv) == 2
    assert df_csv["mass"].iloc[0] == pytest.approx(0.5123)

    # Excel payload without filename hint relies on ZIP magic sniffing
    xl_buf = io.BytesIO()
    pd.DataFrame({"Sample ID": ["S1"], "Mass (g)": [0.4980], "Volume (mL)": [25.0]}).to_excel(xl_buf, index=False)
    batch = Batch(name="PrepBytes")
    batch.add_sample(Sample("S1", SampleType.UNKNOWN))
    apply_sample_prep(batch, xl_buf.getvalue())
    assert batch.get_sample("S1").mass == pytest.approx(0.4980)
    assert batch.get_sample("S1").final_volume == pytest.approx(25.0)


def test_generic_helpers_and_icp_oes_wavelength_csv() -> None:
    # Semicolon European CSV with 2 preamble rows
    raw_csv = (
        "Instrument: Generic ICP-OES\n"
        "Date: 2026-12-23\n"
        "Sample Name;Type;Dilution;Fe 238.204;Ca 317.933 nm;Y 371.029 (ISTD)\n"
        "BLK_0;Blank;1;120,5;340,2;50000,0\n"
        "STD_10;Standard;1;10250,0;25400,5;49800,0\n"
        "RIVER_1;Sample;5;5120,4;12800,1;50100,0\n"
    ).encode("utf-8")

    assert list_excel_sheets(raw_csv, filename="oes.csv") == []
    assert detect_delimiter(raw_csv) == ";"
    hdr_row = detect_header_row(raw_csv, filename="oes.csv", delimiter=";")
    assert hdr_row == 2

    batch = parse_generic_counts(raw_csv, filename="oes.csv", header_row=hdr_row, delimiter=";", decimal=",")
    assert "Fe_238.204" in batch.analytes
    assert "Ca_317.933" in batch.analytes
    assert "Y_371.029" in batch.analytes
    assert batch.analytes["Y_371.029"].is_internal_standard is True
    assert batch.analyte_to_is["Fe_238.204"] == "Y_371.029"
    assert batch.get_sample("BLK_0").sample_type == SampleType.BLANK
    assert batch.get_sample("STD_10").sample_type == SampleType.STANDARD
    assert batch.get_sample("RIVER_1").dilution_factor == pytest.approx(5.0)
    assert batch.get_sample("RIVER_1").raw_intensities["Fe_238.204"] == pytest.approx(5120.4)


def test_list_excel_sheets_and_generic_isotope_table() -> None:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"Note": ["meta"]}).to_excel(writer, sheet_name="Info", index=False)
        pd.DataFrame(
            {
                "Sample": ["BLK", "STD1", "CCV1", "UNK1"],
                "Type": ["CalBlk", "CalStd", "CCV", "Sample"],
                "52 Cr [He]": [100.0, 5000.0, 2550.0, 1200.0],
                "45 Sc (ISTD) [He]": [50000.0, 50000.0, 49500.0, 49000.0],
            }
        ).to_excel(writer, sheet_name="Data", index=False)
    payload = buf.getvalue()
    assert list_excel_sheets(payload) == ["Info", "Data"]

    batch = parse_generic_counts(payload, filename="multi.xlsx", sheet_name="Data")
    assert "Cr52" in batch.analytes
    assert "Sc45" in batch.analytes
    assert batch.get_sample("CCV1").sample_type == SampleType.QC
    assert batch.analyte_to_is["Cr52"] == "Sc45"


def test_inmemory_excel_bytes_and_multidilution_qc_sheet(tmp_path: Path) -> None:
    # Build small processed batch with QC and two dilutions
    batch = Batch(name="BytesExportBatch")
    batch.add_analyte(Analyte("Sc45", "Sc", 45, is_internal_standard=True))
    batch.add_analyte(Analyte("Na23", "Na", 23), internal_standard_name="Sc45")
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Sc45")

    batch.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            known_concentrations={"Na23": 0.0, "Pb208": 0.0},
            raw_intensities={"Sc45": 50000.0, "Na23": 100.0, "Pb208": 50.0},
        )
    )
    batch.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            known_concentrations={"Na23": 100.0, "Pb208": 100.0},
            raw_intensities={"Sc45": 50000.0, "Na23": 5100.0, "Pb208": 5050.0},
        )
    )
    batch.add_sample(
        Sample(
            "CCV_50",
            SampleType.QC,
            expected_concentrations={"Na23": 50.0, "Pb208": 50.0},
            raw_intensities={"Sc45": 50000.0, "Na23": 2600.0, "Pb208": 2550.0},
        )
    )
    batch.add_sample(
        Sample(
            "RIVER_1X",
            SampleType.UNKNOWN,
            sample_name="RIVER_A",
            dilution_factor=1.0,
            raw_intensities={"Sc45": 50000.0, "Na23": 20000.0, "Pb208": 500.0},
        )
    )
    batch.add_sample(
        Sample(
            "RIVER_100X",
            SampleType.UNKNOWN,
            sample_name="RIVER_A",
            dilution_factor=100.0,
            raw_intensities={"Sc45": 50000.0, "Na23": 2500.0, "Pb208": 55.0},
        )
    )

    Processor(batch).process()

    # 1. Single-sheet formula report bytes
    raw_single = export_excel_formula_bytes(batch, include_qc_sheet=True)
    wb_single = openpyxl.load_workbook(io.BytesIO(raw_single), data_only=False)
    assert "Analytical_Report" in wb_single.sheetnames
    assert "Control de Calidad (QA-QC)" in wb_single.sheetnames

    # 2. Split-dilution 3-sheet + QC bytes
    raw_split = export_split_dilution_bytes(
        batch,
        high_analytes=["Na23"],
        low_analytes=["Pb208"],
        include_qc_sheet=True,
    )
    wb_split = openpyxl.load_workbook(io.BytesIO(raw_split), data_only=False)
    assert {"Analitos Altos", "Analitos Bajos", "Reporte Unificado", "Control de Calidad (QA-QC)"} <= set(
        wb_split.sheetnames
    )

    # 3. Multi-dilution bytes + file path verify full QA/QC table (not header-only!)
    raw_multi = export_multidilution_bytes(batch, include_qc_sheet=True)
    wb_multi = openpyxl.load_workbook(io.BytesIO(raw_multi), data_only=False)
    assert "Control de Calidad (QA-QC)" in wb_multi.sheetnames
    ws_qc = wb_multi["Control de Calidad (QA-QC)"]
    assert ws_qc.cell(row=4, column=1).value == "Sample ID"
    assert ws_qc.cell(row=4, column=10).value == "Status"
    statuses = [ws_qc.cell(row=r, column=10).value for r in range(5, ws_qc.max_row + 1)]
    assert "PASS" in statuses

    out_path = tmp_path / "multi_qc.xlsx"
    export_multidilution_report(batch, out_path, include_qc_sheet=True)
    assert out_path.exists()

    # Quick integration check: Agilent env bytes full pipeline
    env_b = parse_agilent_counts(ENV_COUNTS.read_bytes())
    apply_calibration_table(env_b, parse_agilent_calibration(ENV_CAL.read_bytes()))
    Processor(env_b, weighting="blank_offset").process()
    assert len(env_b.samples) > 0


def test_generic_infer_bare_elements_explicit_roles_and_gas_mode_istd() -> None:
    df = pd.DataFrame(
        {
            "Vial": ["BLK", "STD1", "UNK1"],
            "Class": ["Blank", "Std", "Sample"],
            "Notes": ["a", "b", "c"],
            "Cr": [100.0, 5000.0, 1200.0],
            "Rh103": [50000.0, 49500.0, 49000.0],
            "56 Fe [He]": [200.0, 10000.0, 3000.0],
            "45 Sc (ISTD) [No Gas]": [48000.0, 48000.0, 48000.0],
            "72 Ge (ISTD) [He]": [52000.0, 52000.0, 52000.0],
            "In": ["text_only", "not_numeric", "skip_me"],
        }
    )

    inferred = infer_generic_column_mapping(df)
    assert inferred["sample_col"] is None  # 'Vial' is not in default synonyms
    assert "Cr" in inferred["analyte_cols"]
    assert "Rh103" in inferred["analyte_cols"]  # unmarked ISTD defaults to Analyte
    assert "In" not in inferred["analyte_cols"]  # non-numeric bare symbol skipped
    assert "45 Sc (ISTD) [No Gas]" in inferred["istd_cols"]
    assert "72 Ge (ISTD) [He]" in inferred["istd_cols"]

    # Explicit overrides: map Vial/Class, promote Rh103 to ISTD, verify gas-mode pairing for Fe56 [He]
    batch = parse_generic_counts(
        df,
        sample_col="Vial",
        type_col="Class",
        analyte_cols=["Cr", "56 Fe [He]"],
        istd_cols=["Rh103", "45 Sc (ISTD) [No Gas]", "72 Ge (ISTD) [He]"],
    )
    assert batch.get_sample("BLK").sample_type == SampleType.BLANK
    assert batch.get_sample("STD1").sample_type == SampleType.STANDARD
    assert batch.analytes["Rh103"].is_internal_standard is True
    assert batch.analyte_to_is["Fe56"] == "Ge72"  # same gas_mode [He] beats closer mass [No Gas]
    assert "In" not in batch.analytes

    # Explicit demotion of an "(ISTD)"-tagged header to Analyte must be honored
    batch_demote = parse_generic_counts(
        df,
        sample_col="Vial",
        analyte_cols=["45 Sc (ISTD) [No Gas]"],
        istd_cols=["Rh103"],
    )
    assert batch_demote.analytes["Sc45"].is_internal_standard is False
    assert batch_demote.analytes["Rh103"].is_internal_standard is True


def test_prep_parser_client_name_percent_solids_film_and_dup_spike() -> None:
    from icptools import SampleMatrix

    batch = Batch("PrepExtended")
    batch.add_sample(Sample("23-2026-1", SampleType.UNKNOWN))
    batch.add_sample(Sample("SLUDGE_1", SampleType.UNKNOWN))
    batch.add_sample(Sample("FILM_1", SampleType.UNKNOWN))
    batch.add_sample(Sample("SLUDGE_1_MS", SampleType.UNKNOWN))

    prep_csv = (
        "Sample ID,Client Name,Matrix,Mass (g),% Solids,Vol (mL),DF,Prep Group,Type,Parent ID\n"
        "23-2026-1,FLO-033 ENS2-1,Solid,0.1005,,50.0,50.0,GIRAFFE,Sample,\n"
        "SLUDGE_1,,Solid,0.5000,38.4,100.0,10.0,LODOS,Sample,\n"
        "FILM_1,Gold Slide A,Film,,100.0,100.0,10.0,PALADIO,Sample,\n"
        "SLUDGE_1_MS,,Solid,0.5000,38.4,100.0,10.0,LODOS,SPIKE,SLUDGE_1\n"
    ).encode("utf-8")

    apply_sample_prep(batch, prep_csv, filename="prep_ext.csv")

    s_ore = batch.get_sample("23-2026-1")
    assert s_ore.client_name == "FLO-033 ENS2-1"
    assert s_ore.matrix == SampleMatrix.SOLID
    assert s_ore.mass == pytest.approx(0.1005)
    assert s_ore.prep_group == "GIRAFFE"

    s_sludge = batch.get_sample("SLUDGE_1")
    assert s_sludge.percent_humidity == pytest.approx(61.6)

    s_film = batch.get_sample("FILM_1")
    assert s_film.matrix == SampleMatrix.FILM
    assert s_film.client_name == "Gold Slide A"
    assert s_film.final_volume == pytest.approx(100.0)

    s_ms = batch.get_sample("SLUDGE_1_MS")
    assert s_ms.sample_type == SampleType.SPIKE
    assert s_ms.parent_sample_id == "SLUDGE_1"


def test_long_format_icpoes_csv_autodetect_and_pivot() -> None:
    from icptools import is_long_format_table

    long_csv = (
        "Sample Label,Type,Element Label,View,Intensity (c/s),%RSD,Dilution,Acq. Date-Time\n"
        "BLK,Blank,Fe 238.204,Axial,50.0,1.2,1,2026-06-15 10:00:00\n"
        "BLK,Blank,Fe 259.940,Radial,20.0,1.5,1,2026-06-15 10:00:00\n"
        "BLK,Blank,Y 371.029 (ISTD),Axial,50000.0,0.8,1,2026-06-15 10:00:00\n"
        "STD1,Standard,Fe 238.204,Axial,5050.0,0.9,1,2026-06-15 10:05:00\n"
        "STD1,Standard,Fe 259.940,Radial,2020.0,1.1,1,2026-06-15 10:05:00\n"
        "STD1,Standard,Y 371.029 (ISTD),Axial,49800.0,0.7,1,2026-06-15 10:05:00\n"
        "ORE_1,Sample,Fe 238.204,Axial,2550.0,1.4,10,2026-06-15 10:10:00\n"
        "ORE_1,Sample,Fe 259.940,Radial,1020.0,1.3,10,2026-06-15 10:10:00\n"
        "ORE_1,Sample,Y 371.029 (ISTD),Axial,49500.0,0.9,10,2026-06-15 10:10:00\n"
    ).encode("utf-8")

    raw_df = pd.read_csv(io.BytesIO(long_csv))
    assert is_long_format_table(raw_df) is True
    assert infer_generic_column_mapping(raw_df)["layout"] == "long"

    batch = parse_generic_counts(long_csv, filename="oes_long.csv")
    assert "Fe_238.204" in batch.analytes
    assert "Fe_259.940" in batch.analytes
    assert "Y_371.029" in batch.analytes
    assert batch.analytes["Y_371.029"].is_internal_standard is True
    assert batch.analytes["Fe_238.204"].view_mode == "Axial"
    assert batch.analytes["Fe_259.940"].view_mode == "Radial"
    assert batch.analyte_to_is["Fe_238.204"] == "Y_371.029"

    s_ore = batch.get_sample("ORE_1")
    assert s_ore is not None
    assert s_ore.dilution_factor == pytest.approx(10.0)
    assert s_ore.acq_datetime == "2026-06-15 10:10:00"
    assert s_ore.raw_intensities["Fe_238.204"] == pytest.approx(2550.0)
    assert s_ore.raw_rsds["Fe_238.204"] == pytest.approx(1.4)
