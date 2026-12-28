"""CLI parity tests for icptools process, qc, and diagnostics subcommands."""

from pathlib import Path

import openpyxl
import pytest

from icptools.app.demos import build_demo_dataset
from icptools.cli import main
from icptools.profiles.profile import LabProfile, QCLimits


def test_cli_process_agilent_with_profile_html_and_qc(tmp_path: Path) -> None:
    demo = build_demo_dataset("soil_digestion")
    counts_p = tmp_path / demo.counts_name
    cal_p = tmp_path / (demo.cal_name or "CAL.xlsx")
    prep_p = tmp_path / (demo.prep_name or "prep.csv")
    counts_p.write_bytes(demo.counts_bytes)
    assert demo.cal_bytes is not None
    assert demo.prep_bytes is not None
    cal_p.write_bytes(demo.cal_bytes)
    prep_p.write_bytes(demo.prep_bytes)

    profile = LabProfile(
        name="CLI Test Lab",
        default_weighting="1/x",
        default_loqs={"Cr52": 0.5, "Cu63": 0.5, "Zn66": 1.0, "Pb208": 0.5},
        qc_limits=QCLimits(is_recovery=(70.0, 120.0)),
    )
    prof_p = tmp_path / "lab_profile.toml"
    profile.save_toml(prof_p)

    out_xlsx = tmp_path / "out_soil.xlsx"
    out_html = tmp_path / "out_soil.html"

    main(
        [
            "process",
            str(counts_p),
            "--cal",
            str(cal_p),
            "--prep",
            str(prep_p),
            "--profile",
            str(prof_p),
            "--qc",
            "--output",
            str(out_xlsx),
            "--html",
            str(out_html),
        ]
    )

    assert out_xlsx.exists()
    assert out_html.exists()
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    assert "Control de Calidad (QA-QC)" in wb.sheetnames
    html_text = out_html.read_text(encoding="utf-8")
    assert "CLI Test Lab" in html_text


def test_cli_process_generic_with_recipe_and_multidilution(tmp_path: Path) -> None:
    demo = build_demo_dataset("mixed_standard_mix")
    counts_p = tmp_path / demo.counts_name
    counts_p.write_bytes(demo.counts_bytes)
    recipe_p = tmp_path / "run_recipe.toml"
    demo.recipe.save_toml(recipe_p)

    out_xlsx = tmp_path / "out_multi.xlsx"
    main(
        [
            "process",
            str(counts_p),
            "--generic",
            "--recipe",
            str(recipe_p),
            "--mode",
            "multidilution",
            "--output",
            str(out_xlsx),
        ]
    )

    assert out_xlsx.exists()
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    assert "Reporte Unificado" in wb.sheetnames


def test_cli_qc_and_diagnostics_fail_on_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    demo = build_demo_dataset("mixed_standard_mix")
    counts_p = tmp_path / demo.counts_name
    counts_p.write_bytes(demo.counts_bytes)
    recipe_p = tmp_path / "run_recipe.toml"
    demo.recipe.save_toml(recipe_p)

    main(["qc", str(counts_p), "--generic", "--recipe", str(recipe_p)])
    qc_out = capsys.readouterr().out
    assert "ISTD" in qc_out

    # Clean diagnostics run
    main(["diagnostics", str(counts_p), "--generic", "--recipe", str(recipe_p)])
    diag_out = capsys.readouterr().out
    assert diag_out.strip() != ""

    # Force an error alert (strict R2 or missing calibration) -> --fail-on-error exits 1
    bad_csv = tmp_path / "bad_cal.csv"
    bad_csv.write_text(
        "Sample,Type,Level,Pb208,Rh103 (ISTD)\nS0,Blank,1,10,50000\nU1,Sample,,1000,10000\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exc_info:
        main(["diagnostics", str(bad_csv), "--generic", "--fail-on-error"])
    assert exc_info.value.code == 1
