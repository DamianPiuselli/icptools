"""Tab 2: Calibration Setup Matrix & Bulk Method Table renderer."""

from typing import Any, Dict, Literal, Optional

import pandas as pd
import streamlit as st

from ...calibration import VALID_WEIGHTINGS
from ...models import StandardMix
from ...profiles.profile import LabProfile
from ...profiles.standards_mixes import BUILTIN_STANDARD_MIXES
from ..guidance import FIELD_HELP, WEIGHTING_DESCRIPTIONS
from ..helpers import (
    auto_assign_best_istds,
    build_analyte_method_df,
    build_calibration_matrix_df,
    build_standard_mix_matrix,
    extract_analyte_method_from_df,
    extract_calibration_concentrations_from_batch,
    extract_calibration_matrix_from_df,
    get_calibration_standards,
    merge_calibration_matrices,
    parse_calibration_file_to_matrix,
    suggest_loqs_from_blanks,
    suggest_loqs_from_lowest_std,
)
from ..state import df_has_unsaved_changes, render_step_nav


def render_tab_calibration(
    batch: Any,
    proc: Any,
    active_profile: Optional[LabProfile],
    profile_cal_matches: Dict[str, str],
) -> None:
    if batch is None or proc is None:
        st.warning("Load a valid counts file in Tab 0 first.")
    else:
        stds = get_calibration_standards(batch)
        quant_analytes = [name for name, a in batch.analytes.items() if not a.is_internal_standard]
        istd_names = [name for name, a in batch.analytes.items() if a.is_internal_standard]
        cal_nonce = int(st.session_state.get("cal_editor_nonce", 0))
        method_nonce = int(st.session_state.get("method_editor_nonce", 0))

        with st.container(border=True):
            st.subheader("Quick-populate calibration matrix")
            cal_write_lbl = st.radio(
                "Matrix write mode",
                options=["Merge (preserve other standards/analytes)", "Replace entire matrix"],
                horizontal=True,
                key="tab2_cal_write_mode",
                help=FIELD_HELP["cal_write_mode"],
            )
            cal_write_mode: Literal["replace", "merge_overwrite"] = (
                "replace" if cal_write_lbl == "Replace entire matrix" else "merge_overwrite"
            )
            existing_eff_mat = st.session_state["calibration_concentrations"] or (
                extract_calibration_concentrations_from_batch(batch)
            )
            has_prof_cal = bool(
                active_profile is not None and (active_profile.calibration_table or active_profile.calibration_mix_name)
            )
            src_cols = st.columns(3 if has_prof_cal else 2, gap="medium")

            with src_cols[0]:
                st.markdown("**A. Upload calibration file (`CAL.xlsx` / CSV)**")
                up_cal_tab = st.file_uploader(
                    "Calibration file (.xlsx, .xls, .csv, .tsv)",
                    type=["xlsx", "xls", "csv", "tsv"],
                    key=f"tab2_cal_up_{int(st.session_state['uploader_nonce'])}",
                    help=FIELD_HELP["cal_file_upload_tab"],
                )
                if up_cal_tab is not None and st.button(
                    "Load calibration file into matrix",
                    key="btn_load_cal_matrix",
                    icon=":material/upload_file:",
                    width="stretch",
                ):
                    raw_cal = up_cal_tab.getvalue()
                    try:
                        cal_mat, istd_updates = parse_calibration_file_to_matrix(batch, raw_cal, up_cal_tab.name)
                        if not cal_mat:
                            st.warning(
                                "No matching standard/analyte concentrations found. "
                                "Confirm CalBlk/CalStd types and Levels in Tab 1."
                            )
                        else:
                            st.session_state["calibration_concentrations"] = merge_calibration_matrices(
                                existing_eff_mat, cal_mat, mode=cal_write_mode
                            )
                            if cal_write_mode == "replace":
                                st.session_state["standard_mix_name"] = None
                                st.session_state["standard_mix_mode"] = "nominal"
                                st.session_state["standard_mix_levels"] = {}
                            if istd_updates:
                                st.session_state["analyte_to_is"] = {
                                    **st.session_state["analyte_to_is"],
                                    **istd_updates,
                                }
                            if up_cal_tab.name.lower().endswith((".xlsx", ".xls")):
                                st.session_state["cal_bytes"] = raw_cal
                                st.session_state["cal_name"] = up_cal_tab.name
                            st.session_state["cal_editor_nonce"] = cal_nonce + 1
                            st.session_state["method_editor_nonce"] = method_nonce + 1
                            st.session_state["_pending_toast"] = (
                                f"Loaded calibration matrix for {len(cal_mat)} standard(s)."
                            )
                            st.rerun()
                    except Exception as exc:
                        st.error(f"Could not parse calibration file: {exc}")

            with src_cols[1]:
                st.markdown("**B. Generate from `StandardMix`**")
                all_mixes: Dict[str, StandardMix] = {**BUILTIN_STANDARD_MIXES}
                if active_profile is not None and active_profile.standard_mixes:
                    all_mixes.update(active_profile.standard_mixes)
                mix_keys = list(all_mixes.keys())
                cur_mix_key = st.session_state["standard_mix_name"] or mix_keys[0]
                sel_mix_key = st.selectbox(
                    "StandardMix preset",
                    options=mix_keys,
                    index=mix_keys.index(cur_mix_key) if cur_mix_key in mix_keys else 0,
                    key="tab2_mix_select",
                    help=FIELD_HELP["standard_mix"],
                )
                mix_mode_lbl = st.radio(
                    "Input mode",
                    options=["Nominal (ug/L)", "Stock Dilution Factor"],
                    horizontal=True,
                    key="tab2_mix_mode",
                    help=FIELD_HELP["standard_mix_mode"],
                )
                mix_mode: Literal["nominal", "dilution"] = (
                    "dilution" if mix_mode_lbl == "Stock Dilution Factor" else "nominal"
                )
                if stds:
                    mix_rows_init = [
                        {
                            "Sample ID": str(s.sample_id),
                            "Level": float(s.level) if s.level is not None else None,
                            "Value": float(st.session_state["standard_mix_levels"].get(s.sample_id, 0.0)),
                        }
                        for s in stds
                    ]
                    edited_mix_lvls = st.data_editor(
                        pd.DataFrame(mix_rows_init),
                        hide_index=True,
                        width="stretch",
                        key=f"tab2_mix_lvls_{cal_nonce}",
                        column_config={
                            "Sample ID": st.column_config.TextColumn("Sample ID", disabled=True),
                            "Level": st.column_config.NumberColumn("Level", disabled=True, format="%g"),
                            "Value": st.column_config.NumberColumn(
                                "DF" if mix_mode == "dilution" else "Nominal (ug/L)",
                                min_value=0.0,
                                format="%g",
                            ),
                        },
                    )
                    if (
                        st.button(
                            "Fill matrix from StandardMix",
                            key="btn_fill_mix_matrix",
                            icon=":material/auto_fix_high:",
                            width="stretch",
                        )
                        and sel_mix_key is not None
                    ):
                        picked_mix_obj = all_mixes[sel_mix_key]
                        lvl_map = {
                            str(r["Sample ID"]): float(r["Value"])
                            for _, r in edited_mix_lvls.iterrows()
                            if pd.notna(r.get("Value"))
                        }
                        gen_mat = build_standard_mix_matrix(batch, picked_mix_obj, lvl_map, mode=mix_mode)
                        st.session_state["standard_mix_name"] = sel_mix_key
                        st.session_state["standard_mix_mode"] = mix_mode
                        st.session_state["standard_mix_levels"] = lvl_map
                        st.session_state["calibration_concentrations"] = merge_calibration_matrices(
                            existing_eff_mat, gen_mat, mode=cal_write_mode
                        )
                        st.session_state["cal_editor_nonce"] = cal_nonce + 1
                        st.session_state["_pending_toast"] = (
                            f"Generated matrix from {sel_mix_key} for {len(gen_mat)} standard(s)."
                        )
                        st.rerun()
                else:
                    st.info("Classify CalBlk/CalStd samples in Tab 1 to use StandardMix.")

            if has_prof_cal and active_profile is not None:
                with src_cols[2]:
                    st.markdown("**C. Apply from `LabProfile`**")
                    if active_profile.calibration_mix_name:
                        st.caption(
                            f"Profile **{active_profile.name}** uses mix "
                            f"**{active_profile.calibration_mix_name}** "
                            f"({active_profile.calibration_mix_mode}) + "
                            f"**{len(active_profile.calibration_table)}** override level(s)."
                        )
                    else:
                        st.caption(
                            f"Profile **{active_profile.name}** defines "
                            f"**{len(active_profile.calibration_table)}** calibration level(s)."
                        )
                    if profile_cal_matches:
                        st.success(f"Auto-matched **{len(profile_cal_matches)}** standard(s) on load.")
                    if st.button(
                        "Apply / Re-infer from LabProfile",
                        key="btn_apply_profile_cal",
                        icon=":material/badge:",
                        width="stretch",
                    ):
                        matched = active_profile.apply_calibration_table(batch, overwrite=True)
                        st.session_state["calibration_concentrations"] = extract_calibration_concentrations_from_batch(
                            batch
                        )
                        st.session_state["cal_editor_nonce"] = cal_nonce + 1
                        st.session_state["_pending_toast"] = f"Matched {len(matched)} standard(s) from LabProfile."
                        st.rerun()

        st.subheader("1. Calibration concentration matrix (ug/L)")
        st.caption(FIELD_HELP["cal_matrix"])
        if not stds:
            st.warning(
                "No active calibration blank/standard rows (`CalBlk` / `CalStd`) found. "
                "Classify your calibration rows in **Tab 1: Samples & prep** first."
            )
        else:
            mat_df = build_calibration_matrix_df(batch)
            mat_col_cfg: Dict[str, Any] = {
                "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
            }
            for s in stds:
                lbl = (
                    f"{s.sample_id} (L{int(s.level)})"
                    if (s.level is not None and float(s.level).is_integer())
                    else (f"{s.sample_id} (L{s.level:g})" if s.level is not None else str(s.sample_id))
                )
                mat_col_cfg[str(s.sample_id)] = st.column_config.NumberColumn(lbl, min_value=0.0, format="%.4g")
            edited_mat = st.data_editor(
                mat_df,
                hide_index=True,
                width="stretch",
                key=f"cal_matrix_editor_{cal_nonce}",
                column_config=mat_col_cfg,
            )
            if df_has_unsaved_changes(mat_df, edited_mat):
                st.info("Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:")
            cm1, cm2, _ = st.columns([1.4, 1.4, 2.5])
            if cm1.button(
                "Apply calibration matrix",
                type="primary",
                icon=":material/save:",
                key="btn_apply_cal_matrix",
            ):
                try:
                    new_mat = extract_calibration_matrix_from_df(batch, edited_mat)
                    st.session_state["calibration_concentrations"] = new_mat
                    st.session_state["_pending_toast"] = (
                        f"Saved calibration concentrations for {len(new_mat)} standard(s)."
                    )
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if cm2.button(
                "Reset matrix overrides",
                icon=":material/restart_alt:",
                key="btn_reset_cal_matrix",
            ):
                st.session_state["calibration_concentrations"] = {}
                st.session_state["cal_editor_nonce"] = cal_nonce + 1
                st.rerun()

        st.subheader("2. Bulk analyte method table (ISTD, weighting & LoQ)")
        st.caption(FIELD_HELP["analyte_method_table"])
        wt_opts = list(VALID_WEIGHTINGS)
        cur_wt = st.session_state["default_weighting"]
        sel_wt = st.selectbox(
            "Global default weighting",
            options=wt_opts,
            index=wt_opts.index(cur_wt) if cur_wt in wt_opts else 1,
            key="tab2_default_wt",
            help=FIELD_HELP["default_weighting"],
        )
        if sel_wt is not None:
            st.caption(WEIGHTING_DESCRIPTIONS.get(sel_wt, ""))
            if sel_wt != st.session_state["default_weighting"]:
                st.session_state["default_weighting"] = sel_wt
                st.rerun()

        if quant_analytes:
            method_df = build_analyte_method_df(
                batch, st.session_state["default_weighting"], st.session_state["instrument_loqs"]
            )
            edited_method = st.data_editor(
                method_df,
                hide_index=True,
                width="stretch",
                key=f"method_editor_{method_nonce}",
                column_config={
                    "Analyte": st.column_config.TextColumn("Analyte", disabled=True),
                    "Element": st.column_config.TextColumn("Element", disabled=True),
                    "Gas Mode": st.column_config.TextColumn("Gas Mode", disabled=True),
                    "Assigned ISTD": st.column_config.SelectboxColumn("Assigned ISTD", options=["(None)"] + istd_names),
                    "Weighting": st.column_config.SelectboxColumn(
                        "Weighting", options=["(default)"] + list(VALID_WEIGHTINGS)
                    ),
                    "LoQ (ug/L)": st.column_config.NumberColumn("LoQ (ug/L)", min_value=0.0, format="%.4f"),
                },
            )
            if df_has_unsaved_changes(method_df, edited_method):
                st.info("Unsaved table edits — click Apply below before switching tabs.", icon=":material/edit_note:")
            mm1, mm2, mm3, mm4 = st.columns([1.3, 1.3, 1.3, 1.3])
            if mm1.button(
                "Apply analyte settings",
                type="primary",
                icon=":material/check:",
                key="btn_apply_method_table",
            ):
                new_is_map, new_wt_map, new_loqs = extract_analyte_method_from_df(edited_method)
                st.session_state["analyte_to_is"] = new_is_map
                st.session_state["analyte_weightings"] = new_wt_map
                st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **new_loqs}
                st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                st.session_state["_pending_toast"] = "Updated analyte ISTDs, weightings, and LoQs."
                st.rerun()
            if mm2.button(
                "Auto-assign best ISTD",
                icon=":material/hub:",
                key="btn_tab2_auto_istd",
                help=FIELD_HELP["auto_assign_istd"],
            ):
                auto_map = auto_assign_best_istds(batch)
                if auto_map:
                    st.session_state["analyte_to_is"] = auto_map
                    st.session_state["method_editor_nonce"] = method_nonce + 1
                    st.session_state["_pending_toast"] = f"Auto-assigned ISTDs for {len(auto_map)} analyte(s)."
                    st.rerun()
                else:
                    st.info("No ISTD columns available. Mark one or more ISTD columns in Tab 0 first.")
            if mm3.button(
                "Suggest LoQs from blanks",
                icon=":material/auto_fix_high:",
                key="btn_tab2_suggest_loq",
            ):
                sugg = suggest_loqs_from_blanks(batch, proc)
                if sugg:
                    st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **sugg}
                    st.session_state["method_editor_nonce"] = method_nonce + 1
                    st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                    st.session_state["_pending_toast"] = f"Suggested LoQs for {len(sugg)} analyte(s)."
                    st.rerun()
                else:
                    st.info("Need ≥ 2 calibration blanks (CalBlk) to estimate blank-based LoQs.")
            if mm4.button(
                "Set LoQ = lowest std",
                icon=":material/vertical_align_bottom:",
                key="btn_tab2_loq_lowest_std",
                help=FIELD_HELP["loq_lowest_std"],
            ):
                low_loqs = suggest_loqs_from_lowest_std(batch)
                if low_loqs:
                    st.session_state["instrument_loqs"] = {**st.session_state["instrument_loqs"], **low_loqs}
                    st.session_state["method_editor_nonce"] = method_nonce + 1
                    st.session_state["loq_editor_nonce"] = int(st.session_state.get("loq_editor_nonce", 0)) + 1
                    st.session_state["_pending_toast"] = f"Set lowest-std LoQs for {len(low_loqs)} analyte(s)."
                    st.rerun()
                else:
                    st.info("No positive calibration standards found to derive LoQs.")

        with st.expander("Save current setup as LabProfile (.toml)", expanded=False, icon=":material/badge:"):
            st.caption(FIELD_HELP["lab_profile_export"])
            eff_mix_name = st.session_state.get("standard_mix_name") or (
                active_profile.calibration_mix_name if active_profile is not None else None
            )
            eff_mix_mode: Literal["nominal", "dilution"] = (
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
            eff_mix_levels = st.session_state.get("standard_mix_levels") or (
                active_profile.calibration_mix_levels if active_profile is not None else None
            )
            quick_profile = LabProfile.from_batch(
                batch,
                proc,
                name=str(st.session_state["lab_name"]).strip() or "My ICP Laboratory",
                short_name=str(st.session_state["lab_short_name"]).strip() or None,
                instrument_loqs=st.session_state["instrument_loqs"],
                qc_limits=st.session_state["qc_limits"],
                standard_mixes=active_profile.standard_mixes if active_profile is not None else None,
                standard_mix_name=eff_mix_name,
                standard_mix_mode=eff_mix_mode,
                standard_mix_levels=eff_mix_levels,
                high_analytes=st.session_state["high_analytes"],
                low_analytes=st.session_state["low_analytes"],
                high_units=str(st.session_state["high_units"]),
                low_units=str(st.session_state["low_units"]),
            )
            prof_slug = (quick_profile.short_name or quick_profile.name).replace(" ", "_").lower()
            st.download_button(
                "Download LabProfile (.toml)",
                data=quick_profile.to_toml().encode("utf-8"),
                file_name=f"{prof_slug}_lab_profile.toml",
                mime="text/plain",
                icon=":material/download:",
                key="tab2_dl_lab_profile",
            )
    render_step_nav(2)
