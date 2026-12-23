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
    build_calibration_points_df,
    build_client_preview_df,
    build_demo_dataset,
    build_samples_editor_df,
    evaluate_calibration_cue,
    evaluate_istd_cue,
    evaluate_overrange_cue,
    export_html_bytes,
    export_script_text,
    export_workbook_bytes,
    extract_sample_overrides_from_df,
    load_batch_from_bytes,
    suggest_loqs_from_blanks,
)
from icptools.diagnostics import run_diagnostics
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
    editor_df.loc[editor_df["Sample ID"] == "26-001", "Excluded"] = True
    editor_df.loc[editor_df["Sample ID"] == "26-002", "Client Name"] = "RENAMED_SOIL"

    excl_ids, overrides = extract_sample_overrides_from_df(batch, editor_df)
    assert "26-001" in excl_ids
    ov_map = {o.sample_id: o for o in overrides}
    assert ov_map["26-002"].client_name == "RENAMED_SOIL"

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
