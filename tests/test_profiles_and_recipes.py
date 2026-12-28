"""Tests for TOML LabProfile, RunRecipe, StandardMix catalog, and process_run.py code generator."""

import ast
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from icptools import (
    BUILTIN_STANDARD_MIXES,
    Analyte,
    Batch,
    LabProfile,
    Processor,
    QCLimits,
    RunRecipe,
    Sample,
    SampleMatrix,
    SampleOverride,
    SampleType,
    StandardMix,
    apply_calibration_table,
    get_calibration_summary,
    get_standard_mix,
    parse_agilent_calibration,
    parse_agilent_counts,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_COUNTS = REPO_ROOT / "examples" / "environmental_water_study" / "FQ_COUNTS.xlsx"
ENV_CAL = REPO_ROOT / "examples" / "environmental_water_study" / "CAL.xlsx"


def test_builtin_standard_mix_catalog() -> None:
    assert "Merck_Certipur_VI" in BUILTIN_STANDARD_MIXES
    assert "EPA_200_8_Mix_10ppm" in BUILTIN_STANDARD_MIXES
    assert "Major_Cations_1000ppm" in BUILTIN_STANDARD_MIXES

    mix = get_standard_mix("merck_certipur_vi")
    assert mix is not None
    assert mix.stock_concentrations["Fe"] == 100.0
    assert mix.stock_concentrations["Cr"] == 10.0

    custom = {"MyMix": StandardMix(name="MyMix", stock_concentrations={"Au": 5.0})}
    assert get_standard_mix("mymix", custom_mixes=custom) is not None
    assert get_standard_mix("nonexistent") is None


def test_lab_profile_toml_roundtrip_and_validation(tmp_path: Path) -> None:
    profile = LabProfile(
        name="Coastal Trace Metals Lab",
        short_name="CTML",
        default_weighting="1/x",
        preferred_istd_map={"Cr": "Sc45", "Pb208": "Bi"},
        default_loqs={"Cr52": 0.05, "Pb208": 0.02},
        qc_limits=QCLimits(is_recovery=(75.0, 125.0), ccv=(92.0, 108.0), dup_rpd_max=15.0),
        standard_mixes={"Custom_Au": StandardMix("Custom_Au", {"Au": 25.0, "Pt": 25.0}, reference_element="Au")},
    )
    toml_path = tmp_path / "lab_profile.toml"
    profile.save_toml(toml_path)

    loaded = LabProfile.from_toml(toml_path)
    assert loaded.name == "Coastal Trace Metals Lab"
    assert loaded.short_name == "CTML"
    assert loaded.default_weighting == "1/x"
    assert loaded.preferred_istd_map == {"Cr": "Sc45", "Pb208": "Bi"}
    assert loaded.default_loqs == {"Cr52": 0.05, "Pb208": 0.02}
    assert loaded.qc_limits.is_recovery == (75.0, 125.0)
    assert loaded.qc_limits.dup_rpd_max == 15.0
    assert loaded.standard_mixes["Custom_Au"].stock_concentrations["Pt"] == 25.0
    assert loaded.source_path == toml_path

    with pytest.raises(ValueError, match="non-empty"):
        LabProfile.from_toml_text('[lab]\nname = "  "\n')
    with pytest.raises(ValueError, match="Invalid default_weighting"):
        LabProfile(name="Bad", default_weighting="1/x^3")


def test_run_recipe_toml_roundtrip_with_special_keys(tmp_path: Path) -> None:
    recipe = RunRecipe(
        batch_name="Env_2026_Run",
        parser_mode="generic",
        counts_sheet="Data 1",
        header_row=2,
        delimiter=";",
        decimal=",",
        report_title="Environmental River Study",
        notes="Excluded saturated Fe standard S9.",
        excluded_samples=["WASH 01", "BLANCO.A"],
        excluded_cal_points={"Fe 238.204": ["S9"]},
        default_weighting="1/x",
        analyte_weightings={"Cr52": "blank_offset", "Fe 238.204": "1/x^2"},
        analyte_to_is={"Cr52": "Sc45", "Fe 238.204": "Y 371.029"},
        instrument_loqs={"Cr52": 0.05, "Fe 238.204": 0.5},
        report_mode="split_dilution",
        high_analytes=["Na23"],
        low_analytes=["Cr52"],
        high_units="mg/L",
        low_units="ug/L",
        sample_overrides=[
            SampleOverride(
                sample_id="23-2026-1",
                client_name="FLO-033 ENS2-1'",
                sample_type=SampleType.UNKNOWN.value,
                matrix=SampleMatrix.SOLID.value,
                prep_group="DIG_1",
                mass=0.1005,
                percent_humidity=12.5,
                final_volume=50.0,
                dilution_factor=50.0,
            )
        ],
    )
    toml_path = tmp_path / "run_recipe.toml"
    recipe.save_toml(toml_path)

    loaded = RunRecipe.from_toml(toml_path)
    assert loaded.batch_name == "Env_2026_Run"
    assert loaded.parser_mode == "generic"
    assert loaded.counts_sheet == "Data 1"
    assert loaded.header_row == 2
    assert loaded.delimiter == ";"
    assert loaded.decimal == ","
    assert loaded.excluded_samples == ["WASH 01", "BLANCO.A"]
    assert loaded.excluded_cal_points == {"Fe 238.204": ["S9"]}
    assert loaded.analyte_weightings == {"Cr52": "blank_offset", "Fe 238.204": "1/x^2"}
    assert loaded.report_mode == "split_dilution"
    assert len(loaded.sample_overrides) == 1
    assert loaded.sample_overrides[0].client_name == "FLO-033 ENS2-1'"
    assert loaded.sample_overrides[0].percent_humidity == pytest.approx(12.5)


def test_run_recipe_deterministic_replay_matches_imperative() -> None:
    b_imp = parse_agilent_counts(ENV_COUNTS)
    apply_calibration_table(b_imp, parse_agilent_calibration(ENV_CAL))
    b_imp.analyte_weightings["Cr52"] = "1/x"
    b_imp.exclude_calibration_point("Pb208", b_imp.samples[-1].sample_id)  # harmless non-cal ID or real std
    p_imp = Processor(b_imp, weighting="blank_offset")
    p_imp.process()

    recipe = RunRecipe.from_batch(b_imp, p_imp, report_mode="split_dilution", notes="Replay test")
    parsed_recipe = RunRecipe.from_toml_text(recipe.to_toml())

    b_rep = parse_agilent_counts(ENV_COUNTS)
    apply_calibration_table(b_rep, parse_agilent_calibration(ENV_CAL))
    p_rep = parsed_recipe.apply_to_batch(b_rep, process=True)

    df_imp = get_calibration_summary(p_imp).set_index("Analyte")
    df_rep = get_calibration_summary(p_rep).set_index("Analyte")
    for analyte in df_imp.index:
        assert df_rep.loc[analyte, "Slope"] == pytest.approx(df_imp.loc[analyte, "Slope"], rel=1e-12, abs=1e-12)
        assert df_rep.loc[analyte, "Intercept"] == pytest.approx(df_imp.loc[analyte, "Intercept"], rel=1e-12, abs=1e-12)
        assert df_rep.loc[analyte, "R-squared"] == pytest.approx(df_imp.loc[analyte, "R-squared"], rel=1e-12, abs=1e-12)


def test_generate_python_script_valid_and_executable(tmp_path: Path) -> None:
    # Copy environmental study inputs into tmp_path so checked-in files are never touched
    (tmp_path / "FQ_COUNTS.xlsx").write_bytes(ENV_COUNTS.read_bytes())
    (tmp_path / "CAL.xlsx").write_bytes(ENV_CAL.read_bytes())

    recipe = RunRecipe(
        batch_name="GeneratedRun",
        default_weighting="blank_offset",
        report_mode="split_dilution",
        high_analytes=["Na23", "Mg24"],
        low_analytes=["Cr52", "Pb208"],
        high_units="mg/L",
        low_units="ug/L",
        report_title="Generated Co-Located Run",
        include_qc_sheet=True,
    )
    script_src = recipe.generate_python_script(output_filename="Generated_Report.xlsx")
    ast.parse(script_src)

    script_path = tmp_path / "process_run.py"
    script_path.write_text(script_src, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Saved Excel report" in result.stdout
    assert (tmp_path / "Generated_Report.xlsx").exists()


def test_example_lab_profile_loads_cleanly() -> None:
    profile_path = REPO_ROOT / "examples" / "profiles" / "example_lab_profile.toml"
    profile = LabProfile.from_toml(profile_path)
    assert profile.name == "Environmental & Trace Metals Laboratory"
    assert profile.default_weighting == "blank_offset"
    assert profile.preferred_istd_map["Pb"] == "Bi"
    assert profile.analyte_weightings["Pb208"] == "1/x^2"
    assert profile.default_loqs["Pb208"] == pytest.approx(0.1)
    assert "Na23" in profile.high_analytes
    assert "Pb208" in profile.low_analytes
    assert profile.calibration_table["1"]["Pb"] == pytest.approx(0.0)
    assert profile.calibration_table["5"]["Na"] == pytest.approx(1000.0)
    assert "Custom_Trace_Mix" in profile.standard_mixes
    assert profile.standard_mixes["Custom_Trace_Mix"].stock_concentrations["Fe"] == pytest.approx(100.0)


def test_lab_profile_extended_toml_roundtrip_and_from_batch(tmp_path: Path) -> None:
    batch = parse_agilent_counts(ENV_COUNTS)
    apply_calibration_table(batch, parse_agilent_calibration(ENV_CAL))
    batch.analyte_weightings["Pb208"] = "1/x^2"
    proc = Processor(batch, weighting="1/x")
    proc.process()

    prof_iso = LabProfile.from_batch(
        batch,
        proc,
        name="Roundtrip Lab",
        short_name="RTL",
        instrument_loqs={"Pb208": 0.1},
        high_analytes=["Na23", "Mg24"],
        low_analytes=["Cr52", "Pb208"],
        high_units="mg/L",
        low_units="ug/L",
        key_istd_by_element=False,
    )
    assert "Pb208" in prof_iso.preferred_istd_map
    assert prof_iso.default_weighting == "1/x"
    assert prof_iso.analyte_weightings == {"Pb208": "1/x^2"}
    assert len(prof_iso.calibration_table) >= 5

    toml_path = tmp_path / "roundtrip_profile.toml"
    prof_iso.save_toml(toml_path)
    loaded = LabProfile.from_toml(toml_path)
    assert loaded.analyte_weightings == {"Pb208": "1/x^2"}
    assert loaded.high_analytes == ["Na23", "Mg24"]
    assert loaded.low_analytes == ["Cr52", "Pb208"]
    assert loaded.high_units == "mg/L"
    assert loaded.low_units == "ug/L"
    assert loaded.calibration_table == prof_iso.calibration_table

    prof_elem = LabProfile.from_batch(batch, proc, name="Element Key Lab", key_istd_by_element=True)
    assert "Pb" in prof_elem.preferred_istd_map
    assert prof_elem.preferred_istd_map["Pb"] in {"Sc", "Ge", "In", "Bi", "Rh"}

    with pytest.raises(ValueError, match=">= 0.0"):
        LabProfile(name="NegCal", calibration_table={"1": {"Pb": -1.0}})


def test_lab_profile_calibration_inference_tiers() -> None:
    def _make_batch(specs: list[tuple[str, str, SampleType, float | None]]) -> Batch:
        b = Batch("InfTest")
        b.add_analyte(Analyte("Cr52", "Cr", 52))
        b.add_analyte(Analyte("Pb208", "Pb", 208))
        b.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
        b.analyte_to_is["Cr52"] = "Rh103"
        b.analyte_to_is["Pb208"] = "Rh103"
        for sid, sname, stype, lvl in specs:
            s = Sample(sid, stype, sample_name=sname, level=lvl)
            s.raw_intensities = {"Cr52": 100.0, "Pb208": 100.0, "Rh103": 50000.0}
            b.add_sample(s)
        return b

    profile = LabProfile(
        name="Inference Lab",
        calibration_table={
            "1": {"Cr": 0.0, "Pb": 0.0},
            "2": {"Cr": 5.0, "Pb": 2.0},
            "3": {"Cr": 50.0, "Pb": 20.0},
        },
    )

    # Tier 1: match by sample.level
    b1 = _make_batch(
        [
            ("vial_a", "Blank", SampleType.BLANK, 1.0),
            ("vial_b", "StdLow", SampleType.STANDARD, 2.0),
            ("vial_c", "StdHigh", SampleType.STANDARD, 3.0),
        ]
    )
    m1 = profile.apply_calibration_table(b1)
    assert m1 == {"vial_a": "1", "vial_b": "2", "vial_c": "3"}
    assert b1.get_sample("vial_b").known_concentrations["Cr52"] == pytest.approx(5.0)
    assert b1.get_sample("vial_c").known_concentrations["Pb208"] == pytest.approx(20.0)

    # Tier 3: blank -> all-zero key, trailing digits -> numeric key
    b3 = _make_batch(
        [
            ("blk_x", "CalBlank", SampleType.BLANK, None),
            ("std_2", "Std 2", SampleType.STANDARD, None),
            ("std_3", "Std 3", SampleType.STANDARD, None),
        ]
    )
    m3 = profile.apply_calibration_table(b3)
    assert m3 == {"blk_x": "1", "std_2": "2", "std_3": "3"}

    # Tier 4: positional fallback when zero matches and lengths align
    b4 = _make_batch(
        [
            ("alpha", "LowMix", SampleType.STANDARD, None),
            ("beta", "MidMix", SampleType.STANDARD, None),
            ("gamma", "TopMix", SampleType.STANDARD, None),
        ]
    )
    m4 = profile.apply_calibration_table(b4)
    assert m4 == {"alpha": "1", "beta": "2", "gamma": "3"}

    # overwrite=False preserves existing values
    b_keep = _make_batch([("s2", "Std 2", SampleType.STANDARD, 2.0)])
    b_keep.get_sample("s2").known_concentrations["Cr52"] = 99.0
    profile.apply_calibration_table(b_keep, overwrite=False)
    assert b_keep.get_sample("s2").known_concentrations["Cr52"] == pytest.approx(99.0)
    assert b_keep.get_sample("s2").known_concentrations["Pb208"] == pytest.approx(2.0)

    profile.apply_to_batch(b_keep, overwrite_calibration=True)
    assert b_keep.get_sample("s2").known_concentrations["Cr52"] == pytest.approx(5.0)


def test_run_recipe_calibration_concentrations_and_no_cal_file_script(tmp_path: Path) -> None:
    batch = parse_agilent_counts(ENV_COUNTS)
    # Deliberately do NOT load CAL.xlsx — assign manual calibration concentrations + level override
    stds = [s for s in batch.samples if s.sample_type in (SampleType.BLANK, SampleType.STANDARD)]
    assert len(stds) >= 3
    manual_concs = {
        stds[0].sample_id: {"Cr52": 0.0, "Pb208": 0.0},
        stds[1].sample_id: {"Cr52": 1.0, "Pb208": 0.5},
        stds[2].sample_id: {"Cr52": 10.0, "Pb208": 5.0},
    }
    # Add a QC sample with known_concentrations that MUST NOT be wiped by recipe replay
    qc_sample = Sample("CCV_TEST", SampleType.QC)
    qc_sample.known_concentrations = {"Cr52": 10.0, "Pb208": 5.0}
    qc_sample.raw_intensities = {"Cr52": 5000.0, "Pb208": 5000.0, "Sc45": 50000.0, "Bi209": 50000.0}
    batch.add_sample(qc_sample)

    recipe = RunRecipe(
        batch_name="ManualCalReplay",
        default_weighting="1/x",
        calibration_concentrations=manual_concs,
        analytes=["Cr52", "Pb208"],
        sample_overrides=[SampleOverride(sample_id=stds[1].sample_id, level=2.0)],
    )
    reloaded = RunRecipe.from_toml_text(recipe.to_toml())
    assert reloaded.calibration_concentrations == manual_concs
    assert reloaded.sample_overrides[0].level == pytest.approx(2.0)

    proc_direct = reloaded.apply_to_batch(batch, process=True)
    assert qc_sample.known_concentrations == {"Cr52": 10.0, "Pb208": 5.0}
    assert batch.get_sample(stds[1].sample_id).level == pytest.approx(2.0)
    cal_direct = get_calibration_summary(proc_direct).set_index("Analyte")
    assert bool(cal_direct.loc["Cr52", "Fit Successful"]) is True

    # Generate process_run.py with cal_filename=None and execute alongside FQ_COUNTS.xlsx only
    (tmp_path / "FQ_COUNTS.xlsx").write_bytes(ENV_COUNTS.read_bytes())
    script_src = reloaded.generate_python_script(
        counts_filename="FQ_COUNTS.xlsx",
        cal_filename=None,
        output_filename="Manual_Report.xlsx",
    )
    assert "parse_agilent_calibration(" not in script_src
    assert "apply_calibration_table(" not in script_src
    ast.parse(script_src)
    script_path = tmp_path / "process_run.py"
    script_path.write_text(script_src, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Saved Excel report" in result.stdout
    wb = openpyxl.load_workbook(tmp_path / "Manual_Report.xlsx", data_only=False)
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for cell in row:
                val = str(cell or "")
                assert not any(err in val for err in ["#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "Err:"])


def test_run_recipe_generic_column_mapping_roundtrip_and_codegen() -> None:
    recipe = RunRecipe(
        batch_name="GenericMapped",
        parser_mode="generic",
        delimiter=";",
        decimal=",",
        sample_col="Vial",
        type_col="Class",
        level_col="Lvl",
        dilution_col="DF",
        comment_col="Notes",
        analyte_cols=["Cr", "Pb208"],
        istd_cols=["Rh103"],
    )
    reloaded = RunRecipe.from_toml_text(recipe.to_toml())
    assert reloaded.sample_col == "Vial"
    assert reloaded.type_col == "Class"
    assert reloaded.level_col == "Lvl"
    assert reloaded.dilution_col == "DF"
    assert reloaded.comment_col == "Notes"
    assert reloaded.analyte_cols == ["Cr", "Pb208"]
    assert reloaded.istd_cols == ["Rh103"]

    script_src = reloaded.generate_python_script(counts_filename="raw.csv", cal_filename=None)
    ast.parse(script_src)
    assert "sample_col='Vial'" in script_src
    assert "analyte_cols=['Cr', 'Pb208']" in script_src
    assert "istd_cols=['Rh103']" in script_src


def test_lab_profile_hybrid_calibration_mix_and_cross_batch_expansion(tmp_path: Path) -> None:
    # Monday batch measures only Cr52, Cu63, Pb208 + single-element Hg202 from Merck_Certipur_VI
    monday = Batch("MondayRun")
    for name, elem, mass in [("Cr52", "Cr", 52), ("Cu63", "Cu", 63), ("Pb208", "Pb", 208), ("Hg202", "Hg", 202)]:
        monday.add_analyte(Analyte(name, elem, mass))
    monday.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))

    mix_levels = {"S0": 0.0, "S1": 1.0, "S2": 10.0}
    for idx, (sid, nom) in enumerate(mix_levels.items(), start=1):
        s = Sample(sid, SampleType.BLANK if nom == 0.0 else SampleType.STANDARD, sample_name=sid, level=float(idx))
        s.known_concentrations = {"Cr52": nom, "Cu63": nom, "Pb208": nom, "Hg202": nom * 0.2}
        monday.add_sample(s)
    # Tweak Cr52 at S2 manually so only the tweaked Cr + absent Hg appear in calibration_table overrides
    monday.get_sample("S2").known_concentrations["Cr52"] = 12.5

    custom_mixes = {"MyExtra": StandardMix("MyExtra", {"Au": 10.0}, reference_element="Au")}
    prof = LabProfile.from_batch(
        monday,
        name="Hybrid Lab",
        standard_mixes=custom_mixes,
        standard_mix_name="Merck_Certipur_VI",
        standard_mix_mode="nominal",
        standard_mix_levels=mix_levels,
        key_calibration_by_element=True,
    )
    assert prof.calibration_mix_name == "Merck_Certipur_VI"
    assert prof.calibration_mix_levels == {"1": 0.0, "2": 1.0, "3": 10.0}
    # Untouched mix elements (Cu, Pb) are NOT bloated into calibration_table
    assert "Cu" not in prof.calibration_table.get("3", {})
    assert "Pb" not in prof.calibration_table.get("3", {})
    # Single-element Hg addition and tweaked Cr override ARE saved by element symbol
    assert prof.calibration_table["2"] == {"Hg": pytest.approx(0.2)}
    assert prof.calibration_table["3"] == {"Cr": pytest.approx(12.5), "Hg": pytest.approx(2.0)}
    assert "MyExtra" in prof.standard_mixes

    # Round-trip via TOML
    toml_path = tmp_path / "hybrid_profile.toml"
    prof.save_toml(toml_path)
    reloaded = LabProfile.from_toml(toml_path)
    assert reloaded.calibration_mix_name == "Merck_Certipur_VI"
    assert reloaded.calibration_mix_mode == "nominal"
    assert reloaded.calibration_mix_levels == {"1": 0.0, "2": 1.0, "3": 10.0}
    assert "MyExtra" in reloaded.standard_mixes

    # Thursday batch adds brand-new elements from the bottle (Cd111, Co59, V51) + alternate isotope Cr53 + Hg202
    thursday = Batch("ThursdayRun")
    for name, elem, mass in [
        ("Cd111", "Cd", 111),
        ("Co59", "Co", 59),
        ("V51", "V", 51),
        ("Cr53", "Cr", 53),
        ("Hg202", "Hg", 202),
    ]:
        thursday.add_analyte(Analyte(name, elem, mass))
    for idx in (1, 2, 3):
        thursday.add_sample(
            Sample(f"STD_{idx}", SampleType.BLANK if idx == 1 else SampleType.STANDARD, level=float(idx))
        )

    matched = reloaded.apply_to_batch(thursday, overwrite_calibration=False)
    assert matched == {"STD_1": "1", "STD_2": "2", "STD_3": "3"}
    s3 = thursday.get_sample("STD_3")
    assert s3.known_concentrations["Cd111"] == pytest.approx(10.0)
    assert s3.known_concentrations["Co59"] == pytest.approx(10.0)
    assert s3.known_concentrations["V51"] == pytest.approx(10.0)
    assert s3.known_concentrations["Cr53"] == pytest.approx(12.5)  # element-keyed tweak overlaid!
    assert s3.known_concentrations["Hg202"] == pytest.approx(2.0)  # single-element addition overlaid!

    # Verify dilution mode round-trip and expansion (Fe stock 100 mg/L / DF 1000 * 1000 = 100 ug/L)
    dil_prof = LabProfile(
        name="Dilution Mix Lab",
        calibration_mix_name="Merck_Certipur_VI",
        calibration_mix_mode="dilution",
        calibration_mix_levels={"1": 0.0, "2": 1000.0},
    )
    dil_reloaded = LabProfile.from_toml_text(dil_prof.to_toml())
    assert dil_reloaded.calibration_mix_mode == "dilution"
    b_dil = Batch("DilBatch")
    b_dil.add_analyte(Analyte("Fe56", "Fe", 56))
    b_dil.add_analyte(Analyte("Cr52", "Cr", 52))
    b_dil.add_sample(Sample("B0", SampleType.BLANK, level=1.0))
    b_dil.add_sample(Sample("D1", SampleType.STANDARD, level=2.0))
    dil_reloaded.apply_calibration_table(b_dil)
    assert b_dil.get_sample("D1").known_concentrations["Fe56"] == pytest.approx(100.0)
    assert b_dil.get_sample("D1").known_concentrations["Cr52"] == pytest.approx(10.0)


def test_run_recipe_explicit_istd_unassignment_and_roundtrip() -> None:
    b = Batch("UnassignISTD")
    b.add_analyte(Analyte("Cr52", "Cr", 52))
    b.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    b.analyte_to_is["Cr52"] = "Rh103"
    b.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            raw_intensities={"Cr52": 100.0, "Rh103": 50000.0},
            known_concentrations={"Cr52": 0.0},
        )
    )
    b.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            raw_intensities={"Cr52": 5100.0, "Rh103": 50000.0},
            known_concentrations={"Cr52": 10.0},
        )
    )
    b.add_sample(Sample("U1", SampleType.UNKNOWN, raw_intensities={"Cr52": 2600.0, "Rh103": 40000.0}))

    recipe = RunRecipe(batch_name="UnassignISTD", analyte_to_is={"Cr52": ""})
    reloaded = RunRecipe.from_toml_text(recipe.to_toml())
    assert reloaded.analyte_to_is == {"Cr52": ""}

    reloaded.apply_to_batch(b, process=True)
    assert "Cr52" not in b.analyte_to_is
    assert b.get_sample("U1").is_corrected_intensities["Cr52"] == pytest.approx(2600.0)

    # LabProfile skips empty ISTD preference cleanly
    prof = LabProfile(name="SkipEmptyIS", preferred_istd_map={"Cr52": ""})
    prof.apply_istd_preferences(b)
    assert "Cr52" not in b.analyte_to_is

    script_src = reloaded.generate_python_script(counts_filename="counts.xlsx", cal_filename=None)
    ast.parse(script_src)
    assert "qc_limits=recipe.qc_limits" in script_src


def test_run_recipe_qc_targets_inline_table_and_prep_groups_roundtrip(tmp_path: Path) -> None:
    recipe = RunRecipe(
        batch_name="ScopedQCRun",
        prep_groups=["GIRAFFE"],
        analytes=["Cr52", "Fe 238.204"],
        sample_overrides=[
            SampleOverride(
                sample_id="CCV_1",
                sample_type="QC",
                expected_concentrations={"Cr52": 10.0, "Fe 238.204": 25.0},
            ),
            SampleOverride(
                sample_id="U1_MS",
                sample_type="SPIKE",
                parent_sample_id="U1",
                spike_concentrations={"Cr52": 5.0},
            ),
        ],
    )
    toml_txt = recipe.to_toml()
    assert 'prep_groups = ["GIRAFFE"]' in toml_txt
    reloaded = RunRecipe.from_toml_text(toml_txt)
    assert reloaded.prep_groups == ["GIRAFFE"]
    assert reloaded.sample_overrides[0].expected_concentrations == {"Cr52": 10.0, "Fe 238.204": 25.0}
    assert reloaded.sample_overrides[1].spike_concentrations == {"Cr52": 5.0}

    b = Batch("ScopedQCRun")
    b.add_analyte(Analyte("Cr52", "Cr", 52))
    b.add_analyte(Analyte("Fe 238.204", "Fe", 0))
    b.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    b.analyte_to_is = {"Cr52": "Rh103", "Fe 238.204": "Rh103"}
    b.add_sample(
        Sample(
            "S0",
            SampleType.BLANK,
            known_concentrations={"Cr52": 0.0, "Fe 238.204": 0.0},
            raw_intensities={"Cr52": 0.0, "Fe 238.204": 0.0, "Rh103": 50000.0},
        )
    )
    b.add_sample(
        Sample(
            "S1",
            SampleType.STANDARD,
            known_concentrations={"Cr52": 20.0, "Fe 238.204": 50.0},
            raw_intensities={"Cr52": 10000.0, "Fe 238.204": 25000.0, "Rh103": 50000.0},
        )
    )
    b.add_sample(
        Sample("CCV_1", SampleType.QC, raw_intensities={"Cr52": 5000.0, "Fe 238.204": 12500.0, "Rh103": 50000.0})
    )
    b.add_sample(
        Sample(
            "U1",
            SampleType.UNKNOWN,
            prep_group="GIRAFFE",
            raw_intensities={"Cr52": 2500.0, "Fe 238.204": 5000.0, "Rh103": 50000.0},
        )
    )
    b.add_sample(
        Sample(
            "U1_MS",
            SampleType.SPIKE,
            prep_group="GIRAFFE",
            raw_intensities={"Cr52": 5000.0, "Fe 238.204": 5000.0, "Rh103": 50000.0},
        )
    )

    reloaded.apply_to_batch(b, process=True)
    assert b.get_sample("CCV_1").expected_concentrations == {"Cr52": 10.0, "Fe 238.204": 25.0}
    assert b.get_sample("U1_MS").spike_concentrations == {"Cr52": 5.0}

    script_src = reloaded.generate_python_script(counts_filename="FQ_COUNTS.xlsx", cal_filename=None)
    ast.parse(script_src)
    assert "scoped_samples" in script_src
    assert "samples=scoped_samples" in script_src
