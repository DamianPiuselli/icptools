"""Tab 5: Results, LoQ & Dilutions renderer."""

from typing import Any, Dict, List, Literal

import pandas as pd
import streamlit as st

from ...reporting_html import build_line_comparison_figure
from ..guidance import FIELD_HELP, REPORT_MODE_DESCRIPTIONS
from ..helpers import (
    apply_preferred_lines,
    build_client_preview_df,
    build_line_comparison_df,
    evaluate_overrange_cue,
    get_multiline_elements,
    suggest_loqs_from_blanks,
    suggest_loqs_from_lowest_std,
)
from ..state import df_has_unsaved_changes, render_cue, render_step_nav


def render_tab_results(batch: Any, proc: Any) -> None:
    if batch is None or proc is None:
        st.warning("Load and calibrate a batch first.")
    else:
        render_cue(evaluate_overrange_cue(batch, proc))
        quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]

        with st.container(border=True):
            st.subheader("Reporting mode & units")
            rm_opts: List[Literal["standard", "split_dilution", "multidilution"]] = [
                "standard",
                "split_dilution",
                "multidilution",
            ]
            cur_rm = st.session_state["report_mode"]
            sel_rm = st.selectbox(
                "Report mode",
                options=rm_opts,
                index=rm_opts.index(cur_rm) if cur_rm in rm_opts else 0,
                help=FIELD_HELP["report_mode"],
            )
            if sel_rm is not None:
                st.caption(REPORT_MODE_DESCRIPTIONS[sel_rm])
                if sel_rm != st.session_state["report_mode"]:
                    st.session_state["report_mode"] = sel_rm
                    st.rerun()

            if st.session_state["report_mode"] == "split_dilution":
                sc1, sc2 = st.columns(2)
                h_sel = sc1.multiselect(
                    "High-concentration analytes (diluted)",
                    options=quant_analytes,
                    default=[a for a in st.session_state["high_analytes"] if a in quant_analytes],
                )
                l_sel = sc2.multiselect(
                    "Low-concentration trace analytes (undiluted)",
                    options=quant_analytes,
                    default=[a for a in st.session_state["low_analytes"] if a in quant_analytes],
                )
                if h_sel != st.session_state["high_analytes"] or l_sel != st.session_state["low_analytes"]:
                    st.session_state["high_analytes"] = list(h_sel)
                    st.session_state["low_analytes"] = list(l_sel)
                    st.rerun()
            else:
                u_opts = ["Auto", "ug/L", "mg/L", "mg/kg", "g/kg", "% w/w", "ug", "mg"]
                cur_u = st.session_state["unit"] or "Auto"
                sel_u = st.selectbox("Output unit", options=u_opts, index=u_opts.index(cur_u) if cur_u in u_opts else 0)
                new_u = None if sel_u in (None, "Auto") else sel_u
                if new_u != st.session_state["unit"]:
                    st.session_state["unit"] = new_u
                    st.rerun()

            avail_prep_groups = sorted(
                {
                    str(s.prep_group).strip()
                    for s in batch.samples
                    if not s.excluded and s.prep_group and str(s.prep_group).strip()
                }
            )
            if st.session_state["report_mode"] != "split_dilution" or avail_prep_groups:
                oc1, oc2 = st.columns(2)
                if st.session_state["report_mode"] != "split_dilution":
                    sel_rep_an = oc1.multiselect(
                        "Reported analytes (blank = all)",
                        options=quant_analytes,
                        default=[a for a in st.session_state["report_analytes"] if a in quant_analytes],
                        help=FIELD_HELP["report_analytes"],
                        key="tab5_report_analytes",
                    )
                    if list(sel_rep_an) != st.session_state["report_analytes"]:
                        st.session_state["report_analytes"] = list(sel_rep_an)
                        st.rerun()
                if avail_prep_groups:
                    sel_pgs = oc2.multiselect(
                        "Filter by Prep Group (blank = all)",
                        options=avail_prep_groups,
                        default=[pg for pg in st.session_state["report_prep_groups"] if pg in avail_prep_groups],
                        help=FIELD_HELP["report_prep_groups"],
                        key="tab5_report_prep_groups",
                    )
                    if list(sel_pgs) != st.session_state["report_prep_groups"]:
                        st.session_state["report_prep_groups"] = list(sel_pgs)
                        st.rerun()

        st.subheader("Instrumental LoQs (ug/L)")
        loq_nonce = int(st.session_state.get("loq_editor_nonce", 0))
        loq_df = pd.DataFrame(
            [
                {"Analyte": a, "Instrument LoQ (ug/L)": float(st.session_state["instrument_loqs"].get(a, 0.1))}
                for a in quant_analytes
            ]
        )
        edited_loqs = st.data_editor(
            loq_df,
            hide_index=True,
            width="stretch",
            key=f"loq_editor_{loq_nonce}",
            column_config={
                "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                "Instrument LoQ (ug/L)": st.column_config.NumberColumn(
                    "Instrument LoQ (ug/L)", min_value=0.0, format="%.4f"
                ),
            },
        )
        if df_has_unsaved_changes(loq_df, edited_loqs):
            st.info("Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:")
        lc_a, lc_b, lc_c, _ = st.columns([1.1, 1.3, 1.3, 1.5])
        if lc_a.button("Apply LoQs", type="primary", icon=":material/save:"):
            st.session_state["instrument_loqs"] = {
                str(r["Analyte"]): float(r["Instrument LoQ (ug/L)"]) for _, r in edited_loqs.iterrows()
            }
            st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
            st.session_state["loq_editor_nonce"] = loq_nonce + 1
            st.rerun()
        if lc_b.button("Suggest from blanks", icon=":material/auto_fix_high:"):
            sugg = suggest_loqs_from_blanks(batch, proc)
            if sugg:
                st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **sugg}
                st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
                st.session_state["loq_editor_nonce"] = loq_nonce + 1
                st.session_state["_pending_toast"] = f"Suggested LoQs for {len(sugg)} analyte(s)."
                st.rerun()
            else:
                st.info("Need ≥ 2 calibration blanks (CalBlk) to estimate blank-based LoQs.")
        if lc_c.button(
            "Set LoQ = lowest std",
            icon=":material/vertical_align_bottom:",
            key="btn_tab5_loq_lowest_std",
            help=FIELD_HELP["loq_lowest_std"],
        ):
            low_loqs = suggest_loqs_from_lowest_std(batch)
            if low_loqs:
                st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **low_loqs}
                st.session_state["method_editor_nonce"] = int(st.session_state.get("method_editor_nonce", 0)) + 1
                st.session_state["loq_editor_nonce"] = loq_nonce + 1
                st.session_state["_pending_toast"] = f"Set lowest-std LoQs for {len(low_loqs)} analyte(s)."
                st.rerun()
            else:
                st.info("No positive calibration standards found to derive LoQs.")

        multiline_map = get_multiline_elements(batch)
        if multiline_map:
            comp_df = build_line_comparison_df(batch, proc)
            has_interf = bool(not comp_df.empty and (comp_df["Status"] == "INTERFERENCE?").any())
            with st.expander(
                f"Multi-Isotope / Multi-Wavelength Interference Comparison ({len(multiline_map)} element(s))",
                expanded=has_interf,
                icon=":material/compare_arrows:",
            ):
                st.caption(FIELD_HELP["multiline_comparison"])
                if not comp_df.empty:
                    st.dataframe(comp_df, width="stretch", hide_index=True)
                ml_elems = list(multiline_map.keys())
                sel_ml_elem = st.selectbox(
                    "Plot comparison for element", options=ml_elems, key="tab5_multiline_plot_elem"
                )
                if sel_ml_elem is not None:
                    st.plotly_chart(
                        build_line_comparison_figure(batch, sel_ml_elem, streamlit_theme=True),
                        width="stretch",
                    )
                st.markdown("**Choose preferred reporting line per element**")
                pref_cols = st.columns(min(len(ml_elems), 4))
                chosen_prefs: Dict[str, str] = {}
                active_rep = set(st.session_state["report_analytes"])
                for idx_e, elem in enumerate(ml_elems):
                    opts_e = multiline_map[elem]
                    cur_pref = next((ln for ln in opts_e if ln in active_rep), opts_e[0])
                    picked_ln = pref_cols[idx_e % len(pref_cols)].selectbox(
                        f"{elem} line",
                        options=opts_e,
                        index=opts_e.index(cur_pref) if cur_pref in opts_e else 0,
                        key=f"tab5_pref_line_{elem}",
                    )
                    if picked_ln is not None:
                        chosen_prefs[elem] = picked_ln
                if st.button(
                    "Apply preferred lines to report",
                    key="btn_apply_preferred_lines",
                    type="primary",
                    icon=":material/check:",
                ):
                    st.session_state["report_analytes"] = apply_preferred_lines(batch, chosen_prefs)
                    st.session_state.pop("tab5_report_analytes", None)
                    st.session_state["_pending_toast"] = (
                        f"Applied preferred reporting lines for {len(chosen_prefs)} element(s)."
                    )
                    st.rerun()

        st.subheader("Client report preview")
        preview_df = build_client_preview_df(
            batch,
            proc,
            instrument_loqs=st.session_state["instrument_loqs"],
            unit=st.session_state["unit"],
            analytes=st.session_state["report_analytes"] or None,
            prep_groups=st.session_state["report_prep_groups"] or None,
            report_mode=st.session_state["report_mode"],
            high_analytes=st.session_state["high_analytes"],
            low_analytes=st.session_state["low_analytes"],
            high_units=str(st.session_state["high_units"]),
            low_units=str(st.session_state["low_units"]),
            exclude_washes=bool(st.session_state["exclude_washes"]),
        )
        if preview_df.empty:
            st.info("No active unknown client samples to preview.")
        else:
            st.dataframe(preview_df, width="stretch", hide_index=True)
    render_step_nav(5)
