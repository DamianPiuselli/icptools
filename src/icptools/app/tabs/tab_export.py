"""Tab 6: Export & Profile renderer."""

import hashlib
from typing import Any, List, Literal, Optional

import pandas as pd
import streamlit as st

from ...diagnostics import DiagnosticAlert
from ...profiles.profile import LabProfile
from ..guidance import FIELD_HELP, build_export_readiness_summary
from ..helpers import export_script_text, extract_calibration_concentrations_from_batch
from ..state import build_current_recipe, cached_export_excel, cached_export_html, render_step_nav


def render_tab_export(
    batch: Any,
    proc: Any,
    alerts: List[DiagnosticAlert],
    qc_df: pd.DataFrame,
    active_profile: Optional[LabProfile],
) -> None:
    if batch is None or proc is None:
        st.warning("Load and calibrate a batch first.")
    else:
        ec1, ec2 = st.columns([1.4, 1.0])
        title_in = ec1.text_input("Report title", value=str(st.session_state["report_title"]))
        if title_in != st.session_state["report_title"]:
            st.session_state["report_title"] = title_in
        inc_qc = ec2.checkbox("Include QA/QC sheet in Excel", value=bool(st.session_state["include_qc_sheet"]))
        if inc_qc != st.session_state["include_qc_sheet"]:
            st.session_state["include_qc_sheet"] = inc_qc
        notes_in = st.text_area(
            "Analyst audit notes",
            value=str(st.session_state["notes"]),
            help=FIELD_HELP["audit_notes"],
        )
        if notes_in != st.session_state["notes"]:
            st.session_state["notes"] = notes_in

        effective_cal_concs = extract_calibration_concentrations_from_batch(batch)
        recipe = build_current_recipe(batch.name, effective_cal_concs=effective_cal_concs)
        recipe_toml = recipe.to_toml()
        cache_key = hashlib.sha256(recipe_toml.encode("utf-8") + st.session_state["counts_bytes"]).hexdigest()[:16]

        st.subheader("ISO/IEC 17025 pre-export checklist")
        checklist = build_export_readiness_summary(batch, proc, recipe, alerts, qc_df, active_profile)
        st.dataframe(pd.DataFrame(checklist), width="stretch", hide_index=True)

        offline_html = st.checkbox(
            "Embed Plotly JS for offline HTML report",
            value=False,
            help=FIELD_HELP["offline_html"],
        )

        xlsx_name, xlsx_bytes = cached_export_excel(cache_key, batch, recipe)
        html_name, html_bytes = cached_export_html(
            f"{cache_key}:{offline_html}:{st.session_state['lab_name']}",
            batch,
            proc,
            recipe,
            str(st.session_state["lab_name"]),
            offline_html,
        )
        script_text = export_script_text(
            recipe,
            counts_name=str(st.session_state["counts_name"]),
            cal_name=st.session_state["cal_name"],
            prep_name=st.session_state["prep_name"],
            output_name=xlsx_name,
        )

        with st.expander("Save as reusable LabProfile (.toml)", expanded=False, icon=":material/badge:"):
            st.caption(FIELD_HELP["lab_profile_export"])
            pc1, pc2 = st.columns(2)
            prof_short_in = pc1.text_input(
                "Lab short name",
                value=str(st.session_state.get("lab_short_name", "")),
                key="tab6_prof_short_name",
            )
            if prof_short_in != st.session_state.get("lab_short_name", ""):
                st.session_state["lab_short_name"] = prof_short_in
            inc_istd_p = pc1.checkbox("Include ISTD map", value=True, key="p_inc_istd")
            key_elem_p = pc1.checkbox("Key ISTDs by element symbol", value=True, key="p_key_elem")
            inc_wt_p = pc1.checkbox("Include per-analyte weightings", value=True, key="p_inc_wt")
            inc_loq_p = pc2.checkbox("Include instrumental LoQs", value=True, key="p_inc_loq")
            inc_cal_p = pc2.checkbox("Include calibration table / mix", value=True, key="p_inc_cal")
            key_cal_elem_p = pc2.checkbox("Key calibration table by element symbol", value=True, key="p_key_cal")
            inc_grp_p = pc2.checkbox("Include high/low analyte groups", value=True, key="p_inc_grp")

            exp_mix_name = st.session_state.get("standard_mix_name") or (
                active_profile.calibration_mix_name if active_profile is not None else None
            )
            exp_mix_mode: Literal["nominal", "dilution"] = (
                "dilution"
                if (
                    st.session_state.get("standard_mix_name")
                    and st.session_state.get("standard_mix_mode") == "dilution"
                )
                or (
                    not st.session_state.get("standard_mix_name")
                    and active_profile is not None
                    and active_profile.calibration_mix_mode == "dilution"
                )
                else "nominal"
            )
            exp_mix_levels = st.session_state.get("standard_mix_levels") or (
                active_profile.calibration_mix_levels if active_profile is not None else None
            )

            export_profile = LabProfile.from_batch(
                batch,
                proc,
                name=str(st.session_state["lab_name"]).strip() or "My ICP Laboratory",
                short_name=str(st.session_state.get("lab_short_name", "")).strip() or None,
                instrument_loqs=st.session_state["instrument_loqs"],
                qc_limits=st.session_state["qc_limits"],
                standard_mixes=active_profile.standard_mixes if active_profile is not None else None,
                standard_mix_name=exp_mix_name,
                standard_mix_mode=exp_mix_mode,
                standard_mix_levels=exp_mix_levels,
                high_analytes=st.session_state["high_analytes"],
                low_analytes=st.session_state["low_analytes"],
                high_units=str(st.session_state["high_units"]),
                low_units=str(st.session_state["low_units"]),
                include_istd=inc_istd_p,
                key_istd_by_element=key_elem_p,
                key_calibration_by_element=key_cal_elem_p,
                include_analyte_weightings=inc_wt_p,
                include_loqs=inc_loq_p,
                include_calibration_table=inc_cal_p,
                include_analyte_groups=inc_grp_p,
            )
            export_profile_toml = export_profile.to_toml()
            prof_fname = (
                f"{(export_profile.short_name or export_profile.name).replace(' ', '_').lower()}_lab_profile.toml"
            )
            st.code(export_profile_toml, language="toml")

        st.subheader("Downloads")
        d1, d2, d3, d4, d5 = st.columns(5)
        d1.download_button(
            "Excel Formula Report",
            data=xlsx_bytes,
            file_name=xlsx_name,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            icon=":material/table_view:",
            width="stretch",
        )
        d2.download_button(
            "Interactive HTML Report",
            data=html_bytes,
            file_name=html_name,
            mime="text/html",
            icon=":material/web:",
            width="stretch",
        )
        d3.download_button(
            "RunRecipe (.toml)",
            data=recipe_toml.encode("utf-8"),
            file_name=f"{(batch.name or 'run').replace(' ', '_')}_recipe.toml",
            mime="text/plain",
            icon=":material/description:",
            width="stretch",
        )
        d4.download_button(
            "process_run.py",
            data=script_text.encode("utf-8"),
            file_name="process_run.py",
            mime="text/x-python",
            icon=":material/code:",
            width="stretch",
        )
        d5.download_button(
            "LabProfile (.toml)",
            data=export_profile_toml.encode("utf-8"),
            file_name=prof_fname,
            mime="text/plain",
            icon=":material/badge:",
            width="stretch",
            help=FIELD_HELP["lab_profile_export"],
        )

        with st.expander("Preview RunRecipe.toml", expanded=True, icon=":material/code:"):
            st.code(recipe_toml, language="toml")
    render_step_nav(6)
