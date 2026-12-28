"""Standalone interactive HTML reporting using Plotly and Jinja2 (Cobalt/Navy Light/Dark theme)."""

import base64
import importlib.resources
import io
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from jinja2 import BaseLoader, Environment, select_autoescape
from PIL import Image
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from .diagnostics import run_diagnostics
from .models import Batch, SampleMatrix, SampleType
from .pipeline import Processor
from .qc import get_qc_summary
from .reporting import _get_loq_format_and_decimals

_PALETTE: Tuple[str, ...] = (
    "#1D4ED8",
    "#059669",
    "#7C3AED",
    "#D97706",
    "#0284C7",
    "#DC2626",
    "#64748B",
)


def _apply_theme(fig: go.Figure, title: str, height: int = 360, *, streamlit_theme: bool = False) -> go.Figure:
    font_cfg: Dict[str, Any] = {
        "family": 'Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
        "size": 12,
    }
    if not streamlit_theme:
        font_cfg["color"] = "#0F172A"
    layout_kwargs: Dict[str, Any] = {
        "autosize": True,
        "height": height,
        "title": dict(text=title, font=dict(size=14)),
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": font_cfg,
        "margin": dict(l=56, r=24, t=54, b=48),
        "legend": dict(orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5, bgcolor="rgba(0,0,0,0)"),
        "hovermode": "closest",
    }
    if not streamlit_theme:
        layout_kwargs["template"] = "plotly_white"
    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(gridcolor="rgba(148, 163, 184, 0.28)", zerolinecolor="rgba(148, 163, 184, 0.45)")
    fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.28)", zerolinecolor="rgba(148, 163, 184, 0.45)")
    return fig


def _encode_logo_data_uri(logo_path: Optional[str]) -> Optional[str]:
    if not logo_path or not os.path.exists(logo_path):
        return None
    try:
        img: Image.Image = Image.open(logo_path)
        fmt = (img.format or "PNG").upper()
        img.thumbnail((320, 120))
        buf = io.BytesIO()
        if fmt == "PNG":
            img.save(buf, format="PNG")
            mime = "image/png"
        else:
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.save(buf, format="JPEG", quality=92)
            mime = "image/jpeg"
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return None


def build_calibration_figure(
    processor: Processor,
    analyte: str,
    max_re_pct: float = 15.0,
    *,
    streamlit_theme: bool = False,
    log_scale: bool = False,
    show_unknowns: bool = False,
    batch: Optional[Batch] = None,
) -> go.Figure:
    """Builds a 2-row Plotly figure showing the calibration curve and %RE residuals for one analyte."""
    model = processor.calibration_models.get(analyte)
    if model is None or not model.fit_successful or not model.x_values:
        fig = go.Figure()
        fig.add_annotation(text=f"No calibration fit available for {analyte}", showarrow=False, font=dict(size=13))
        return _apply_theme(fig, f"{analyte} Calibration", height=320, streamlit_theme=streamlit_theme)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.10,
        row_heights=[0.66, 0.34],
        subplot_titles=(
            f"{analyte} ({model.weighting}) · R² = {model.r_squared:.5f}",
            "Back-Calculated %RE",
        ),
    )

    x_arr = np.array(model.x_values, dtype=float)
    y_arr = np.array(model.y_values, dtype=float)
    std_labels = list(model.standard_ids)
    if log_scale:
        pos_mask = (x_arr > 0.0) & (y_arr > 0.0)
        x_plot = x_arr[pos_mask]
        y_plot = y_arr[pos_mask]
        std_labels_plot = [sid for sid, ok in zip(std_labels, pos_mask.tolist(), strict=True) if ok]
        if len(x_plot) > 0:
            x_min_pos = float(np.min(x_plot))
            x_max_pos = max(float(np.max(x_plot)), x_min_pos * 1.1)
            x_grid = np.geomspace(x_min_pos, x_max_pos, 80)
            y_grid = model.slope * x_grid + model.intercept
            valid_line = y_grid > 0.0
            x_line = x_grid[valid_line]
            y_line = y_grid[valid_line]
        else:
            x_line = np.array([], dtype=float)
            y_line = np.array([], dtype=float)
    else:
        x_plot = x_arr
        y_plot = y_arr
        std_labels_plot = std_labels
        x_line = np.linspace(0.0, max(float(np.max(x_arr)), 1.0), 80)
        y_line = model.slope * x_line + model.intercept

    fig.add_trace(
        go.Scatter(
            x=x_line,
            y=y_line,
            mode="lines",
            name="Fitted line",
            line=dict(color="#1D4ED8", width=2),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=x_plot,
            y=y_plot,
            mode="markers",
            name="Standards",
            text=std_labels_plot,
            hovertemplate="Std: %{text}<br>Nom: %{x:.3f} µg/L<br>Ratio: %{y:.5f}<extra></extra>",
            marker=dict(color="#059669", size=8, line=dict(color="#FFFFFF", width=1)),
        ),
        row=1,
        col=1,
    )

    if show_unknowns:
        src_batch = batch or processor.batch
        unk_x: List[float] = []
        unk_y: List[float] = []
        unk_lbl: List[str] = []
        unk_clr: List[str] = []
        for s in src_batch.samples:
            if s.excluded or s.sample_type != SampleType.UNKNOWN:
                continue
            if analyte not in s.instrument_concentrations or analyte not in s.is_corrected_intensities:
                continue
            c_val = float(s.instrument_concentrations[analyte])
            r_val = float(s.is_corrected_intensities[analyte])
            if np.isnan(c_val) or np.isnan(r_val):
                continue
            if log_scale and (c_val <= 0.0 or r_val <= 0.0):
                continue
            unk_x.append(c_val)
            unk_y.append(r_val)
            unk_lbl.append(s.display_name)
            is_over = bool(model.max_std_conc > 0.0 and c_val > model.max_std_conc)
            unk_clr.append("#D97706" if is_over else "#7C3AED")
        if unk_x:
            fig.add_trace(
                go.Scatter(
                    x=unk_x,
                    y=unk_y,
                    mode="markers",
                    name="Unknowns",
                    text=unk_lbl,
                    hovertemplate="Sample: %{text}<br>Calc: %{x:.3f} µg/L<br>Ratio: %{y:.5f}<extra>Unknown</extra>",
                    marker=dict(symbol="diamond", color=unk_clr, size=8, line=dict(color="#FFFFFF", width=1)),
                ),
                row=1,
                col=1,
            )

    re_x: List[float] = []
    re_y: List[float] = []
    re_labels: List[str] = []
    for sid, x_val in zip(model.standard_ids, model.x_values, strict=True):
        re_val = model.pct_re.get(sid)
        if re_val is not None and (not log_scale or x_val > 0.0):
            re_x.append(x_val)
            re_y.append(re_val)
            re_labels.append(sid)

    if re_x:
        colors = ["#DC2626" if abs(v) > max_re_pct else "#1D4ED8" for v in re_y]
        fig.add_hline(y=0.0, line_dash="solid", line_color="#64748B", line_width=1, row=2, col=1)
        fig.add_hline(y=max_re_pct, line_dash="dash", line_color="#D97706", line_width=1, row=2, col=1)
        fig.add_hline(y=-max_re_pct, line_dash="dash", line_color="#D97706", line_width=1, row=2, col=1)
        fig.add_trace(
            go.Scatter(
                x=re_x,
                y=re_y,
                mode="markers+lines",
                name="%RE",
                text=re_labels,
                hovertemplate="Std: %{text}<br>Nom: %{x:.3f} µg/L<br>%RE: %{y:+.2f}%<extra></extra>",
                line=dict(color="rgba(29, 78, 216, 0.35)", width=1),
                marker=dict(color=colors, size=7),
            ),
            row=2,
            col=1,
        )

    if log_scale:
        fig.update_xaxes(type="log", row=1, col=1)
        fig.update_yaxes(type="log", row=1, col=1)
        fig.update_xaxes(type="log", row=2, col=1)

    fig.update_yaxes(title_text="IS Ratio", row=1, col=1)
    fig.update_yaxes(title_text="%RE", row=2, col=1)
    fig.update_xaxes(title_text="Nominal Conc (µg/L)", row=2, col=1)
    _apply_theme(fig, f"{analyte} Calibration & Residuals", height=410, streamlit_theme=streamlit_theme)
    fig.update_layout(showlegend=show_unknowns, margin=dict(l=60, r=24, t=58, b=48))
    return fig


def build_istd_stability_figure(
    batch: Batch,
    is_limits: Tuple[float, float] = (70.0, 120.0),
    *,
    streamlit_theme: bool = False,
) -> go.Figure:
    """Builds a Plotly chart of % Internal Standard recovery across injection sequence order."""
    active_samples = [s for s in batch.samples if not s.excluded]
    istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
    fig = go.Figure()

    if not active_samples or not istd_names:
        fig.add_annotation(text="No internal standard recovery data available", showarrow=False, font=dict(size=13))
        return _apply_theme(fig, "Internal Standard Stability", height=320, streamlit_theme=streamlit_theme)

    is_low, is_high = is_limits
    fig.add_hrect(
        y0=is_low,
        y1=is_high,
        fillcolor="rgba(5, 150, 105, 0.09)",
        line_width=0,
        annotation_text=f"Acceptable ({is_low:.0f}–{is_high:.0f}%)",
        annotation_position="top left",
    )
    fig.add_hline(y=100.0, line_dash="dot", line_color="#64748B", line_width=1)
    fig.add_hline(y=is_low, line_dash="dash", line_color="#D97706", line_width=1)
    fig.add_hline(y=is_high, line_dash="dash", line_color="#D97706", line_width=1)

    seq_idx = list(range(1, len(active_samples) + 1))
    labels = [
        f"{s.display_name}<br>Acq: {s.acq_datetime}" if s.acq_datetime else s.display_name for s in active_samples
    ]
    for i, is_name in enumerate(istd_names):
        vals = [s.is_recovery.get(is_name, np.nan) for s in active_samples]
        fig.add_trace(
            go.Scatter(
                x=seq_idx,
                y=vals,
                mode="lines+markers",
                name=is_name,
                text=labels,
                hovertemplate="%{text}<br>Seq #%{x}<br>Recovery: %{y:.1f}%<extra>" + is_name + "</extra>",
                line=dict(color=_PALETTE[i % len(_PALETTE)], width=2),
                marker=dict(size=6),
            )
        )

    fig.update_xaxes(title_text="Injection Sequence Order")
    fig.update_yaxes(title_text="ISTD Recovery (%)")
    return _apply_theme(
        fig,
        "Internal Standard % Recovery vs. Sequence Order",
        height=360,
        streamlit_theme=streamlit_theme,
    )


def build_line_comparison_figure(
    batch: Batch,
    element: str,
    *,
    streamlit_theme: bool = False,
) -> go.Figure:
    """Grouped bar chart comparing calibrated concentrations across multiple isotopes/wavelengths of ``element``."""
    lines = [
        name
        for name, a in batch.analytes.items()
        if not a.is_internal_standard and a.element.lower() == element.lower()
    ]
    unknowns = [s for s in batch.samples if not s.excluded and s.sample_type == SampleType.UNKNOWN]
    fig = go.Figure()
    if len(lines) < 2 or not unknowns:
        fig.add_annotation(
            text=f"Need ≥ 2 lines and active unknown samples to compare {element}",
            showarrow=False,
            font=dict(size=13),
        )
        return _apply_theme(fig, f"{element} Multi-Line Comparison", height=320, streamlit_theme=streamlit_theme)

    x_labels = [s.display_name for s in unknowns]
    for idx, line in enumerate(lines):
        y_vals = [float(s.instrument_concentrations.get(line, np.nan)) for s in unknowns]
        fig.add_trace(
            go.Bar(
                x=x_labels,
                y=y_vals,
                name=line,
                marker_color=_PALETTE[idx % len(_PALETTE)],
                hovertemplate="%{x}<br>" + line + ": %{y:.3f} µg/L<extra></extra>",
            )
        )
    fig.update_layout(barmode="group")
    fig.update_yaxes(title_text="Instrument Conc (µg/L)")
    return _apply_theme(
        fig,
        f"{element} Isotope / Wavelength Comparison",
        height=340,
        streamlit_theme=streamlit_theme,
    )


def build_qc_summary_figure(qc_df: pd.DataFrame, *, streamlit_theme: bool = False) -> go.Figure:
    """Builds a summary bar chart of QA/QC PASS vs. FAIL counts grouped by QC Type."""
    fig = go.Figure()
    if qc_df.empty or "QC Type" not in qc_df.columns or "Status" not in qc_df.columns:
        fig.add_annotation(text="No QA/QC checks evaluated", showarrow=False, font=dict(size=13))
        return _apply_theme(fig, "QA/QC Summary", height=280, streamlit_theme=streamlit_theme)

    qc_types = list(dict.fromkeys(qc_df["QC Type"].astype(str).tolist()))
    pass_counts = [int(((qc_df["QC Type"] == qt) & (qc_df["Status"] == "PASS")).sum()) for qt in qc_types]
    fail_counts = [int(((qc_df["QC Type"] == qt) & (qc_df["Status"] != "PASS")).sum()) for qt in qc_types]

    fig.add_trace(go.Bar(x=qc_types, y=pass_counts, name="PASS", marker_color="#059669"))
    fig.add_trace(go.Bar(x=qc_types, y=fail_counts, name="FAIL", marker_color="#DC2626"))
    fig.update_layout(barmode="stack")
    fig.update_yaxes(title_text="Evaluations")
    return _apply_theme(fig, "QA/QC Evaluation Breakdown", height=300, streamlit_theme=streamlit_theme)


def render_html_report(
    batch: Batch,
    processor: Processor,
    *,
    report_title: Optional[str] = None,
    lab_name: str = "ICP-MS / ICP-OES Laboratory",
    logo_path: Optional[str] = None,
    instrument_loqs: Optional[Dict[str, float]] = None,
    unit: Optional[str] = None,
    analytes: Optional[List[str]] = None,
    samples: Optional[List[str]] = None,
    is_limits: Tuple[float, float] = (70.0, 120.0),
    qc_limits: Optional[Any] = None,
    notes: Optional[str] = None,
    offline: bool = False,
) -> str:
    """Renders a standalone interactive HTML companion report for an ICP-MS/OES batch."""
    eff_is: Tuple[float, float] = tuple(qc_limits.is_recovery) if qc_limits is not None else is_limits
    eff_ccv: Tuple[float, float] = tuple(qc_limits.ccv) if qc_limits is not None else (90.0, 110.0)
    eff_crm: Tuple[float, float] = tuple(qc_limits.crm) if qc_limits is not None else (80.0, 120.0)
    eff_spike: Tuple[float, float] = tuple(qc_limits.spike) if qc_limits is not None else (75.0, 125.0)
    eff_rpd: float = float(qc_limits.dup_rpd_max) if qc_limits is not None else 20.0
    eff_min_r2: float = float(qc_limits.min_r2) if qc_limits is not None else 0.995
    eff_max_rsd: float = float(qc_limits.max_rsd_pct) if qc_limits is not None else 10.0
    eff_max_re: float = float(qc_limits.max_cal_re_pct) if qc_limits is not None else 15.0
    eff_max_low_re: float = float(qc_limits.max_low_std_re_pct) if qc_limits is not None else 20.0

    loq_dict = instrument_loqs or {}
    target_analytes = (
        [a for a in analytes if a in batch.analytes]
        if analytes
        else [name for name, a in batch.analytes.items() if not a.is_internal_standard]
    )

    active_samples = [s for s in batch.samples if not s.excluded]
    excluded_count = sum(1 for s in batch.samples if s.excluded)
    allowed_ids = set(samples) if samples is not None else None
    unknowns = [
        s
        for s in active_samples
        if s.sample_type == SampleType.UNKNOWN and (allowed_ids is None or s.sample_id in allowed_ids)
    ]
    has_solid = any(s.matrix == SampleMatrix.SOLID for s in unknowns)
    has_film = any(s.matrix == SampleMatrix.FILM for s in unknowns)
    unit_label = unit or ("mg/kg" if has_solid else ("ug" if has_film else "ug/L"))
    liq_scale = 0.001 if unit_label == "mg/L" else 1.0
    solid_scale = 0.001 if unit_label == "g/kg" else (0.0001 if unit_label == "% w/w" else 1.0)
    film_scale = 0.001 if unit_label == "mg" else 1.0

    # Client rows with dynamic LoQ qualification and over-range flagging
    client_rows: List[Dict[str, Any]] = []
    for s in unknowns:
        cells: List[Dict[str, Any]] = []
        for a in target_analytes:
            inst_loq = float(loq_dict.get(a, 0.1))
            fmt_str, dec = _get_loq_format_and_decimals(inst_loq)
            if s.matrix == SampleMatrix.SOLID:
                s_loq = ((inst_loq * (s.final_volume / 1000.0) * s.dilution_factor) / s.dry_mass) * solid_scale
                val = s.final_concentrations.get(a, float("nan")) * solid_scale
            elif s.matrix == SampleMatrix.FILM:
                s_loq = (inst_loq * (s.final_volume / 1000.0) * s.dilution_factor) * film_scale
                val = s.final_concentrations.get(a, float("nan")) * film_scale
            else:
                s_loq = inst_loq * s.dilution_factor * liq_scale
                val = s.final_concentrations.get(a, float("nan")) * liq_scale

            model = processor.calibration_models.get(a)
            inst_c = s.instrument_concentrations.get(a, 0.0)
            over_range = bool(
                model and model.fit_successful and model.max_std_conc > 0.0 and inst_c > model.max_std_conc
            )
            below_loq = bool(np.isnan(val) or val < s_loq)
            display = f"< {s_loq:.{dec}f}" if below_loq else f"{val:.{dec}f}"
            _ = fmt_str
            cells.append({"display": display, "below_loq": below_loq, "over_range": over_range})
        client_rows.append({"label": s.display_name, "matrix": s.matrix.value, "df": s.dilution_factor, "cells": cells})

    # Calibration summary & plots
    cal_rows: List[Dict[str, Any]] = []
    cal_plots: List[str] = []
    cal_pass = 0
    for a in target_analytes:
        m = processor.calibration_models.get(a)
        if m is None:
            continue
        abs_res = [abs(v) for v in m.pct_re.values() if v is not None]
        max_re = f"{max(abs_res):.1f}%" if abs_res else "—"
        passed = bool(m.fit_successful and m.r_squared >= eff_min_r2)
        if passed:
            cal_pass += 1
        cal_rows.append(
            {
                "analyte": a,
                "weighting": m.weighting,
                "n_points": m.n_points,
                "slope": f"{m.slope:.6f}" if m.fit_successful else "—",
                "intercept": f"{m.intercept:.6f}" if m.fit_successful else "—",
                "r2": f"{m.r_squared:.5f}" if m.fit_successful else "—",
                "max_std": f"{m.max_std_conc:.2f}" if m.fit_successful else "—",
                "bec": f"{m.bec:.3f}" if m.bec is not None else "—",
                "max_re": max_re,
                "passed": passed,
            }
        )
        fig = build_calibration_figure(processor, a, max_re_pct=eff_max_re)
        cal_plots.append(pio.to_html(fig, full_html=False, include_plotlyjs=False, config={"responsive": True}))

    # ISTD stability plot
    istd_fig = build_istd_stability_figure(batch, is_limits=eff_is)
    istd_plot = pio.to_html(istd_fig, full_html=False, include_plotlyjs=False, config={"responsive": True})

    # QA/QC
    qc_df = get_qc_summary(
        batch,
        is_limits=eff_is,
        ccv_limits=eff_ccv,
        crm_limits=eff_crm,
        spike_limits=eff_spike,
        dup_rpd_max=eff_rpd,
    )
    qc_fig = build_qc_summary_figure(qc_df)
    qc_plot = pio.to_html(qc_fig, full_html=False, include_plotlyjs=False, config={"responsive": True})
    qc_rows: List[Dict[str, str]] = []
    qc_pass = 0
    for _, r in qc_df.iterrows():
        status = str(r["Status"])
        if status == "PASS":
            qc_pass += 1
        tgt = r["Target"]
        qc_rows.append(
            {
                "sample_id": str(r["Sample ID"]),
                "qc_type": str(r["QC Type"]),
                "parameter": str(r["Parameter"]),
                "found": f"{float(r['Found']):.2f}",
                "target": f"{float(tgt):.2f}" if pd.notna(tgt) else "—",
                "rec": f"{float(r['% Rec / RPD']):.1f}%",
                "limits": f"{float(r['Lower Limit']):.0f}–{float(r['Upper Limit']):.0f}%",
                "status": status,
                "details": str(r["Details"]),
            }
        )
    qc_total = len(qc_rows)
    qc_pass_rate = f"{(qc_pass / qc_total) * 100:.1f}%" if qc_total > 0 else "N/A"

    # Diagnostics
    alerts = run_diagnostics(
        batch,
        processor,
        is_limits=eff_is,
        max_rsd_pct=eff_max_rsd,
        min_r2=eff_min_r2,
        max_cal_re_pct=eff_max_re,
        max_low_std_re_pct=eff_max_low_re,
        instrument_loqs=loq_dict or None,
    )
    alert_rows = [
        {
            "severity": a.severity.upper(),
            "category": a.category,
            "code": a.code,
            "sample_id": a.sample_id or "—",
            "analyte": a.analyte or "—",
            "message": a.message,
        }
        for a in alerts
    ]

    kpis = {
        "active_samples": len(active_samples),
        "excluded_samples": excluded_count,
        "n_analytes": len(target_analytes),
        "cal_pass": cal_pass,
        "qc_pass": qc_pass,
        "qc_total": qc_total,
        "qc_pass_rate": qc_pass_rate,
        "n_alerts": len(alerts),
        "n_errors": sum(1 for a in alerts if a.severity == "error"),
        "n_warnings": sum(1 for a in alerts if a.severity == "warning"),
    }

    template_text = importlib.resources.files("icptools").joinpath("templates/report.html").read_text(encoding="utf-8")
    env = Environment(loader=BaseLoader(), autoescape=select_autoescape(["html"]))
    template = env.from_string(template_text)

    return template.render(
        report_title=report_title or f"ICP-MS / ICP-OES Report — {batch.name}",
        lab_name=lab_name,
        logo_data_uri=_encode_logo_data_uri(logo_path),
        batch_name=batch.name,
        default_weighting=processor.weighting,
        min_r2=eff_min_r2,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        notes=notes.strip() if notes and notes.strip() else None,
        unit_label=unit_label,
        target_analytes=target_analytes,
        kpis=kpis,
        client_rows=client_rows,
        cal_rows=cal_rows,
        cal_plots=cal_plots,
        istd_plot=istd_plot,
        qc_plot=qc_plot,
        qc_rows=qc_rows,
        alert_rows=alert_rows,
        plotly_js_inline=get_plotlyjs() if offline else None,
    )


def export_html_report(
    batch: Batch,
    processor: Processor,
    output_path: Union[str, Path],
    **kwargs: Any,
) -> Path:
    """Renders and writes the standalone interactive HTML report to ``output_path``."""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    html_text = render_html_report(batch, processor, **kwargs)
    out_file.write_text(html_text, encoding="utf-8")
    return out_file


def export_html_report_bytes(
    batch: Batch,
    processor: Processor,
    **kwargs: Any,
) -> bytes:
    """Renders the standalone interactive HTML report to UTF-8 ``bytes``."""
    return render_html_report(batch, processor, **kwargs).encode("utf-8")
