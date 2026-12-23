"""Tests for TOML LabProfile, RunRecipe, StandardMix catalog, and process_run.py code generator."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from icptools import (
    BUILTIN_STANDARD_MIXES,
    LabProfile,
    Processor,
    QCLimits,
    RunRecipe,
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
    assert profile.default_loqs["Pb208"] == pytest.approx(0.1)
    assert "Custom_Trace_Mix" in profile.standard_mixes
    assert profile.standard_mixes["Custom_Trace_Mix"].stock_concentrations["Fe"] == pytest.approx(100.0)
