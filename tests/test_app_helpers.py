"""Tests for pure-Python ICP-MS workbench helpers, demos, cues, and guidance."""

import ast
import io

import openpyxl
import pandas as pd
import pytest

from icptools.app.guidance import (
    build_export_readiness_summary,
    build_starter_generic_csv_bytes,
    build_starter_prep_csv_bytes,
)
from icptools.app.helpers import (
    DemoKey,
    auto_assign_best_istds,
    build_analyte_method_df,
    build_calibration_matrix_df,
    build_calibration_points_df,
    build_client_preview_df,
    build_demo_dataset,
    build_generic_column_roles_df,
    build_samples_editor_df,
    build_standard_mix_matrix,
    evaluate_calibration_cue,
    evaluate_istd_cue,
    evaluate_overrange_cue,
    export_html_bytes,
    export_script_text,
    export_workbook_bytes,
    extract_analyte_method_from_df,
    extract_calibration_matrix_from_df,
    extract_generic_column_roles_from_df,
    extract_sample_overrides_from_df,
    load_batch_from_bytes,
    parse_calibration_file_to_matrix,
    suggest_loqs_from_blanks,
)
from icptools.diagnostics import run_diagnostics
from icptools.profiles.standards_mixes import BUILTIN_STANDARD_MIXES
from icptools.qc import get_qc_summary


@pytest.mark.parametrize("demo_key", ["water_split_dilution", "soil_digestion", "mixed_standard_mix"])
def test_all_demos_load_process_and_export(demo_key: DemoKey) -> None:
    bundle = build_demo_dataset(demo_key)
    batch = load_batch_from_bytes(
        bundle.counts_bytes,
        bundle.counts_name,
        parser_mode=bundle.recipe.parser_mode,
        cal_bytes=bundle.cal_bytes,
        prep_bytes=bundle.prep_bytes,
        prep_name=bundle.prep_name,
    )
    proc = bundle.recipe.apply_to_batch(batch, process=True)
    assert len(proc.calibration_models) >= 4

    # Action cues execute cleanly
    c_istd = evaluate_istd_cue(batch)
    c_cal = evaluate_calibration_cue(proc)
    c_over = evaluate_overrange_cue(batch, proc)
    assert c_istd["status"] in ("recommended", "optional", "unavailable")
    assert c_cal["status"] in ("recommended", "optional", "unavailable")
    assert c_over["status"] in ("recommended", "optional", "unavailable")

    # Preview table builds cleanly
    preview = build_client_preview_df(
        batch,
        proc,
        instrument_loqs=bundle.recipe.instrument_loqs,
        unit=bundle.recipe.unit,
        report_mode=bundle.recipe.report_mode,
        high_analytes=bundle.recipe.high_analytes,
        low_analytes=bundle.recipe.low_analytes,
        high_units=bundle.recipe.high_units,
        low_units=bundle.recipe.low_units,
    )
    assert not preview.empty

    # Excel workbook bytes valid
    xlsx_name, xlsx_bytes = export_workbook_bytes(batch, bundle.recipe)
    assert xlsx_name.endswith(".xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    assert len(wb.sheetnames) >= 1

    # HTML bytes valid
    html_name, html_bytes = export_html_bytes(batch, proc, bundle.recipe, offline=False)
    assert html_name.endswith(".html")
    assert b"cdn.plot.ly" in html_bytes

    # Generated process_run.py is syntactically valid
    script_src = export_script_text(
        bundle.recipe,
        counts_name=bundle.counts_name,
        cal_name=bundle.cal_name,
        prep_name=bundle.prep_name,
        output_name=xlsx_name,
    )
    ast.parse(script_src)


def test_samples_editor_roundtrip_and_cal_points_df() -> None:
    bundle = build_demo_dataset("soil_digestion")
    batch = load_batch_from_bytes(
        bundle.counts_bytes,
        bundle.counts_name,
        parser_mode=bundle.recipe.parser_mode,
        cal_bytes=bundle.cal_bytes,
        prep_bytes=bundle.prep_bytes,
        prep_name=bundle.prep_name,
    )
    proc = bundle.recipe.apply_to_batch(batch, process=True)

    editor_df = build_samples_editor_df(batch)
    assert "Client Name" in editor_df.columns
    assert "Excluded" in editor_df.columns
    assert "Level" in editor_df.columns
    editor_df.loc[editor_df["Sample ID"] == "26-001", "Excluded"] = True
    editor_df.loc[editor_df["Sample ID"] == "26-002", "Client Name"] = "RENAMED_SOIL"
    editor_df.loc[editor_df["Sample ID"] == "S1", "Level"] = 2.5

    excl_ids, overrides = extract_sample_overrides_from_df(batch, editor_df)
    assert "26-001" in excl_ids
    ov_map = {o.sample_id: o for o in overrides}
    assert ov_map["26-002"].client_name == "RENAMED_SOIL"
    assert ov_map["S1"].level == pytest.approx(2.5)

    cal_df = build_calibration_points_df(batch, proc, "Cr52")
    assert {"Include", "Standard ID", "Nominal (ug/L)", "IS Ratio", "Back-Calc (ug/L)", "%RE"} <= set(cal_df.columns)
    assert len(cal_df) == 5

    # Only 1 blank in demo -> suggest_loqs_from_blanks gracefully returns {}
    assert isinstance(suggest_loqs_from_blanks(batch, proc), dict)

    alerts = run_diagnostics(batch, proc, instrument_loqs=bundle.recipe.instrument_loqs)
    qc_df = get_qc_summary(batch)
    checklist = build_export_readiness_summary(batch, proc, bundle.recipe, alerts, qc_df, None)
    assert len(checklist) == 7

    # Starter CSV templates parse cleanly
    assert not pd.read_csv(io.BytesIO(build_starter_prep_csv_bytes())).empty
    assert not pd.read_csv(io.BytesIO(build_starter_generic_csv_bytes())).empty


def test_calibration_matrix_method_table_and_mix_helpers() -> None:
    bundle = build_demo_dataset("soil_digestion")
    batch = load_batch_from_bytes(
        bundle.counts_bytes,
        bundle.counts_name,
        parser_mode=bundle.recipe.parser_mode,
        cal_bytes=bundle.cal_bytes,
    )
    mat_df = build_calibration_matrix_df(batch)
    assert "Analyte" in mat_df.columns
    assert list(mat_df["Analyte"]) == ["Cr52", "Cu63", "Zn66", "Pb208"]
    # Leave a blank cell (piecewise calibration)
    mat_df.loc[mat_df["Analyte"] == "Pb208", "S1"] = None
    mat_df.loc[mat_df["Analyte"] == "Cr52", "S2"] = 7.5

    extracted = extract_calibration_matrix_from_df(batch, mat_df)
    assert "Pb208" not in extracted["S1"]
    assert extracted["S2"]["Cr52"] == pytest.approx(7.5)

    # Bulk analyte method table round-trip
    method_df = build_analyte_method_df(batch, "blank_offset", {"Cr52": 0.25})
    assert {"Analyte", "Element", "Gas Mode", "Assigned ISTD", "Weighting", "LoQ (ug/L)"} <= set(method_df.columns)
    method_df.loc[method_df["Analyte"] == "Pb208", "Weighting"] = "1/x^2"
    method_df.loc[method_df["Analyte"] == "Cr52", "LoQ (ug/L)"] = 0.5
    is_map, wt_map, loq_map = extract_analyte_method_from_df(method_df)
    assert wt_map == {"Pb208": "1/x^2"}
    assert loq_map["Cr52"] == pytest.approx(0.5)
    assert is_map["Cr52"] == "Rh103"

    # StandardMix matrix in nominal and dilution modes
    mix = BUILTIN_STANDARD_MIXES["Merck_Certipur_VI"]
    nom_mat = build_standard_mix_matrix(batch, mix, {"S0": 0.0, "S1": 10.0}, mode="nominal")
    assert nom_mat["S0"]["Cr52"] == pytest.approx(0.0)
    assert nom_mat["S1"]["Cr52"] == pytest.approx(10.0)
    assert nom_mat["S1"]["Zn66"] == pytest.approx(100.0)  # Zn is 100 mg/L vs Cr 10 mg/L

    dil_mat = build_standard_mix_matrix(batch, mix, {"S0": 0.0, "S1": 1000.0}, mode="dilution")
    assert dil_mat["S1"]["Cr52"] == pytest.approx(10.0)  # 10 mg/L * 1000 / 1000 = 10 ug/L
    assert dil_mat["S1"]["Zn66"] == pytest.approx(100.0)

    # Parse Agilent CAL.xlsx bytes into matrix
    assert bundle.cal_bytes is not None
    cal_mat_ag, istd_ag = parse_calibration_file_to_matrix(batch, bundle.cal_bytes, "CAL.xlsx")
    assert len(cal_mat_ag) == 5
    assert cal_mat_ag["S4"]["Cr52"] == pytest.approx(100.0)
    assert "Cr52" in istd_ag

    # Parse wide CSV calibration matrix
    csv_bytes = b"Analyte,S0,S1,S2,S3,S4\nCr,0,1,5,25,100\nPb208,0,0.5,2.5,12.5,50\n"
    cal_mat_csv, _ = parse_calibration_file_to_matrix(batch, csv_bytes, "cal_matrix.csv")
    assert cal_mat_csv["S2"]["Cr52"] == pytest.approx(5.0)
    assert cal_mat_csv["S4"]["Pb208"] == pytest.approx(50.0)


def test_generic_column_roles_df_roundtrip() -> None:
    raw_df = pd.DataFrame(
        {
            "Vial": ["BLK", "STD1"],
            "Cr": [10.0, 500.0],
            "Rh103": [50000.0, 49500.0],
            "Comment": ["ok", "ok"],
        }
    )
    roles_df = build_generic_column_roles_df(raw_df, meta_cols={"Vial"})
    role_map = dict(zip(roles_df["Column"], roles_df["Role"], strict=True))
    assert role_map["Cr"] == "Analyte"
    assert role_map["Rh103"] == "Analyte"
    assert role_map["Comment"] == "Ignore"

    # Promote Rh103 to ISTD
    roles_df.loc[roles_df["Column"] == "Rh103", "Role"] = "ISTD"
    analytes, istds = extract_generic_column_roles_from_df(roles_df)
    assert analytes == ["Cr"]
    assert istds == ["Rh103"]


def test_auto_assign_best_istds() -> None:
    from icptools.models import Analyte, Batch

    b = Batch("AutoISTD")
    # Bare-element headers (mass == 0) rely on standard atomic mass fallback
    b.add_analyte(Analyte("Na", "Na", 0))
    b.add_analyte(Analyte("Ag", "Ag", 0))
    b.add_analyte(Analyte("Pb", "Pb", 0))
    b.add_analyte(Analyte("Sc", "Sc", 0, is_internal_standard=True))
    b.add_analyte(Analyte("Rh", "Rh", 0, is_internal_standard=True))
    b.add_analyte(Analyte("Bi", "Bi", 0, is_internal_standard=True))
    # Gas-mode preference overrides closer mass in another gas mode
    b.add_analyte(Analyte("Fe56_He", "Fe", 56, gas_mode="He"))
    b.add_analyte(Analyte("Sc45_NoGas", "Sc", 45, is_internal_standard=True, gas_mode="No Gas"))
    b.add_analyte(Analyte("Ge72_He", "Ge", 72, is_internal_standard=True, gas_mode="He"))

    assigned = auto_assign_best_istds(b)
    assert assigned["Na"] == "Sc"
    assert assigned["Ag"] == "Rh"
    assert assigned["Pb"] == "Bi"
    assert assigned["Fe56_He"] == "Ge72_He"

    b_empty = Batch("NoISTD")
    b_empty.add_analyte(Analyte("Cr52", "Cr", 52))
    assert auto_assign_best_istds(b_empty) == {}


def test_minimal_override_diffing_istd_none_and_wash_detection() -> None:
    from icptools.models import Sample, SampleType
    from icptools.reporting import is_wash_sample

    bundle = build_demo_dataset("soil_digestion")
    base_batch = load_batch_from_bytes(
        bundle.counts_bytes,
        bundle.counts_name,
        parser_mode=bundle.recipe.parser_mode,
        cal_bytes=bundle.cal_bytes,
        prep_bytes=bundle.prep_bytes,
        prep_name=bundle.prep_name,
    )
    # Untouched table emits 0 overrides when base_batch is supplied
    editor_df = build_samples_editor_df(base_batch)
    excl_ids, overrides = extract_sample_overrides_from_df(base_batch, editor_df, base_batch=base_batch)
    assert excl_ids == []
    assert overrides == []

    # Single edit emits only that sample and only changed fields
    editor_df.loc[editor_df["Sample ID"] == "26-002", "Client Name"] = "ONLY_THIS"
    excl_ids2, overrides2 = extract_sample_overrides_from_df(base_batch, editor_df, base_batch=base_batch)
    assert excl_ids2 == []
    assert len(overrides2) == 1
    assert overrides2[0].sample_id == "26-002"
    assert overrides2[0].client_name == "ONLY_THIS"
    assert overrides2[0].mass is None
    assert overrides2[0].dilution_factor is None

    # Assigned ISTD == "(None)" emits empty-string sentinel for explicit unassignment
    method_df = pd.DataFrame(
        [
            {
                "Analyte": "Cr52",
                "Element": "Cr",
                "Gas Mode": "He",
                "Assigned ISTD": "(None)",
                "Weighting": "(default)",
                "LoQ (ug/L)": 0.2,
            }
        ]
    )
    is_map, _, _ = extract_analyte_method_from_df(method_df)
    assert is_map == {"Cr52": ""}

    # Wash sample detection across English & Spanish labels
    for label in ("Lavado HNO3", "WASH_01", "Acid Rinse", "Enjuague 2%", "Acid Blank"):
        assert is_wash_sample(Sample("s1", SampleType.UNKNOWN, sample_name=label))
    assert not is_wash_sample(Sample("s2", SampleType.UNKNOWN, sample_name="RIVER_01"))


def test_p1_merge_matrix_lowest_loq_bulk_prep_qc_targets_and_scoping() -> None:
    from icptools.app.helpers import (
        apply_bulk_prep_to_df,
        auto_exclude_washes_in_df,
        build_qc_targets_df,
        extract_qc_targets_from_df,
        merge_calibration_matrices,
        merge_qc_targets_into_overrides,
        populate_qc_targets_from_standard,
        suggest_loqs_from_lowest_std,
    )
    from icptools.profiles.recipe import RunRecipe, SampleOverride

    # 1. Merge-mode calibration matrix preserves piecewise Hg vials when adding Certipur VI
    existing = {"Hg_0": {"Hg201": 0.0}, "Hg_1": {"Hg201": 1.0}, "S1": {"Cr52": 1.0}}
    incoming = {"S1": {"Cr52": 5.0, "Pb208": 5.0}, "S2": {"Cr52": 50.0, "Pb208": 50.0}}
    merged_ow = merge_calibration_matrices(existing, incoming, mode="merge_overwrite")
    assert merged_ow["Hg_1"] == {"Hg201": 1.0}
    assert merged_ow["S1"]["Cr52"] == pytest.approx(5.0)
    assert merged_ow["S2"]["Pb208"] == pytest.approx(50.0)
    merged_keep = merge_calibration_matrices(existing, incoming, mode="merge_keep")
    assert merged_keep["S1"]["Cr52"] == pytest.approx(1.0)
    assert merged_keep["S1"]["Pb208"] == pytest.approx(5.0)
    replaced = merge_calibration_matrices(existing, incoming, mode="replace")
    assert "Hg_1" not in replaced

    # 2. Lowest-standard LoQ + bulk prep + auto-exclude washes
    w_bundle = build_demo_dataset("water_split_dilution")
    w_batch = load_batch_from_bytes(w_bundle.counts_bytes, w_bundle.counts_name, cal_bytes=w_bundle.cal_bytes)
    low_loqs = suggest_loqs_from_lowest_std(w_batch)
    assert low_loqs["Na23"] == pytest.approx(50.0)
    assert low_loqs["Cr52"] == pytest.approx(1.0)

    ed_df = build_samples_editor_df(w_batch)
    washed_df, n_wash = auto_exclude_washes_in_df(w_batch, ed_df)
    assert n_wash == 1
    bulk_df, n_upd = apply_bulk_prep_to_df(
        washed_df, sample_type_filter="UNK", name_contains="RIVER", prep_group="RIVER_JOB", dilution_factor=5.0
    )
    assert n_upd == 4  # RIVER_01 ALPHA & BETA (1x + 100x)
    assert set(bulk_df.loc[bulk_df["Sample ID"].str.contains("RIVER"), "Prep Group"]) == {"RIVER_JOB"}

    # 3. QC targets editor, standard-copy shortcut, and preservation across Tab 1 edits
    s_bundle = build_demo_dataset("soil_digestion")
    s_base = load_batch_from_bytes(
        s_bundle.counts_bytes,
        s_bundle.counts_name,
        cal_bytes=s_bundle.cal_bytes,
        prep_bytes=s_bundle.prep_bytes,
        prep_name=s_bundle.prep_name,
    )
    s_batch = load_batch_from_bytes(
        s_bundle.counts_bytes,
        s_bundle.counts_name,
        cal_bytes=s_bundle.cal_bytes,
        prep_bytes=s_bundle.prep_bytes,
        prep_name=s_bundle.prep_name,
    )
    s_proc = s_bundle.recipe.apply_to_batch(s_batch, process=True)
    qc_df = build_qc_targets_df(s_batch)
    assert list(qc_df["Sample ID"]) == ["CRM_SOIL"]
    pop = populate_qc_targets_from_standard(s_batch, ["CRM_SOIL"], "S3")
    assert pop["CRM_SOIL"]["Cr52"] == pytest.approx(25.0)
    merged_ovs = merge_qc_targets_into_overrides(s_bundle.recipe.sample_overrides, pop, {})
    exp_map, spk_map = extract_qc_targets_from_df(
        s_batch,
        pd.DataFrame([{"Sample ID": "CRM_SOIL", "Type": "QC", "Parent ID": "", "Cr52": 25.0, "Cu63": 25.0}]),
    )
    assert exp_map["CRM_SOIL"]["Cr52"] == pytest.approx(25.0)
    assert spk_map == {}

    # Tab 1 sample edit preserves Tab 4 QC targets!
    s_ed = build_samples_editor_df(s_batch)
    _, preserved_ovs = extract_sample_overrides_from_df(s_batch, s_ed, base_batch=s_base, existing_overrides=merged_ovs)
    crm_ov = next(o for o in preserved_ovs if o.sample_id == "CRM_SOIL")
    assert crm_ov.expected_concentrations["Cr52"] == pytest.approx(25.0)

    # 4. Prep group & analyte scoping in preview, Excel, and HTML
    s_batch.get_sample("26-003").prep_group = "OTHER_JOB"
    s_batch.get_sample("26-004").prep_group = "OTHER_JOB"
    prev = build_client_preview_df(
        s_batch, s_proc, analytes=["Cr52"], prep_groups=["OTHER_JOB"], instrument_loqs={"Cr52": 0.5}
    )
    assert list(prev["Sample"]) == ["SOIL_SOUTH_03", "SOIL_SOUTH_04"]
    assert "Cr (mg/kg)" in prev.columns and "Pb (mg/kg)" not in prev.columns

    scoped_recipe = RunRecipe(
        batch_name="ScopedSoil",
        analytes=["Cr52"],
        prep_groups=["OTHER_JOB"],
        sample_overrides=[SampleOverride(sample_id="26-003", client_name="SOIL_SOUTH_03")],
    )
    _, xlsx_b = export_workbook_bytes(s_batch, scoped_recipe)
    wb_s = openpyxl.load_workbook(io.BytesIO(xlsx_b), data_only=False)
    ws_s = wb_s["Analytical_Report"]
    all_cells = [str(ws_s.cell(r, 1).value or "") for r in range(1, ws_s.max_row + 1)]
    assert "SOIL_SOUTH_03" in all_cells and "SOIL_NORTH_01" not in all_cells
    _, html_b = export_html_bytes(s_batch, s_proc, scoped_recipe, offline=False)
    html_txt = html_b.decode("utf-8")
    results_sec = html_txt.split('id="results"', 1)[1].split("</section>", 1)[0]
    assert "SOIL_SOUTH_03" in results_sec and "SOIL_NORTH_01" not in results_sec


def test_p2_multiline_interference_comparison_and_preferred_lines() -> None:
    from icptools.app.helpers import apply_preferred_lines, build_line_comparison_df, get_multiline_elements
    from icptools.models import Analyte, Batch, Sample, SampleType
    from icptools.pipeline import Processor

    b = Batch("MultiLineTest")
    b.add_analyte(Analyte("Fe56_NoGas", "Fe", 56, gas_mode="No Gas"))
    b.add_analyte(Analyte("Fe56_He", "Fe", 56, gas_mode="He"))
    b.add_analyte(Analyte("Cr52", "Cr", 52, gas_mode="He"))
    b.add_analyte(Analyte("Sc45", "Sc", 45, is_internal_standard=True, gas_mode="He"))
    b.analyte_to_is = {"Fe56_NoGas": "Sc45", "Fe56_He": "Sc45", "Cr52": "Sc45"}

    u1 = Sample("S_INTERF", SampleType.UNKNOWN, acq_datetime="2026-06-15 11:00:00")
    u1.instrument_concentrations = {"Fe56_NoGas": 90.0, "Fe56_He": 45.0, "Cr52": 10.0}
    u2 = Sample("S_CLEAN", SampleType.UNKNOWN, acq_datetime="2026-06-15 11:05:00")
    u2.instrument_concentrations = {"Fe56_NoGas": 51.0, "Fe56_He": 50.0, "Cr52": 10.0}
    b.add_sample(u1)
    b.add_sample(u2)
    proc = Processor(b)

    ml = get_multiline_elements(b)
    assert ml == {"Fe": ["Fe56_NoGas", "Fe56_He"]}

    comp_df = build_line_comparison_df(b, proc, max_diff_pct=15.0)
    assert len(comp_df) == 2
    by_sample = comp_df.set_index("Sample")
    assert by_sample.loc["S_INTERF", "Status"] == "INTERFERENCE?"
    assert by_sample.loc["S_CLEAN", "Status"] == "OK"

    preferred = apply_preferred_lines(b, {"Fe": "Fe56_He"})
    assert preferred == ["Fe56_He", "Cr52"]

    ed_df = build_samples_editor_df(b)
    assert "Acq. Date-Time" in ed_df.columns
    assert list(ed_df["Acq. Date-Time"]) == ["2026-06-15 11:00:00", "2026-06-15 11:05:00"]
