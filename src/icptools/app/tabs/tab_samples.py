"""Tab 1: Samples, Prep & Triage renderer."""

from typing import Any, Optional

import streamlit as st

from ...models import SampleMatrix, SampleType
from ...profiles.profile import QCLimits
from ...profiles.recipe import SampleOverride
from ...reporting_html import build_istd_stability_figure
from ..guidance import FIELD_HELP
from ..helpers import (
    apply_bulk_prep_to_df,
    auto_exclude_washes_in_df,
    build_samples_editor_df,
    evaluate_istd_cue,
    extract_sample_overrides_from_df,
)
from ..state import df_has_unsaved_changes, render_cue, render_step_nav


def render_tab_samples(batch: Any, base_batch: Any, qc_limits: QCLimits) -> None:
    if batch is None:
        st.warning("Load a valid counts file in Tab 0 first.")
    else:
        render_cue(evaluate_istd_cue(batch, is_limits=qc_limits.is_recovery))

        st.subheader("Sample preparation, client names & non-destructive exclusions")
        samples_nonce = int(st.session_state.get("samples_editor_nonce", 0))
        editor_df = build_samples_editor_df(batch)

        with st.expander("Bulk prep & quick triage", expanded=False, icon=":material/bolt:"):
            st.caption(FIELD_HELP["bulk_prep"])
            bk1, bk2, bk3, bk4 = st.columns(4)
            bulk_scope = bk1.selectbox(
                "Target rows",
                options=["UNK", "MBLK", "ALL"],
                format_func=lambda v: {"UNK": "Unknowns (UNK)", "MBLK": "Method Blanks", "ALL": "All active"}[v],
                key="bulk_scope",
            )
            bulk_filter = bk2.text_input("Name contains (optional)", value="", key="bulk_name_filter")
            bulk_matrix_sel = bk3.selectbox(
                "Set Matrix",
                options=["(Keep)"] + [m.value for m in SampleMatrix],
                key="bulk_matrix",
            )
            bulk_pg_in = bk4.text_input("Set Prep Group (optional)", value="", key="bulk_prep_group")

            bm1, bm2, bm3, bm4 = st.columns(4)
            bulk_mass = bm1.number_input(
                "Mass (g) (0 = keep)", min_value=0.0, value=0.0, format="%.4f", key="bulk_mass"
            )
            bulk_moist_mode = bm2.selectbox(
                "Moisture input", options=["(Keep)", "% Humidity", "% Solids"], key="bulk_moist_mode"
            )
            bulk_moist_val = bm2.number_input(
                "Moisture / Solids (%)",
                min_value=0.0,
                max_value=100.0,
                value=0.0,
                format="%.1f",
                key="bulk_moist_val",
            )
            bulk_vol = bm3.number_input("Vol (mL) (0 = keep)", min_value=0.0, value=0.0, format="%.1f", key="bulk_vol")
            bulk_df = bm4.number_input("DF (0 = keep)", min_value=0.0, value=0.0, format="%.2f", key="bulk_df")

            ba1, ba2, _ = st.columns([1.3, 1.4, 2.5])
            if ba1.button("Apply bulk prep", key="btn_apply_bulk_prep", icon=":material/bolt:"):
                hum_arg: Optional[float] = None
                if bulk_moist_mode == "% Humidity" and 0.0 <= float(bulk_moist_val) < 100.0:
                    hum_arg = float(bulk_moist_val)
                elif bulk_moist_mode == "% Solids" and 0.0 < float(bulk_moist_val) <= 100.0:
                    hum_arg = round(100.0 - float(bulk_moist_val), 6)
                updated_df, n_upd = apply_bulk_prep_to_df(
                    editor_df,
                    sample_type_filter=str(bulk_scope or "UNK"),
                    name_contains=str(bulk_filter),
                    matrix=None if bulk_matrix_sel in (None, "(Keep)") else str(bulk_matrix_sel),
                    prep_group=bulk_pg_in.strip() or None,
                    mass=float(bulk_mass) if float(bulk_mass) > 0.0 else None,
                    percent_humidity=hum_arg,
                    final_volume=float(bulk_vol) if float(bulk_vol) > 0.0 else None,
                    dilution_factor=float(bulk_df) if float(bulk_df) > 0.0 else None,
                )
                if n_upd > 0:
                    excl_ids, overrides = extract_sample_overrides_from_df(
                        batch,
                        updated_df,
                        base_batch=base_batch,
                        existing_overrides=st.session_state["sample_overrides"],
                    )
                    st.session_state["excluded_samples"] = excl_ids
                    st.session_state["sample_overrides"] = overrides
                    st.session_state["samples_editor_nonce"] = samples_nonce + 1
                    st.session_state["_pending_toast"] = f"Applied bulk prep to {n_upd} sample(s)."
                    st.rerun()
                else:
                    st.info("No matching active rows found for bulk prep.")
            if ba2.button("Auto-exclude washes", key="btn_auto_exclude_washes", icon=":material/filter_alt:"):
                washed_df, n_wash = auto_exclude_washes_in_df(batch, editor_df)
                if n_wash > 0:
                    excl_ids, overrides = extract_sample_overrides_from_df(
                        batch,
                        washed_df,
                        base_batch=base_batch,
                        existing_overrides=st.session_state["sample_overrides"],
                    )
                    st.session_state["excluded_samples"] = excl_ids
                    st.session_state["sample_overrides"] = overrides
                    st.session_state["samples_editor_nonce"] = samples_nonce + 1
                    st.session_state["_pending_toast"] = f"Excluded {n_wash} wash/rinse sample(s)."
                    st.rerun()
                else:
                    st.info("No unexcluded wash/rinse samples detected.")

        edited = st.data_editor(
            editor_df,
            hide_index=True,
            width="stretch",
            key=f"samples_data_editor_{samples_nonce}",
            column_config={
                "Excluded": st.column_config.CheckboxColumn("Excluded"),
                "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                "Type": st.column_config.SelectboxColumn("Type", options=[t.value for t in SampleType]),
                "Level": st.column_config.NumberColumn("Level", min_value=0.0, format="%g"),
                "Matrix": st.column_config.SelectboxColumn("Matrix", options=[m.value for m in SampleMatrix]),
                "Mass (g)": st.column_config.NumberColumn("Mass (g)", min_value=0.0001, format="%.4f"),
                "% Humidity": st.column_config.NumberColumn("% Humidity", min_value=0.0, max_value=99.9, format="%.1f"),
                "Vol (mL)": st.column_config.NumberColumn("Vol (mL)", min_value=0.1, format="%.1f"),
                "DF": st.column_config.NumberColumn("DF", min_value=0.01, format="%.2f"),
                "Acq. Date-Time": st.column_config.TextColumn("Acq. Date-Time", disabled=True),
            },
        )
        if df_has_unsaved_changes(editor_df, edited):
            st.info("Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:")
        b1, b2, _ = st.columns([1.2, 1.2, 3.0])
        if b1.button("Apply sample edits", type="primary", icon=":material/save:"):
            excl_ids, overrides = extract_sample_overrides_from_df(
                batch,
                edited,
                base_batch=base_batch,
                existing_overrides=st.session_state["sample_overrides"],
            )
            st.session_state["excluded_samples"] = excl_ids
            st.session_state["sample_overrides"] = overrides
            st.session_state["samples_editor_nonce"] = samples_nonce + 1
            st.session_state["qc_targets_nonce"] = int(st.session_state.get("qc_targets_nonce", 0)) + 1
            st.session_state["_pending_toast"] = "Updated sample preparation & exclusions."
            st.rerun()
        if b2.button("Reset exclusions", icon=":material/restart_alt:"):
            st.session_state["excluded_samples"] = []
            st.session_state["excluded_cal_points"] = {}
            st.session_state["sample_overrides"] = [
                SampleOverride(
                    sample_id=ov.sample_id,
                    client_name=ov.client_name,
                    sample_type=ov.sample_type,
                    level=ov.level,
                    matrix=ov.matrix,
                    prep_group=ov.prep_group,
                    mass=ov.mass,
                    percent_humidity=ov.percent_humidity,
                    final_volume=ov.final_volume,
                    dilution_factor=ov.dilution_factor,
                    parent_sample_id=ov.parent_sample_id,
                    expected_concentrations=dict(ov.expected_concentrations),
                    spike_concentrations=dict(ov.spike_concentrations),
                )
                for ov in st.session_state["sample_overrides"]
            ]
            st.session_state["samples_editor_nonce"] = samples_nonce + 1
            st.rerun()

        st.subheader("Internal standard recovery across sequence")
        st.plotly_chart(
            build_istd_stability_figure(batch, is_limits=qc_limits.is_recovery, streamlit_theme=True),
            width="stretch",
        )
    render_step_nav(1)
