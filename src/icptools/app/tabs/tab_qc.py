"""Tab 4: QA/QC & Diagnostics renderer."""

from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from ...diagnostics import DiagnosticAlert, diagnostics_to_dataframe
from ...models import SampleType
from ...profiles.profile import QCLimits
from ...reporting_html import build_qc_summary_figure
from ..guidance import FIELD_HELP
from ..helpers import (
    build_qc_targets_df,
    extract_qc_targets_from_df,
    get_calibration_standards,
    merge_qc_targets_into_overrides,
    populate_qc_targets_from_standard,
)
from ..state import df_has_unsaved_changes, render_step_nav


def render_tab_qc(
    batch: Any,
    qc_df: pd.DataFrame,
    alerts: List[DiagnosticAlert],
    qc_limits: QCLimits,
) -> None:
    if batch is None:
        st.warning("Load a valid counts file in Tab 0 first.")
    else:
        with st.expander("ISO 17025 / EPA QA/QC limits", expanded=False, icon=":material/tune:"):
            lc1, lc2, lc3, lc4 = st.columns(4)
            is_lo = lc1.number_input("ISTD Low (%)", value=float(qc_limits.is_recovery[0]), step=5.0)
            is_hi = lc1.number_input("ISTD High (%)", value=float(qc_limits.is_recovery[1]), step=5.0)
            ccv_lo = lc2.number_input("CCV Low (%)", value=float(qc_limits.ccv[0]), step=1.0)
            ccv_hi = lc2.number_input("CCV High (%)", value=float(qc_limits.ccv[1]), step=1.0)
            crm_lo = lc3.number_input("CRM Low (%)", value=float(qc_limits.crm[0]), step=1.0)
            crm_hi = lc3.number_input("CRM High (%)", value=float(qc_limits.crm[1]), step=1.0)
            rpd_max = lc4.number_input("Max DUP RPD (%)", value=float(qc_limits.dup_rpd_max), step=1.0)
            min_r2 = lc4.number_input("Min R²", value=float(qc_limits.min_r2), step=0.001, format="%.3f")
            if st.button("Apply QC limits", icon=":material/save:"):
                st.session_state["qc_limits"] = QCLimits(
                    is_recovery=(float(is_lo), float(is_hi)),
                    ccv=(float(ccv_lo), float(ccv_hi)),
                    crm=(float(crm_lo), float(crm_hi)),
                    spike=qc_limits.spike,
                    dup_rpd_max=float(rpd_max),
                    max_rsd_pct=qc_limits.max_rsd_pct,
                    min_r2=float(min_r2),
                    max_cal_re_pct=qc_limits.max_cal_re_pct,
                    max_low_std_re_pct=qc_limits.max_low_std_re_pct,
                )
                st.rerun()

        qc_targets_df = build_qc_targets_df(batch)
        if not qc_targets_df.empty:
            has_empty_qc = any(
                not (s.expected_concentrations or s.known_concentrations)
                if s.sample_type == SampleType.QC
                else not s.spike_concentrations
                for s in batch.samples
                if not s.excluded and s.sample_type in (SampleType.QC, SampleType.SPIKE)
            )
            with st.expander(
                "QC & Matrix Spike targets (ug/L)",
                expanded=has_empty_qc,
                icon=":material/target:",
            ):
                st.caption(FIELD_HELP["qc_targets"])
                stds_for_qc = [s for s in get_calibration_standards(batch) if s.sample_type == SampleType.STANDARD]
                qc_nonce = int(st.session_state.get("qc_targets_nonce", 0))
                if stds_for_qc:
                    qf1, qf2, _ = st.columns([1.4, 1.4, 2.2])
                    src_std_id = qf1.selectbox(
                        "Copy concentrations from standard",
                        options=[s.sample_id for s in stds_for_qc],
                        key=f"qc_copy_std_{qc_nonce}",
                    )
                    if (
                        qf2.button(
                            "Fill QC rows from standard",
                            key="btn_fill_qc_from_std",
                            icon=":material/content_copy:",
                        )
                        and src_std_id is not None
                    ):
                        qc_only_ids = [
                            str(r["Sample ID"])
                            for _, r in qc_targets_df.iterrows()
                            if str(r["Type"]) == SampleType.QC.value
                        ]
                        populated = populate_qc_targets_from_standard(batch, qc_only_ids, src_std_id)
                        if populated:
                            st.session_state["sample_overrides"] = merge_qc_targets_into_overrides(
                                st.session_state["sample_overrides"], populated, {}
                            )
                            st.session_state["qc_targets_nonce"] = qc_nonce + 1
                            st.session_state["_pending_toast"] = f"Filled {len(populated)} QC row(s) from {src_std_id}."
                            st.rerun()

                qc_col_cfg: Dict[str, Any] = {
                    "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                    "Type": st.column_config.TextColumn("Type", disabled=True),
                    "Parent ID": st.column_config.TextColumn("Parent ID", disabled=True),
                }
                for c_name in qc_targets_df.columns:
                    if c_name not in qc_col_cfg:
                        qc_col_cfg[str(c_name)] = st.column_config.NumberColumn(
                            str(c_name), min_value=0.0, format="%.4g"
                        )
                edited_qc_targets = st.data_editor(
                    qc_targets_df,
                    hide_index=True,
                    width="stretch",
                    key=f"qc_targets_editor_{qc_nonce}",
                    column_config=qc_col_cfg,
                )
                if df_has_unsaved_changes(qc_targets_df, edited_qc_targets):
                    st.info(
                        "Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:"
                    )
                if st.button(
                    "Apply QC targets",
                    type="primary",
                    icon=":material/save:",
                    key="btn_apply_qc_targets",
                ):
                    exp_map, spk_map = extract_qc_targets_from_df(batch, edited_qc_targets)
                    st.session_state["sample_overrides"] = merge_qc_targets_into_overrides(
                        st.session_state["sample_overrides"], exp_map, spk_map
                    )
                    st.session_state["qc_targets_nonce"] = qc_nonce + 1
                    st.session_state["_pending_toast"] = "Saved QC & Matrix Spike target concentrations."
                    st.rerun()

        k1, k2, k3 = st.columns(3)
        n_qc_tot = len(qc_df)
        n_qc_pass = int((qc_df["Status"] == "PASS").sum()) if not qc_df.empty else 0
        k1.metric("QA/QC Evaluations", n_qc_tot)
        k2.metric("Pass Rate", f"{(n_qc_pass / n_qc_tot) * 100:.1f}%" if n_qc_tot else "N/A")
        k3.metric("Diagnostic Alerts", len(alerts))

        if not qc_df.empty:
            st.plotly_chart(build_qc_summary_figure(qc_df, streamlit_theme=True), width="stretch")
            st.subheader("QA/QC table")
            st.dataframe(qc_df, width="stretch", hide_index=True)

        st.subheader("Diagnostic alerts")
        alerts_df = diagnostics_to_dataframe(alerts)
        if alerts_df.empty:
            st.success("Zero diagnostic alerts raised.", icon=":material/check_circle:")
        else:
            st.dataframe(alerts_df, width="stretch", hide_index=True)
    render_step_nav(4)
