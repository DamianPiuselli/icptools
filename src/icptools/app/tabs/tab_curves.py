"""Tab 3: Curves & Fit renderer."""

from typing import Any

import pandas as pd
import streamlit as st

from ...calibration import VALID_WEIGHTINGS
from ...profiles.profile import QCLimits
from ...reporting import get_calibration_summary
from ...reporting_html import build_calibration_figure
from ..guidance import FIELD_HELP
from ..helpers import build_calibration_points_df, evaluate_calibration_cue
from ..state import render_cue, render_step_nav


def render_tab_curves(batch: Any, proc: Any, qc_limits: QCLimits) -> None:
    if batch is None or proc is None:
        st.warning("Load a valid counts file in Tab 0 first.")
    else:
        render_cue(evaluate_calibration_cue(proc, min_r2=qc_limits.min_r2, max_re_pct=qc_limits.max_cal_re_pct))

        cal_df = get_calibration_summary(proc)
        if not cal_df.empty:
            st.subheader("Calibration summary")
            st.dataframe(cal_df, width="stretch", hide_index=True)

        quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
        istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
        if quant_analytes:
            flagged_analytes = [
                name
                for name in quant_analytes
                if (m := proc.calibration_models.get(name)) is None
                or not m.fit_successful
                or m.r_squared < qc_limits.min_r2
                or any(v is not None and abs(v) > qc_limits.max_cal_re_pct for v in m.pct_re.values())
            ]
            tb1, tb2, tb3, tb4, tb5 = st.columns([1.8, 0.7, 0.7, 1.0, 1.1])
            flagged_only = tb4.checkbox(
                f"Flagged only ({len(flagged_analytes)})",
                value=False,
                key="tab3_flagged_only",
            )
            inspect_opts = flagged_analytes if (flagged_only and flagged_analytes) else quant_analytes
            cur_sel = st.session_state.get("tab3_selected_analyte")
            if cur_sel not in inspect_opts:
                cur_sel = inspect_opts[0]
                st.session_state["tab3_selected_analyte"] = cur_sel
            cur_idx = inspect_opts.index(cur_sel)
            if tb2.button("Prev", key="btn_prev_analyte", icon=":material/chevron_left:", width="stretch"):
                st.session_state["tab3_selected_analyte"] = inspect_opts[(cur_idx - 1) % len(inspect_opts)]
                st.rerun()
            if tb3.button("Next", key="btn_next_analyte", icon=":material/chevron_right:", width="stretch"):
                st.session_state["tab3_selected_analyte"] = inspect_opts[(cur_idx + 1) % len(inspect_opts)]
                st.rerun()
            sel_an = tb1.selectbox(
                "Inspect analyte curve & points",
                options=inspect_opts,
                index=cur_idx,
                label_visibility="collapsed",
            )
            if sel_an is not None and sel_an != st.session_state.get("tab3_selected_analyte"):
                st.session_state["tab3_selected_analyte"] = sel_an
            with tb5:
                log_scale = st.checkbox("Log–Log axes", value=False, key="tab3_log_scale", help=FIELD_HELP["log_scale"])
                show_unknowns = st.checkbox(
                    "Overlay unknowns", value=True, key="tab3_show_unknowns", help=FIELD_HELP["show_unknowns"]
                )

            if sel_an is not None:
                c_l, c_r = st.columns([1.2, 1.0])
                with c_l:
                    st.plotly_chart(
                        build_calibration_figure(
                            proc,
                            sel_an,
                            max_re_pct=qc_limits.max_cal_re_pct,
                            streamlit_theme=True,
                            log_scale=log_scale,
                            show_unknowns=show_unknowns,
                            batch=batch,
                        ),
                        width="stretch",
                    )
                with c_r:
                    an_wt_opts = ["(default)"] + list(VALID_WEIGHTINGS)
                    cur_an_wt = st.session_state["analyte_weightings"].get(sel_an, "(default)")
                    new_an_wt = st.selectbox(
                        f"Weighting override for {sel_an}",
                        options=an_wt_opts,
                        index=an_wt_opts.index(cur_an_wt) if cur_an_wt in an_wt_opts else 0,
                    )
                    is_opts = ["(None)"] + istd_names
                    cur_is = batch.analyte_to_is.get(sel_an, "(None)")
                    new_is = st.selectbox(
                        f"Internal standard for {sel_an}",
                        options=is_opts,
                        index=is_opts.index(cur_is) if cur_is in is_opts else 0,
                    )

                    pts_df = build_calibration_points_df(batch, proc, sel_an)
                    if not pts_df.empty:
                        edited_pts = st.data_editor(
                            pts_df,
                            hide_index=True,
                            width="stretch",
                            key=f"cal_pts_{sel_an}",
                            column_config={
                                "Include": st.column_config.CheckboxColumn("Include"),
                                "Standard ID": st.column_config.TextColumn("Standard ID", disabled=True),
                                "Nominal (ug/L)": st.column_config.NumberColumn(
                                    "Nominal (ug/L)", disabled=True, format="%.2f"
                                ),
                                "IS Ratio": st.column_config.NumberColumn("IS Ratio", disabled=True, format="%.5f"),
                                "Back-Calc (ug/L)": st.column_config.NumberColumn(
                                    "Back-Calc (ug/L)", disabled=True, format="%.3f"
                                ),
                                "%RE": st.column_config.NumberColumn("%RE", disabled=True, format="%.1f"),
                            },
                        )
                    else:
                        edited_pts = pd.DataFrame()

                    if st.button(f"Apply {sel_an} calibration settings", type="primary", icon=":material/check:"):
                        wt_map = dict(st.session_state["analyte_weightings"])
                        if new_an_wt == "(default)" or new_an_wt is None:
                            wt_map.pop(sel_an, None)
                        else:
                            wt_map[sel_an] = new_an_wt
                        st.session_state["analyte_weightings"] = wt_map
                        if new_is is not None:
                            is_map = dict(st.session_state["analyte_to_is"])
                            is_map[sel_an] = "" if new_is == "(None)" else new_is
                            st.session_state["analyte_to_is"] = is_map
                        if not edited_pts.empty:
                            excl_map = {k: list(v) for k, v in st.session_state["excluded_cal_points"].items()}
                            dropped = [
                                str(r["Standard ID"]) for _, r in edited_pts.iterrows() if not bool(r["Include"])
                            ]
                            if dropped:
                                excl_map[sel_an] = dropped
                            else:
                                excl_map.pop(sel_an, None)
                            st.session_state["excluded_cal_points"] = excl_map
                        st.rerun()
    render_step_nav(3)
