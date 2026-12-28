"""Tests for standalone interactive Plotly/Jinja2 HTML reporting."""

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from icptools import (
    Analyte,
    Batch,
    Processor,
    Sample,
    SampleMatrix,
    SampleType,
    build_calibration_figure,
    build_istd_stability_figure,
    build_qc_summary_figure,
    export_html_report,
    export_html_report_bytes,
    render_html_report,
)


def _build_html_test_batch() -> tuple[Batch, Processor]:
    batch = Batch(name="HTMLReportBatch")
    batch.add_analyte(Analyte("Rh103", "Rh", 103, is_internal_standard=True))
    batch.add_analyte(Analyte("Pb208", "Pb", 208), internal_standard_name="Rh103")

    is_cps = 50000.0
    for lvl in (0.0, 5.0, 25.0, 100.0):
        batch.add_sample(
            Sample(
                f"S{int(lvl)}",
                SampleType.BLANK if lvl == 0.0 else SampleType.STANDARD,
                known_concentrations={"Pb208": lvl},
                raw_intensities={"Rh103": is_cps, "Pb208": (0.05 * lvl + 0.002) * is_cps},
            )
        )
    batch.add_sample(
        Sample(
            "BELOW_LOQ",
            SampleType.UNKNOWN,
            matrix=SampleMatrix.LIQUID,
            raw_intensities={"Rh103": is_cps, "Pb208": 0.003 * is_cps},
        )
    )
    batch.add_sample(
        Sample(
            "OVER_RANGE",
            SampleType.UNKNOWN,
            matrix=SampleMatrix.LIQUID,
            raw_intensities={"Rh103": is_cps * 0.60, "Pb208": 7.0 * is_cps},  # over max std + low ISTD
        )
    )
    batch.add_sample(
        Sample(
            "CCV_25",
            SampleType.QC,
            expected_concentrations={"Pb208": 25.0},
            raw_intensities={"Rh103": is_cps, "Pb208": (0.05 * 25.2 + 0.002) * is_cps},
        )
    )
    proc = Processor(batch, weighting="blank_offset")
    proc.process()
    return batch, proc


def test_plotly_figure_builders_and_empty_guards() -> None:
    batch, proc = _build_html_test_batch()
    cal_fig = build_calibration_figure(proc, "Pb208")
    istd_fig = build_istd_stability_figure(batch)
    qc_fig = build_qc_summary_figure(
        pd.DataFrame([{"QC Type": "CCV", "Status": "PASS"}, {"QC Type": "ISTD", "Status": "FAIL"}])
    )
    assert isinstance(cal_fig, go.Figure) and len(cal_fig.data) >= 2
    assert isinstance(istd_fig, go.Figure) and len(istd_fig.data) >= 1
    assert isinstance(qc_fig, go.Figure) and len(qc_fig.data) == 2

    # Empty / missing edge cases
    empty_batch = Batch(name="Empty")
    empty_proc = Processor(empty_batch)
    assert isinstance(build_calibration_figure(empty_proc, "Missing"), go.Figure)
    assert isinstance(build_istd_stability_figure(empty_batch), go.Figure)
    assert isinstance(build_qc_summary_figure(pd.DataFrame()), go.Figure)


def test_render_html_online_and_offline(tmp_path: Path) -> None:
    batch, proc = _build_html_test_batch()

    html_online = render_html_report(
        batch,
        proc,
        report_title="River Monitoring HTML",
        lab_name="Trace Metals Lab",
        instrument_loqs={"Pb208": 0.5},
        notes="Checked carryover on OVER_RANGE.",
        offline=False,
    )
    assert "cdn.plot.ly" in html_online
    assert "River Monitoring HTML" in html_online
    assert "Trace Metals Lab" in html_online
    assert "Checked carryover on OVER_RANGE." in html_online
    assert "&lt; 0.50" in html_online
    assert "PASS" in html_online
    assert "SAMPLE_OVER_RANGE" in html_online

    html_offline = render_html_report(batch, proc, offline=True)
    assert '<script src="https://cdn.plot.ly/' not in html_offline
    assert len(html_offline) > 500_000

    out_path = tmp_path / "report.html"
    export_html_report(batch, proc, out_path, report_title="Saved HTML", offline=False)
    assert out_path.exists()
    raw_bytes = export_html_report_bytes(batch, proc, report_title="Saved HTML", offline=False)
    assert b"Saved HTML" in raw_bytes


def test_html_custom_qc_limits_and_streamlit_theme() -> None:
    from icptools import QCLimits

    batch, proc = _build_html_test_batch()
    # CCV_25 recovers ~100.8% -> PASS under default (90-110%), FAIL under tight (99.5-100.5%)
    tight = QCLimits(ccv=(99.5, 100.5), min_r2=0.999)
    html_tight = render_html_report(batch, proc, qc_limits=tight, offline=False)
    assert "Threshold R² ≥ 0.999" in html_tight
    assert "100–100%" in html_tight or "99.5" in html_tight or "100–101%" in html_tight
    assert "FAIL" in html_tight

    # streamlit_theme=True omits hardcoded dark font color & plotly_white template
    cal_st = build_calibration_figure(proc, "Pb208", streamlit_theme=True)
    istd_st = build_istd_stability_figure(batch, streamlit_theme=True)
    qc_st = build_qc_summary_figure(pd.DataFrame([{"QC Type": "CCV", "Status": "PASS"}]), streamlit_theme=True)
    for fig in (cal_st, istd_st, qc_st):
        assert fig.layout.font.color is None
        assert fig.layout.template.layout.paper_bgcolor is None


def test_calibration_log_scale_unknown_overlay_and_line_comparison_figure() -> None:
    from icptools import build_line_comparison_figure

    batch, proc = _build_html_test_batch()
    fig_log = build_calibration_figure(
        proc, "Pb208", streamlit_theme=True, log_scale=True, show_unknowns=True, batch=batch
    )
    assert fig_log.layout.xaxis.type == "log"
    assert fig_log.layout.yaxis.type == "log"
    trace_names = [t.name for t in fig_log.data]
    assert "Unknowns" in trace_names

    # Multi-line comparison figure
    b_ml = Batch("MultiLineFig")
    b_ml.add_analyte(Analyte("Fe56_He", "Fe", 56, gas_mode="He"))
    b_ml.add_analyte(Analyte("Fe56_NoGas", "Fe", 56, gas_mode="No Gas"))
    u = Sample("U1", SampleType.UNKNOWN)
    u.instrument_concentrations = {"Fe56_He": 45.0, "Fe56_NoGas": 88.0}
    b_ml.add_sample(u)
    fig_ml = build_line_comparison_figure(b_ml, "Fe", streamlit_theme=True)
    assert isinstance(fig_ml, go.Figure)
    assert len(fig_ml.data) == 2
